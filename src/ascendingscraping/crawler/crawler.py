"""
Crawler: Pop the next URL, fetch it through Session (which
does the allowlist, budget, robots.txt and politeness checks), parse it,
store it, queue its allowlisted links.

The crawl ends when no URLs are left. Once a domain raises
PageBudgetExceeded it is retired, and its queued URLs are skipped without
another request.

Given what earlier runs left (Store.previous), a run skips their stored
pages and queues their unvisited links after the seeds.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass

import httpx

from ascendingscraping.crawler.canonical import canonical, crawlable
from ascendingscraping.crawler.frontier import Frontier
from ascendingscraping.crawler.resolve import ResolvedPage, resolve_page
from ascendingscraping.crawler.store import Previous, Store
from ascendingscraping.domain.domain import Domain, PageBudgetExceeded
from ascendingscraping.domain.url import URL

from ascendingscraping.requests.polite_requester import (
    DelayTooLarge,
    Disallowed,
)

from ascendingscraping.requests.session import Session

log = logging.getLogger(__name__)

# A request that was sent but didn't give us a page. Domain.get has already
# counted it against max_failed_pages.
FETCH_ERRORS = (httpx.HTTPError, DelayTooLarge)

HTML_TYPES = ("text/html", "application/xhtml+xml")


@dataclass
class CrawlStats:
    stored: int = 0
    failed: int = 0
    skipped: int = 0
    unvisited: int = 0  # queued URLs of retired domains, never requested


class Crawler:
    def __init__(self, session: Session, store: Store):
        self.session = session
        self.store = store
        self.allowlist = session.configuration.allowlist
        self.frontier = Frontier()
        self.retired: set[str] = set()  # names of out-of-budget domains
        # Every URL a stored page was known by: requested, final, canonical
        self.stored: set[str] = set()
        self.stats = CrawlStats()

    def run(
        self, seeds: Iterable[URL], previous: Previous | None = None
    ) -> CrawlStats:
        self.store.start_run()
        if previous is not None:
            for raw in previous.done:
                url = URL(raw)
                self.frontier.mark_seen(url)
                self.stored.add(url.raw)

        for seed in seeds:
            self.enqueue(seed)

        if previous is not None:
            for raw in previous.pending:
                self.enqueue(URL(raw))

        while (url := self.frontier.pop()) is not None:
            self.visit(url)

        self.store.finish_run()
        return self.stats

    def enqueue(self, url: URL) -> bool:
        if crawlable(url, self.allowlist) is None:
            return False

        return self.frontier.add(url)

    def visit(self, url: URL) -> None:
        try:
            self._visit(url)
        except Exception as error:
            self.stats.failed += 1
            log.exception("crashed on %s", url)
            self.store.log(url.raw, "failed", repr(error))

    def _visit(self, url: URL) -> None:
        domain = self.session.domain_for(url)
        if domain.name in self.retired:
            self.stats.unvisited += 1
            return

        if url.raw in self.stored:
            return self._skip(url, "already stored")

        try:
            response = domain.get(url)
        except PageBudgetExceeded as error:
            self.retired.add(domain.name)
            log.info("%s: retired (%s)", domain.name, error)
            return self._skip(url, str(error))

        except Disallowed as error:
            return self._skip(url, str(error))

        except FETCH_ERRORS as error:
            self.stats.failed += 1
            log.warning("failed %s: %s", url, error)
            return self.store.log(url.raw, "failed", str(error))

        self._store_and_follow(url, response, domain)

    def _skip(self, url: URL, reason: str) -> None:
        self.stats.skipped += 1
        self.store.log(url.raw, "skipped", reason)

    def _store_and_follow(
        self, url: URL, response: httpx.Response, domain: Domain
    ) -> None:
        final = canonical(str(response.url)) or url
        self.frontier.mark_seen(final)

        content_type = response.headers.get("Content-Type", "")
        if not content_type.lower().startswith(HTML_TYPES):
            return self._skip(url, f"not HTML: {content_type!r}")

        resolved = resolve_page(
            url, final, response, domain.entry, self.allowlist
        )
        canon = resolved.canonical
        self.frontier.mark_seen(canon)

        if canon.raw in self.stored:
            return self._skip(url, f"duplicate of {canon}")

        if resolved.noindex:
            self._skip(url, "noindex")
        else:
            self._store(resolved)

        for link in resolved.links:
            if link.follow:
                self.enqueue(link.url)

    def _store(self, resolved: ResolvedPage) -> None:
        self.store.add_page(
            resolved.page,
            [(link.url.raw, link.anchor_text, link.on_allowlist, link.follow)
             for link in resolved.links],
        )
        page = resolved.page
        self.stored.update((page.url, page.final_url, page.canonical))
        self.stats.stored += 1
        log.info("stored %s (%s)", resolved.canonical, resolved.page.language)

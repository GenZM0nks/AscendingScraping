"""
Crawler: Pop the next URL, fetch it through Session (which
does the allowlist, budget, robots.txt and politeness checks), parse it,
store it, queue its allowlisted links.

The crawl ends when no URLs are left. Once a domain raises
PageBudgetExceeded it is retired, and its queued URLs are skipped without
another request.

Given what earlier runs left (Store.previous), a run skips the URLs they got
a page from and queues their unvisited links after the seeds.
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
from ascendingscraping.domain.domain import (
    Domain,
    PageBudgetExceeded,
    RedirectNotFollowed,
)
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
        # URLs we got a page from (requested and final): never requested again
        self.done: set[str] = set()
        # Proven canonicals: stored pages whose final URL is their canonical.
        # A page declaring one is a duplicate. A claim alone proves nothing,
        # so the claimed page is still fetched and stored on its own.
        self.canonicals: set[str] = set()
        self.stats = CrawlStats()

    def run(
        self, seeds: Iterable[URL], previous: Previous | None = None
    ) -> CrawlStats:
        self.store.start_run()
        if previous is not None:
            for raw in previous.done:
                url = URL(raw)
                self.frontier.mark_seen(url)
                self.done.add(url.raw)
            self.canonicals.update(previous.canonicals)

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

        if url.raw in self.done:
            return self._skip(url, "already fetched")

        try:
            response = domain.get(url, follow=self._not_done)
        except RedirectNotFollowed as error:
            # We know where it leads, so don't try again
            target = error.target
            self.done.add(url.raw)
            self.store.add_visited(url.raw, target.raw)
            return self._skip(url, f"redirects to visited {target}")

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

    def _not_done(self, target: URL) -> bool:
        return (canonical(target) or target).raw not in self.done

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
            self.store.add_visited(url.raw, final.raw)
            self.done.update((url.raw, final.raw))
            return self._skip(url, f"not HTML: {content_type!r}")

        resolved = resolve_page(
            url, final, response, domain.entry, self.allowlist
        )

        canon = resolved.canonical

        if canon.raw in self.canonicals:
            self.store.add_visited(url.raw, final.raw)
            self.done.update((url.raw, final.raw))
            return self._skip(url, f"duplicate of {canon}")

        if canon != final:
            self.enqueue(canon)  # fetch it, so it can be proven

        if resolved.noindex:
            # Not stored, but its links are, so resume can still follow them
            self.store.add_visited(
                url.raw, final.raw, canon.raw, _link_rows(resolved)
            )

            self._skip(url, "noindex")
        else:
            self._store(resolved)

        self.done.update((url.raw, final.raw))

        for link in resolved.links:
            if link.follow:
                self.enqueue(link.url)

    def _store(self, resolved: ResolvedPage) -> None:
        page = resolved.page
        self.store.add_page(page, _link_rows(resolved))
        if page.final_url == page.canonical:
            self.canonicals.add(page.canonical)

        self.stats.stored += 1
        log.info("stored %s (%s)", resolved.canonical, resolved.page.language)


def _link_rows(
    resolved: ResolvedPage,
) -> list[tuple[str, str, bool, bool]]:
    return [(link.url.raw, link.anchor_text, link.on_allowlist, link.follow)
            for link in resolved.links]

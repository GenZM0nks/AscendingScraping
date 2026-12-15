"""
Crawler: Pop the next URL, fetch it through Session (which
does the allowlist, budget, robots.txt and politeness checks), parse it,
store it, queue its allowlisted links.

The crawl ends when no URLs are left. Once a domain raises
PageBudgetExceeded it is retired, and its queued URLs are skipped without
another request.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass

import httpx

from ascendingscraping.crawler.canonical import canonical, crawlable
from ascendingscraping.crawler.frontier import Frontier
from ascendingscraping.crawler.language import detect_language

from ascendingscraping.crawler.page_info import (
    PageInfo,
    extract_page_info,
)

from ascendingscraping.crawler.store import Store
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
        self.stored: set[str] = set()  # canonical URLs already stored
        self.stats = CrawlStats()

    def run(self, seeds: Iterable[URL]) -> CrawlStats:
        self.store.start_run()
        for seed in seeds:
            self.enqueue(seed)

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

        info = extract_page_info(
            response.text, content_id=domain.entry.links_within
        )
        canon = self._canonical_of(info, final)

        if canon.raw in self.stored:
            return self._skip(url, f"duplicate of {canon}")

        links = self._links(info, final)
        if info.noindex:
            self._skip(url, "noindex")
        else:
            self._store(url, final, canon, info, links, response, domain)

        if not info.nofollow:
            for target, _, nofollow in links:
                if not nofollow:
                    self.enqueue(target)

    def _canonical_of(self, info: PageInfo, final: URL) -> URL:
        """rel=canonical if it points within the same allowlist entry,
        else the final URL. Either way it is marked seen.

        See https://en.wikipedia.org/wiki/Canonical_link_element
        """
        canon = final
        if info.canonical_href:
            target = canonical(info.canonical_href, base=final)
            entry = self.allowlist.entry_for(final)

            if target and self.allowlist.entry_for(target) is entry:
                canon = target

        self.frontier.mark_seen(canon)
        return canon

    def _links(self, info: PageInfo, final: URL) -> list[tuple]:
        """(URL, anchor_text, nofollow) for every usable content link."""
        base = final
        if info.base_href:
            base = canonical(info.base_href, base=final) or final

        links = []
        for link in info.links:
            target = canonical(link.href, base=base)

            if target is not None:
                links.append((target, link.anchor_text, link.nofollow))

        return links

    def _store(self, url, final, canon, info, links, response, domain):
        language = detect_language(
            info.lang, final, domain.entry.languages
        )
        edges = [
            (target.raw, text, crawlable(target, self.allowlist) is not None)
            for target, text, _ in links
        ]
        self.store.add_page(
            {
                "url": url.raw,
                "final_url": final.raw,
                "canonical": canon.raw,
                "domain": domain.name,
                "status": response.status_code,
                "content_type": response.headers.get("Content-Type"),
                "language": language,
                "html": response.text,
            },
            edges,
        )
        self.stored.add(canon.raw)
        self.stats.stored += 1
        log.info("stored %s (%s)", canon, language)

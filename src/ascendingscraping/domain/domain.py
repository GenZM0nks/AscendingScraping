"""Domain: the one gate every request goes through.

A request to a URL is sent only if
  1. the URL belongs to this domain on the Allowlist,
  2. the domain's MaxPages budget is not used up,
  3. robots.txt allows it (unless the config has check_robots=False),
It is sent through PoliteRequester (spacing + retries + redirects). Each
redirect target must pass 1 and 3 again (see _admit_redirect).
"""

from __future__ import annotations

import httpx

from ascendingscraping.domain.allowlist import Allowlist, AllowlistEntry
from ascendingscraping.requests.polite_requester import (
    Disallowed,
    PoliteRequester,
)
from ascendingscraping.requests.robots import RobotsFetcher
from ascendingscraping.domain.url import URL

__all__ = ["Disallowed", "Domain", "PageBudgetExceeded"]


class PageBudgetExceeded(Exception):
    """MaxPages requests have already been sent to this domain."""


class Domain:
    def __init__(
        self,
        entry: AllowlistEntry,
        allowlist: Allowlist,
        robots: RobotsFetcher,
        polite_requester: PoliteRequester,
        client: httpx.Client,
        max_pages: int,
    ):
        self.entry = entry
        self.allowlist = allowlist
        self.robots = robots
        self.polite_requester = polite_requester
        self.client = client
        self.max_pages = max_pages
        self.pages_fetched = 0

    @property
    def name(self) -> str:
        return self.entry.name

    @property
    def api(self) -> dict:
        return self.entry.api

    def get(
            self,
            url: str | URL,
            params: dict | None = None,
            check_robots: bool = True
    ) -> httpx.Response:
        """Send `url` through the gate. A redirect chain counts as one page.

        `check_robots=False` exempts only the URL asked for (e.g. a
        MediaWiki API endpoint), never a redirect target.
        """
        _url = (url if isinstance(url, URL) else URL(url)).with_params(params)

        self._check_allowlist(_url)

        if self.pages_fetched >= self.max_pages:
            raise PageBudgetExceeded(
                f"{self.name}: max_pages={self.max_pages} reached"
            )

        crawl_delay = self._check_robots(_url) if check_robots else None

        response = self.polite_requester.send_following_redirects(
            self.client,
            _url,
            crawl_delay=crawl_delay,
            admit_redirect=self._admit_redirect,
        )

        if response.status_code != 200:
            raise httpx.RequestError(
                f"{url}: couldn't GET page."
                f"Got status {response.status_code}"
            )

        self.pages_fetched += 1
        return response

    def _admit_redirect(self, url: URL) -> float | None:
        self._check_allowlist(url)
        return self._check_robots(url)

    def _check_allowlist(self, url: URL) -> None:
        if self.allowlist.entry_for(url) is not self.entry:
            raise Disallowed(f"{url} is not on the allowlist for {self.name}")

    def _check_robots(self, url: URL) -> float | None:
        """Raises Disallowed, or returns robots.txt's Crawl-delay."""
        if not self.robots.allowed(url):
            raise Disallowed(f"{url} is disallowed by robots.txt")

        return self.robots.crawl_delay(url)

    def __repr__(self) -> str:
        return f"Domain({self.name!r}, \
        {self.pages_fetched}/{self.max_pages} \
        pages)"

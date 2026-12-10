"""Domain: the one gate every request goes through.

A request to a URL is sent only if
  1. the URL belongs to this domain on the Allowlist,
  2. the domain's MaxPages budget is not used up,
  3. robots.txt allows it (unless the config has check_robots=False),
It is sent through PoliteRequester (spacing + retries + delay).
"""

from __future__ import annotations

import httpx

from ascendingscraping.domain.allowlist import Allowlist, AllowlistEntry
from ascendingscraping.requests.polite_requester import PoliteRequester
from ascendingscraping.requests.robots import RobotsFetcher
from ascendingscraping.domain.url import URL


class Disallowed(Exception):
    """The request was refused before sending (allowlist or robots.txt)."""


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
        _url = (url if isinstance(url, URL) else URL(url)).with_params(params)

        if self.allowlist.entry_for(_url) is not self.entry:
            raise Disallowed(f"{_url} is not on the allowlist for {self.name}")

        if self.pages_fetched >= self.max_pages:
            raise PageBudgetExceeded(
                f"{self.name}: max_pages={self.max_pages} reached"
            )

        crawl_delay = None

        if check_robots:
            if not self.robots.allowed(_url):
                raise Disallowed(f"{_url} is disallowed by robots.txt")

            crawl_delay = self.robots.crawl_delay(_url)

        self.pages_fetched += 1

        return self.polite_requester.send(
            self.client, _url, crawl_delay=crawl_delay
        )

    def __repr__(self) -> str:
        return f"Domain({self.name!r}, \
        {self.pages_fetched}/{self.max_pages} \
        pages)"

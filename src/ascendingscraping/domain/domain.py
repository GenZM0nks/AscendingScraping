"""Domain: the one gate every request goes through.

A request to a URL is sent only if
  1. the URL belongs to this domain on the Allowlist (its API endpoint
     only for API calls, never for a page or a page's redirect),
  2. the domain's max_pages and max_failed_pages budgets are not used up,
  3. robots.txt allows it (unless the config has check_robots=False),
It is sent through PoliteRequester (spacing + retries + redirects). Each
redirect target must pass 1 and 3 again (see _admit_redirect).

max_pages counts pages fetched (status 200). max_failed_pages counts pages
that were sent but did not end in a 200 (error status, network failure,
refused redirect, ...), so a crawl full of dead links still stops.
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

__all__ = [
    "Disallowed", "Domain", "FailedPageBudgetExceeded", "PageBudgetExceeded"
]


class PageBudgetExceeded(Exception):
    """max_pages pages have already been fetched from this domain."""


class FailedPageBudgetExceeded(PageBudgetExceeded):
    """max_failed_pages pages have already failed on this domain.

    A subclass of PageBudgetExceeded, so catching that stops a domain
    whichever budget ran out.
    """


class Domain:
    def __init__(
        self,
        entry: AllowlistEntry,
        allowlist: Allowlist,
        robots: RobotsFetcher,
        polite_requester: PoliteRequester,
        client: httpx.Client,
        max_pages: int,
        max_failed_pages: int,
    ):
        self.entry = entry
        self.allowlist = allowlist
        self.robots = robots
        self.polite_requester = polite_requester
        self.client = client
        self.max_pages = max_pages
        self.max_failed_pages = max_failed_pages
        self.pages_fetched = 0
        self.pages_failed = 0

    @property
    def name(self) -> str:
        return self.entry.name

    def get(
            self,
            url: str | URL,
            params: dict | None = None,
            check_robots: bool = True,
            count_page: bool = True,
    ) -> httpx.Response:
        """Send `url` through the gate. A redirect chain counts as one page.

        `check_robots=False` exempts only the URL asked for (e.g. a
        MediaWiki API endpoint), never a redirect target.

        `count_page=False` keeps a success off max_pages (API calls are not
        pages of content); a failure still counts against max_failed_pages.
        """
        _url = (url if isinstance(url, URL) else URL(url)).with_params(params)
        api_call = self.entry.is_api_endpoint(_url)
        self._check_allowlist(_url, api_call)
        self._check_budgets()
        crawl_delay = self._check_robots(_url) if check_robots else None

        try:
            response = self.polite_requester.send_following_redirects(
                self.client,
                _url,
                crawl_delay=crawl_delay,
                admit_redirect=(
                    self._admit_api_redirect if api_call
                    else self._admit_redirect
                ),
            )
        except Exception:
            self.pages_failed += 1
            raise

        if response.status_code != 200:
            # HTTPStatusError carries the response, so callers can tell a
            # 404 from a 429 that outlived every retry via
            # error.response.status_code, unlike a network failure.
            self.pages_failed += 1
            raise httpx.HTTPStatusError(
                f"{url}: couldn't GET page. "
                f"Got status {response.status_code}",
                request=response.request,
                response=response,
            )

        if count_page:
            self.pages_fetched += 1
        return response

    def _check_budgets(self) -> None:
        if self.pages_fetched >= self.max_pages:
            raise PageBudgetExceeded(
                f"{self.name}: max_pages={self.max_pages} reached"
            )

        if self.pages_failed >= self.max_failed_pages:
            raise FailedPageBudgetExceeded(
                f"{self.name}: max_failed_pages={self.max_failed_pages} "
                "reached"
            )

    def _admit_redirect(self, url: URL) -> float | None:
        self._check_allowlist(url, api_call=False)
        return self._check_robots(url)

    def _admit_api_redirect(self, url: URL) -> float | None:
        self._check_allowlist(url, api_call=True)
        return self._check_robots(url)

    def _check_allowlist(self, url: URL, api_call: bool) -> None:
        if self.allowlist.entry_for(url) is not self.entry:
            raise Disallowed(f"{url} is not on the allowlist for {self.name}")

        # permits() grants the API endpoint before url_deny is checked.
        if not api_call and self.entry.is_api_endpoint(url):
            raise Disallowed(f"{url} is the API endpoint, not a page")

    def _check_robots(self, url: URL) -> float | None:
        """Raises Disallowed, or returns robots.txt's Crawl-delay."""
        if not self.robots.allowed(url):
            raise Disallowed(f"{url} is disallowed by robots.txt")

        return self.robots.crawl_delay(url)

    def __repr__(self) -> str:
        return (
            f"Domain({self.name!r}, "
            f"{self.pages_fetched}/{self.max_pages} pages, "
            f"{self.pages_failed}/{self.max_failed_pages} failed)"
        )

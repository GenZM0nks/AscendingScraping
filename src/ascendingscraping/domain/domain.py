"""Domain: the one gate every request goes through.

Two kinds of request, chosen by the caller, never guessed from the URL:
  - get(url): a page. Never the entry's API endpoint; url_deny applies;
    a success counts against max_pages.
  - call_api(params): the entry's own API endpoint, and only that (also
    after redirects). Never counts against max_pages.

A request is sent only if
  1. the URL belongs to this domain on the Allowlist,
  2. the domain's max_pages and max_failed_pages budgets are not used up,
  3. robots.txt allows it (an API call may skip this: api.check_robots),
It is sent through PoliteRequester (spacing + retries + redirects). Each
redirect target must pass 1 and 3 again (see _admit_redirect).

max_pages counts pages fetched (status 200). max_failed_pages counts
requests of either kind that were sent but did not end in a 200 (error
status, network failure, refused redirect, ...), so a crawl full of dead
links still stops.
"""

from __future__ import annotations

from collections.abc import Callable

import httpx

from ascendingscraping.domain.allowlist import Allowlist, AllowlistEntry
from ascendingscraping.requests.polite_requester import (
    Disallowed,
    PoliteRequester,
)
from ascendingscraping.requests.robots import RobotsFetcher
from ascendingscraping.domain.url import URL

__all__ = [
    "Disallowed", "Domain", "FailedPageBudgetExceeded", "PageBudgetExceeded",
    "RedirectNotFollowed",
]


class PageBudgetExceeded(Exception):
    """max_pages pages have already been fetched from this domain."""


class RedirectNotFollowed(Exception):
    """
    The caller's `follow` rule declined a redirect target, so it was not
    requested. Nothing failed: counts against neither budget.
    """

    def __init__(self, target: URL):
        super().__init__(f"redirect to {target} not followed")
        self.target = target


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
        follow: Callable[[URL], bool] | None = None,
    ) -> httpx.Response:
        """
        Fetch a page. A redirect chain counts as one page.

        `follow` lets the caller decline a redirect target that passed our
        own checks (e.g. a page it already has): RedirectNotFollowed.
        """
        _url = url if isinstance(url, URL) else URL(url)
        self._check_page(_url)
        self._check_budgets()

        admit = (
            self._admit_redirect if follow is None
            else self._admit_redirect_if(follow)
        )

        response = self._send(_url, self._check_robots(_url), admit)
        self.pages_fetched += 1
        return response

    def call_api(self, params: dict) -> httpx.Response:
        """
        Call this entry's API endpoint with `params`. API calls are not
        pages of content, so a success stays off max_pages; a failure still
        counts against max_failed_pages. api.check_robots=False exempts
        only this URL from robots.txt, never a redirect target.
        """
        api = self.entry.api
        if api is None:
            raise Disallowed(f"{self.name} has no API configured")

        url = api.url.with_params(params)
        self._check_api(url)
        self._check_budgets()
        crawl_delay = self._check_robots(url) if api.check_robots else None
        return self._send(url, crawl_delay, self._admit_api_redirect)

    def _send(
        self,
        url: URL,
        crawl_delay: float | None,
        admit_redirect: Callable[[URL], float | None],
    ) -> httpx.Response:
        try:
            response = self.polite_requester.send_following_redirects(
                self.client,
                url,
                crawl_delay=crawl_delay,
                admit_redirect=admit_redirect,
            )

        except RedirectNotFollowed:
            raise  # the caller's choice, not a failure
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
        self._check_page(url)
        return self._check_robots(url)

    def _admit_redirect_if(
        self, follow: Callable[[URL], bool]
    ) -> Callable[[URL], float | None]:
        def admit(target: URL) -> float | None:
            crawl_delay = self._admit_redirect(target)  # our checks first
            if not follow(target):
                raise RedirectNotFollowed(target)
            return crawl_delay

        return admit

    def _admit_api_redirect(self, url: URL) -> float | None:
        self._check_api(url)
        return self._check_robots(url)

    def _check_page(self, url: URL) -> None:
        if self.allowlist.entry_for(url) is not self.entry:
            raise Disallowed(f"{url} is not on the allowlist for {self.name}")

        # permits() grants the API endpoint before url_deny is checked:
        # that grant is for call_api only.
        if self.entry.is_api_endpoint(url):
            raise Disallowed(f"{url} is the API endpoint, not a page")

    def _check_api(self, url: URL) -> None:
        if (self.allowlist.entry_for(url) is not self.entry
                or not self.entry.is_api_endpoint(url)):
            raise Disallowed(f"{url} is not the API endpoint of {self.name}")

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

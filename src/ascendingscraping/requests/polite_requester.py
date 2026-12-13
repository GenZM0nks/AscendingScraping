"""
   Sending with per-host spacing between requests, plus retries with backoff.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from urllib.parse import urljoin

# Very odd import, I know, but more helpful than manually writing it
from email.utils import parsedate_to_datetime

import httpx

from ascendingscraping.config.config import PolitenessConfiguration
from ascendingscraping.domain.url import URL

RETRY_STATUSES = {429, 500, 502, 503, 504}
REDIRECT_STATUSES = {301, 302, 303, 307, 308}

# mediawiki.org/wiki/Manual:Maxlag_parameter asks for at least 5 s between
# retries, even if Retry-After says less.
MIN_MAXLAG_WAIT_SECONDS = 5.0


class Disallowed(Exception):
    """The request was refused before sending (allowlist, robots.txt or an
    unacceptable redirect target)."""


class RetryAfterParseFailed(Exception):
    """Couldn't parse Retry-After value as secons or datetime"""


class DelayTooLarge(Exception):
    """A delay larger than a maximum was attempted set"""


class PoliteRequester:
    def __init__(self,
                 polite_configuration: PolitenessConfiguration,
                 *,
                 sleep=time.sleep,
                 clock=time.monotonic):
        self.polite_configuration = polite_configuration
        self._sleep = sleep
        self._clock = clock
        self._next_allowed: dict[str, float] = {}
        # Above dict is host -> earliest time of next request
        self._last_started: dict[str, float] = {}

    def delay_for(self, crawl_delay: float | None) -> float:
        # robots.txt's Crawl-delay, if present and above the configured delay.
        # A Crawl-delay above max_crawl_delay_seconds raises DelayTooLarge.
        if crawl_delay:
            configuration_max_crawl_delay = (
                self
                .polite_configuration
                .max_crawl_delay_seconds
            )

            # Only the site's value is checked against the limit
            if crawl_delay > configuration_max_crawl_delay:
                raise DelayTooLarge(
                    "Requested crawl delay larger than "
                    f"{configuration_max_crawl_delay} seconds"
                )

            return max(self.polite_configuration.delay_seconds, crawl_delay)

        return self.polite_configuration.delay_seconds

    def _wait_turn(self, host: str, delay: float) -> None:
        now = self._clock()
        last_started = self._last_started.get(host)

        deadline = self._next_allowed.get(host, 0.0)
        if last_started is not None:
            deadline = max(deadline, last_started + delay)

        wait = deadline - now
        if wait > 0:
            self._sleep(wait)

        started = self._clock()
        self._last_started[host] = started
        self._next_allowed[host] = max(
            self._next_allowed.get(host, 0.0),
            started + delay,
        )

    def send_following_redirects(
            self,
            client: httpx.Client,
            url: URL,
            admit_redirect: Callable[[URL], "float | None"],
            crawl_delay: float | None = None
    ) -> httpx.Response:
        max_redirects = self.polite_configuration.max_redirects
        redirects = 0

        while True:
            response = self.send(client, url, crawl_delay=crawl_delay)
            target = _get_redirect_target(url, response)

            if target is None:
                return response

            if redirects >= max_redirects:
                raise httpx.TooManyRedirects(
                    f"{url}: Exceeded {max_redirects} redirects"
                )

            redirects += 1
            crawl_delay = admit_redirect(target)
            url = target

    def send(
            self,
            client: httpx.Client,
            url: URL,
            crawl_delay: float | None = None
    ) -> httpx.Response:
        delay = self.delay_for(crawl_delay)
        max_retries = self.polite_configuration.max_retries

        for attempt in range(max_retries + 1):
            # If _wait_turn is ever moved further from client.get,
            # then move the last_started logic closer to client.get
            self._wait_turn(url.host, delay)

            try:
                response = client.get(url.raw)
            except httpx.TransportError as error:
                if attempt == max_retries:
                    raise httpx.TransportError(
                        f"{url}: No OK after {max_retries} tries"
                    ) from error

                self._sleep(_backoff(attempt + 1))
                continue

            wait = _retry_wait(
                response,
                attempt + 1,
                self.polite_configuration.max_retry_delay_seconds
            )

            if wait is None or attempt >= max_retries:
                return response

            self._sleep(wait)

        raise httpx.ConnectError(
            f"{url} unreachable: exhausted {max_retries} retries"
        )


def _get_redirect_target(url: URL, response: httpx.Response) -> URL | None:
    location = response.headers.get("Location")
    if response.status_code not in REDIRECT_STATUSES or not location:
        return None

    try:  # relative Locations are resolved against the requested URL
        return URL(urljoin(url.raw, location))
    except ValueError as error:
        raise Disallowed(
            f"{url} redirects to an invalid URL: {location!r}"
        ) from error


def _backoff(retry: int) -> float:
    return min(2**retry, 30)


def _retry_wait(
        response: httpx.Response,
        retry: int,
        max_retry_delay: float
) -> float | None:
    """Seconds to wait before retrying `response`, or None to keep it."""
    if response.status_code in RETRY_STATUSES:
        return _retry_after(response, max_retry_delay) or _backoff(retry)

    if _is_maxlag(response):
        return max(
            _retry_after(response, max_retry_delay) or 0.0,
            MIN_MAXLAG_WAIT_SECONDS
        )

    return None


def _is_maxlag(response: httpx.Response) -> bool:
    # MediaWiki reports database lag as HTTP 200 with a JSON error body:
    # {"error": {"code": "maxlag", "info": "...", "lag": ..., ...}}
    if response.status_code != 200:
        return False

    # Avoid parsing every HTML page as JSON
    if "application/json" not in response.headers.get("Content-Type", ""):
        return False

    try:
        body = response.json()
    except ValueError:
        return False

    if not isinstance(body, dict):
        return False

    error = body.get("error")
    return isinstance(error, dict) and error.get("code") == "maxlag"


def _retry_after(
        response: httpx.Response,
        max_retry_delay: float
) -> float | None:
    # value is either a delay in seconds or a timestamp
    value = response.headers.get("Retry-After")
    delay = 0.0

    if not value:
        return None

    try:  # try seconds
        seconds = float(value)
        delay = seconds if seconds >= 0.0 else 5.0

    except ValueError:
        try:  # try datetime
            delay = max(
                0.0,
                parsedate_to_datetime(value).timestamp() - time.time()
            )

        except (TypeError, ValueError):  # neither parsed
            print("Failed to parse Retry-After as seconds or datetime")
            return None

    if delay > max_retry_delay:
        raise DelayTooLarge(
            "Requested Retry-After delay larger than "
            f"{max_retry_delay} seconds"
        )

    return delay

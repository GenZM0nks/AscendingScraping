"""
   Sending with per-host spacing between requests, plus retries with backoff.
"""

from __future__ import annotations

import time

# Very odd import, I know, but more helpful than manually writing it
from email.utils import parsedate_to_datetime

import httpx

from ascendingscraping.config.config import PolitenessConfiguration
from ascendingscraping.domain.url import URL

RETRY_STATUSES = {429, 500, 502, 503, 504}


class RetryAfterParseFailed(Exception):
    """Couldn't parse Retry-After value as secons or datetime"""


class PoliteRequester:
    REDIRECT_STATUSES = {301, 302, 303, 307, 308}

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
        # Config delay clamped to robots.txt's Crawl-delay if present
        if crawl_delay:
            return max(self.polite_configuration.delay_seconds,
                       min(
                           crawl_delay,
                           self.polite_configuration.max_crawl_delay_seconds
                       )
                       )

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

    def send(
            self,
            client: httpx.Client,
            url: URL, *,
            crawl_delay: float | None = None
    ) -> httpx.Response:
        delay = self.delay_for(crawl_delay)
        attempt = 0
        redirects_followed = 0

        while True:
            while True:
                # If _wait_turn is ever moved further from client.get,
                # then move the last_started logic closer to client.get
                self._wait_turn(url.host, delay)

                try:
                    response = client.get(url.raw)
                except httpx.TransportError:
                    if attempt >= self.polite_configuration.max_retries:
                        raise httpx.TransportError(
                            f"{url}: No OK after "
                            f"{self.polite_configuration.max_retries} "
                            "tries"
                        )

                    attempt += 1
                    self._sleep(min(2**attempt, 30))
                    continue

                if (response.status_code in RETRY_STATUSES
                        and attempt < self.polite_configuration.max_retries):
                    attempt += 1
                    self._sleep(_retry_after(response) or min(2**attempt, 30))
                    continue

                break

            location = response.headers.get("Location")
            if (
                response.status_code not in self.REDIRECT_STATUSES or
                not location
            ):
                return response

            max_redirects = self.polite_configuration.max_redirects
            if redirects_followed >= max_redirects:
                raise httpx.TooManyRedirects(
                    f"{url}: Exceeded {max_redirects} redirects"
                )

            # NOT LIKE str.join()!
            # If relative, add to the existing URL.
            # If not, use the new absolute URL from location.
            url = response.url.join(location)
            redirects_followed += 1


def _retry_after(response: httpx.Response) -> float | None:
    # value is either a delay in seconds or a timestamp
    value = response.headers.get("Retry-After")
    max_retry_delay = 120.0

    if not value:
        return None

    try:  # try seconds
        return (min(float(value), max_retry_delay) if value > 0.0
                else max_retry_delay)

    except ValueError:
        try:  # try datetime
            return max(
                0.0,
                min(
                    parsedate_to_datetime(value).timestamp() - time.time(),
                    max_retry_delay
                )
            )

        except (TypeError, ValueError):  # neither parsed
            print("Failed to parse Retry-After as seconds or datetime")
            return None

"""
RobotsFetcher: fetches robots.txt (politely - with retries, waits)
once per origin.
"""
from __future__ import annotations

import httpx

from ascendingscraping.requests.polite_requester import (
    Disallowed,
    PoliteRequester,
    DelayTooLarge
)
from ascendingscraping.domain.url import URL
from urllib.robotparser import RobotFileParser


def _parser(
        text: str = "",
        allow_all: bool = False,
        disallow_all: bool = False
) -> RobotFileParser:
    robot_parser = RobotFileParser()
    robot_parser.parse(text.splitlines())
    robot_parser.allow_all, robot_parser.disallow_all = allow_all, disallow_all
    return robot_parser


class RobotsFetcher:
    def __init__(self,
                 client: httpx.Client,
                 politeness: PoliteRequester,
                 user_agent: str):
        self.client = client
        self.politeness = politeness
        self.user_agent = user_agent
        self._cache: dict[str, RobotFileParser] = {}

    def rules_for(self, url: URL) -> RobotFileParser:
        origin = url.origin
        if origin not in self._cache:
            self._cache[origin] = self._fetch(origin)

        return self._cache[origin]

    def _fetch(self, origin: str) -> RobotFileParser:
        robots_url = URL(origin + "/robots.txt")

        def same_host_only(target: URL) -> None:
            if target.host != robots_url.host:
                raise Disallowed(f"{robots_url} redirects off-host: {target}")

        try:
            response = self.politeness.send_following_redirects(
                self.client, robots_url, admit_redirect=same_host_only
            )

        except (httpx.HTTPError, Disallowed) as e:
            print(
                "robots.txt unreachable for %s (%s): disallowing all",
                origin,
                e
            )

            return _parser(disallow_all=True)

        except (DelayTooLarge) as e:
            if response.status_code == 429:
                return _parser(allow_all=True)

            print(
                "robots.txt crawl-delay too large. Disallowing",
                origin,
                e
            )

            return _parser(disallow_all=True)

        if response.status_code >= 500:  # Assume disallow
            return _parser(disallow_all=True)

        if response.status_code >= 400:  # no robots.txt => everything allowed
            return _parser(allow_all=True)

        return _parser(response.text)

    def allowed(self, url: URL) -> bool:
        return self.rules_for(url).can_fetch(self.user_agent, str(url))

    def crawl_delay(self, url: URL) -> float | None:
        delay = self.rules_for(url).crawl_delay(self.user_agent)
        return float(delay) if delay is not None else None

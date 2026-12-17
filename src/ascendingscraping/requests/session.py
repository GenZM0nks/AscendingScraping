"""
Session: wires Configuration -> PoliteRequester, RobotsFetcher,
Domains and API-agents.

You may wonder why an agent can "search",
and a session "gets", which goes through a domain's get().

The reason is that agents merely return results to be scraped later
from their respective APIs.

An agent just finds potentially relevant URLs, which are then
fetched in full by the session through a domain,
which goes trough the PoliteRequester, ...

As such, this module allows scraping and crawling.
"""

from __future__ import annotations

import time

import httpx

from ascendingscraping.scraping_agents import ApiAgent, make_agent
from ascendingscraping.config.config import Configuration
from ascendingscraping.domain.domain import Disallowed, Domain
from ascendingscraping.requests.limits import limit_body
from ascendingscraping.requests.polite_requester import PoliteRequester
from ascendingscraping.requests.robots import RobotsFetcher
from ascendingscraping.domain.url import URL


class Session:
    def __init__(self,
                 config: Configuration,
                 transport: httpx.BaseTransport | None = None,
                 sleep=time.sleep,
                 clock=time.monotonic,
                 ):
        self.configuration = config

        politeness = self.configuration.politeness
        self.client = httpx.Client(
            headers={"User-Agent": config.user_agent},
            timeout=politeness.timeout_seconds,
            transport=transport,
            event_hooks={"response": [limit_body(
                politeness.max_response_bytes,
                politeness.max_response_seconds,
                clock,
            )]},
        )

        # One instance on purpose, shared by RobotsFetcher and every Domain:
        # it holds the per-host spacing state, so robots.txt, API calls and
        # page fetches to the same host are all spaced against each other.
        # Session never sends through it, so it isn't kept as an attribute.
        polite_requester = PoliteRequester(
            self.configuration.politeness, sleep=sleep, clock=clock
        )
        self.robots = RobotsFetcher(
            self.client, polite_requester, config.user_agent
        )

        self.domains = {
            e.name: Domain(
                e,
                allowlist=config.allowlist,
                robots=self.robots,
                polite_requester=polite_requester,
                client=self.client,
                max_pages=config.max_pages,
                max_failed_pages=config.max_failed_pages,
            )
            for e in config.allowlist
        }

    def domain(self, name: str) -> Domain:
        try:
            return self.domains[name]
        except KeyError:
            raise KeyError(f"{name!r} is not on the allowlist") from None

    def domain_for(self, url: str | URL) -> Domain:
        u = url if isinstance(url, URL) else URL(url)
        entry = self.configuration.allowlist.entry_for(u)

        if entry is None:
            raise Disallowed(f"{u} is not on the allowlist")

        return self.domains[entry.name]

    def agent(self, name: str) -> ApiAgent:
        return make_agent(self.domain(name))

    def get(self, url: str | URL) -> httpx.Response:
        """Fetch a page URL through whichever allowlisted Domain owns it."""
        return self.domain_for(url).get(url)

    def close(self) -> None:
        self.client.close()

    def __enter__(self) -> Session:
        return self  # This allows us to do with Session() as s...

    def __exit__(self, exception_type, exception_value, traceback) -> None:
        self.close()  # This allows us to do with Session() as s...

"""
Seeds: where a crawl starts.

1. Every allowlist entry's static `seeds` from config.yaml.
2. crawl.seed_queries: for each language, each query goes to the search
   API of every entry serving that language (e.g. a Danish query goes to
   da.wikipedia, da.wiktionary and ms-learn with locale da-dk, never to
   en.wikipedia). Search calls go through the Domain like any request,
   but don't count against max_pages.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator

import httpx

from ascendingscraping.config.config import Configuration
from ascendingscraping.crawler.canonical import canonical
from ascendingscraping.domain.allowlist import AllowlistEntry
from ascendingscraping.domain.domain import PageBudgetExceeded
from ascendingscraping.domain.url import URL
from ascendingscraping.requests.polite_requester import (
    DelayTooLarge,
    Disallowed,
)
from ascendingscraping.requests.session import Session
from ascendingscraping.scraping_agents import ApiError

log = logging.getLogger(__name__)

# Expected ways a search fails, logged as a one-line warning. Anything else
# is a bug and is logged with its traceback. Either way the crawl goes on.
SEARCH_ERRORS = (
    httpx.HTTPError, Disallowed, DelayTooLarge, PageBudgetExceeded, ApiError,
)


def seed_urls(session: Session, config: Configuration) -> Iterator[URL]:
    for entry in config.allowlist:
        yield from entry.seeds

    for language, queries in config.crawl.seed_queries.items():
        for entry in config.allowlist:
            if language in entry.languages and entry.api is not None:
                yield from _search_seeds(
                    session, entry, language, queries,
                    config.crawl.seed_query_limit,
                )


def _search_seeds(
    session: Session,
    entry: AllowlistEntry,
    language: str,
    queries: tuple[str, ...],
    limit: int,
) -> Iterator[URL]:
    try:
        agent = session.agent(entry.name)
    except ValueError as error:  # unknown api.type
        log.error("seed search %s skipped: %s", entry.name, error)
        return

    for query in queries:
        try:
            results = agent.search(query, limit=limit, language=language)
        except SEARCH_ERRORS as error:
            log.warning("seed search %s %r failed: %s", entry.name, query,
                        error)
            continue
        except Exception:
            log.exception("seed search %s %r crashed", entry.name, query)
            continue

        for result in results:
            url = canonical(result.url, base=entry.base_url)
            if url is not None:
                yield url

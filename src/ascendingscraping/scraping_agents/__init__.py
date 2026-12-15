"""
API-agents, picked per domain by `api.type`.
A new API = a new ApiAgent subclass here.

This is a module, by the way.
"""

from __future__ import annotations

from ascendingscraping.domain.domain import Domain
from ascendingscraping.scraping_agents.base_agent import (
    ApiAgent,
    ApiError,
    SearchResult,
)
from ascendingscraping.scraping_agents.mediawiki import MediaWikiAgent
from ascendingscraping.scraping_agents.mslearn import MsLearnAgent

AGENTS: dict[str, type[ApiAgent]] = {
    cls.kind: cls for cls in (MediaWikiAgent, MsLearnAgent)
}


def make_agent(domain: Domain) -> ApiAgent:
    kind = domain.entry.api.type if domain.entry.api else None
    try:
        return AGENTS[kind](domain)
    except KeyError:
        raise ValueError(f"{domain.name}: unknown api.type {kind!r}") from None


__all__ = [
    "AGENTS", "ApiAgent", "ApiError", "MediaWikiAgent",
    "MsLearnAgent", "SearchResult", "make_agent"
]

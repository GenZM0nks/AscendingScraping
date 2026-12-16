from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from ascendingscraping.domain.allowlist import ApiConfiguration
from ascendingscraping.domain.url import URL
from ascendingscraping.scraping_agents.mediawiki import (
    MediaWikiAgent,
    MediaWikiApiError,
)


def _agent(response: httpx.Response) -> MediaWikiAgent:
    domain = Mock()
    domain.name = "en.wikipedia"
    domain.entry = SimpleNamespace(
        base_url="https://en.wikipedia.org",
        api=ApiConfiguration(
            "mediawiki",
            URL("https://en.wikipedia.org/w/api.php"),
            check_robots=False,
        ),
    )
    domain.call_api.return_value = response
    return MediaWikiAgent(domain)


def _with_request(response: httpx.Response) -> httpx.Response:
    # raise_for_status() needs a request attached
    response.request = httpx.Request(
        "GET", "https://en.wikipedia.org/w/api.php"
    )
    return response


def test_search_returns_results():
    agent = _agent(_with_request(httpx.Response(200, json={
        "query": {"search": [{"title": "Monk", "timestamp": "2026-01-01"}]}
    })))

    results = agent.search("monk")

    assert [r.url for r in results] == ["https://en.wikipedia.org/wiki/Monk"]


def test_search_raises_on_maxlag_left_after_retries():
    agent = _agent(_with_request(httpx.Response(200, json={
        "error": {
            "code": "maxlag",
            "info": "Waiting for db1: 7 seconds lagged"
        }
    })))

    with pytest.raises(MediaWikiApiError, match="maxlag"):
        agent.search("monk")


def test_search_keeps_returning_empty_results_on_other_api_errors():
    agent = _agent(_with_request(httpx.Response(200, json={
        "error": {"code": "badvalue", "info": "Unrecognized value"}
    })))

    assert agent.search("monk") == []

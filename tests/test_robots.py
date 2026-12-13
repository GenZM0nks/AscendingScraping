"""Credit goes to ChatGPT"""
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from ascendingscraping.requests.polite_requester import PoliteRequester
from ascendingscraping.requests.robots import RobotsFetcher, _parser
from ascendingscraping.domain.url import URL


@pytest.fixture
def fetcher():
    return RobotsFetcher(
        client=None,
        politeness=None,
        user_agent="ExampleBot",
    )


def cache_rules(fetcher, url: URL, text: str = "", *,
                allow_all: bool = False, disallow_all: bool = False) -> None:
    fetcher._cache[url.origin] = _parser(
        text,
        allow_all=allow_all,
        disallow_all=disallow_all,
    )


@pytest.mark.parametrize(
    ("robots_txt", "path", "expected"),
    [
        ("User-agent: *\nDisallow: /private", "/public", True),
        ("User-agent: *\nDisallow: /private", "/private/page", False),
        ("User-agent: *\nAllow: /", "/anything", True),
    ],
)
def test_allowed_uses_robots_rules(fetcher, robots_txt, path, expected):
    url = URL(f"https://example.com{path}")
    cache_rules(fetcher, url, robots_txt)

    assert fetcher.allowed(url) is expected


def test_allowed_respects_allow_all(fetcher):
    url = URL("https://example.com/page")
    cache_rules(fetcher, url, allow_all=True)

    assert fetcher.allowed(url) is True


def test_allowed_respects_disallow_all(fetcher):
    url = URL("https://example.com/page")
    cache_rules(fetcher, url, disallow_all=True)

    assert fetcher.allowed(url) is False


def test_crawl_delay_returns_float(fetcher):
    url = URL("https://example.com/page")
    cache_rules(fetcher, url, "User-agent: *\nCrawl-delay: 5")

    assert fetcher.crawl_delay(url) == 5.0


def test_crawl_delay_returns_none_when_unspecified(fetcher):
    url = URL("https://example.com/page")
    cache_rules(fetcher, url, "User-agent: *\nDisallow: /private")

    assert fetcher.crawl_delay(url) is None


def _fetcher_with(responses):
    config = SimpleNamespace(
        delay_seconds=1.0, max_crawl_delay_seconds=10.0,
        max_retries=1, max_redirects=2, max_retry_delay_seconds=120.0,
    )
    requester = PoliteRequester(config, sleep=lambda _: None)
    client = Mock()
    client.get.side_effect = responses
    fetcher = RobotsFetcher(
        client=client, politeness=requester, user_agent="ExampleBot"
    )
    return fetcher, client, config


def test_rules_disallow_all_after_configured_max_redirects():
    loop = httpx.Response(302, headers={"Location": "/robots.txt"})
    fetcher, client, config = _fetcher_with(lambda *_: loop)

    assert fetcher.allowed(URL("https://example.com/page")) is False
    assert client.get.call_count == config.max_redirects + 1

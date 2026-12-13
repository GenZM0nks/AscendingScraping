"""Thanks again, ChatGPT"""
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from ascendingscraping.domain.domain import (
    Disallowed,
    Domain,
    PageBudgetExceeded,
    URL,
)


@pytest.fixture
def domain():
    # Fake AllowlistEntry {name: "example", api: {}}
    entry = SimpleNamespace(name="example", api={})

    allowlist = Mock()
    allowlist.entry_for.return_value = entry

    robots = Mock()
    robots.allowed.return_value = True
    robots.crawl_delay.return_value = 2.5

    client = Mock()
    response = httpx.Response(200)

    polite_requester = Mock()
    polite_requester.send_following_redirects.return_value = response

    instance = Domain(
        entry=entry,
        allowlist=allowlist,
        robots=robots,
        polite_requester=polite_requester,
        client=client,
        max_pages=3,
    )

    return (
        instance, entry, allowlist, robots, polite_requester, client, response
    )


def test_get_accepts_string_url_and_sends_request(domain):
    instance, _, _, robots, requester, client, response = domain
    url = URL("https://example.com/page")

    result = instance.get(str(url))

    assert result is response
    assert instance.pages_fetched == 1
    robots.allowed.assert_called_once_with(url)
    robots.crawl_delay.assert_called_once_with(url)
    requester.send_following_redirects.assert_called_once_with(
        client, url, crawl_delay=2.5,
        admit_redirect=instance._admit_redirect,
    )


def test_get_accepts_url_and_adds_params(domain):
    instance, _, _, _, requester, client, response = domain
    url = URL("https://example.com/search")
    expected_url = url.with_params({"q": "test"})

    result = instance.get(url, params={"q": "test"})

    assert result is response
    requester.send_following_redirects.assert_called_once_with(
        client, expected_url, crawl_delay=2.5,
        admit_redirect=instance._admit_redirect,
    )


def test_get_rejects_url_not_on_allowlist(domain):
    instance, _, allowlist, robots, requester, *_ = domain
    allowlist.entry_for.return_value = object()
    url = URL("https://other.example/page")

    with pytest.raises(Disallowed, match="not on the allowlist"):
        instance.get(url)

    assert instance.pages_fetched == 0
    robots.allowed.assert_not_called()
    requester.send_following_redirects.assert_not_called()


def test_get_rejects_url_disallowed_by_robots(domain):
    instance, _, _, robots, requester, *_ = domain
    robots.allowed.return_value = False
    url = URL("https://example.com/private")

    with pytest.raises(Disallowed, match="disallowed by robots.txt"):
        instance.get(url)

    assert instance.pages_fetched == 0
    robots.crawl_delay.assert_not_called()
    requester.send_following_redirects.assert_not_called()


def test_get_skips_robots_checks_when_disabled(domain):
    instance, _, _, robots, requester, client, response = domain
    url = URL("https://example.com/page")

    result = instance.get(url, check_robots=False)

    assert result is response
    assert instance.pages_fetched == 1
    robots.allowed.assert_not_called()
    robots.crawl_delay.assert_not_called()
    requester.send_following_redirects.assert_called_once_with(
        client, url, crawl_delay=None,
        admit_redirect=instance._admit_redirect,
    )


def test_get_raises_when_page_budget_is_exhausted(domain):
    instance, _, _, robots, requester, _, _ = domain
    instance.pages_fetched = instance.max_pages
    url = URL("https://example.com/page")

    with pytest.raises(PageBudgetExceeded, match="max_pages=3 reached"):
        instance.get(url)

    assert instance.pages_fetched == instance.max_pages
    robots.allowed.assert_not_called()
    requester.send_following_redirects.assert_not_called()


def test_admit_redirect_checks_allowlist_and_robots(domain):
    instance, _, allowlist, robots, *_ = domain
    target = URL("https://example.com/moved")

    assert instance._admit_redirect(target) == 2.5
    allowlist.entry_for.assert_called_once_with(target)
    robots.allowed.assert_called_once_with(target)
    assert instance.pages_fetched == 0  # the chain counts as one page


def test_admit_redirect_rejects_target_off_the_allowlist(domain):
    instance, _, allowlist, robots, *_ = domain
    allowlist.entry_for.return_value = None

    with pytest.raises(Disallowed, match="not on the allowlist"):
        instance._admit_redirect(URL("https://evil.example/"))

    robots.allowed.assert_not_called()


def test_admit_redirect_checks_robots_even_when_get_skips_them(domain):
    instance, _, _, robots, *_ = domain
    instance.get(URL("https://example.com/api"), check_robots=False)
    robots.allowed.return_value = False

    with pytest.raises(Disallowed, match="disallowed by robots.txt"):
        instance._admit_redirect(URL("https://example.com/private"))

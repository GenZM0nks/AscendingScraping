"""Thanks again, ChatGPT"""
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from ascendingscraping.domain.domain import (
    Disallowed,
    Domain,
    FailedPageBudgetExceeded,
    PageBudgetExceeded,
    URL,
)


@pytest.fixture
def domain():
    # Fake AllowlistEntry {name: "example", api: {}}
    entry = SimpleNamespace(
        name="example", api={}, is_api_endpoint=lambda url: False
    )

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
        max_failed_pages=2,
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


def _with_api(entry, check_robots=True):
    entry.api = SimpleNamespace(
        url=URL("https://example.com/api"), check_robots=check_robots
    )
    entry.is_api_endpoint = lambda url: url.path == "/api"


def test_call_api_adds_params_to_the_api_endpoint(domain):
    instance, entry, _, _, requester, client, response = domain
    _with_api(entry)

    result = instance.call_api({"q": "test"})

    assert result is response
    assert instance.pages_fetched == 0  # API calls are not pages
    requester.send_following_redirects.assert_called_once_with(
        client, URL("https://example.com/api").with_params({"q": "test"}),
        crawl_delay=2.5, admit_redirect=instance._admit_api_redirect,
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


def test_call_api_skips_robots_checks_when_disabled(domain):
    instance, entry, _, robots, requester, client, response = domain
    _with_api(entry, check_robots=False)

    result = instance.call_api({})

    assert result is response
    assert instance.pages_fetched == 0
    robots.allowed.assert_not_called()
    robots.crawl_delay.assert_not_called()
    requester.send_following_redirects.assert_called_once_with(
        client, URL("https://example.com/api"), crawl_delay=None,
        admit_redirect=instance._admit_api_redirect,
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


def _response(status, url="https://example.com/dead"):
    return httpx.Response(status, request=httpx.Request("GET", url))


def test_error_status_counts_as_failed_not_fetched(domain):
    instance, _, _, _, requester, _, _ = domain
    dead = _response(404)
    requester.send_following_redirects.return_value = dead

    with pytest.raises(httpx.HTTPStatusError, match="Got status 404") as e:
        instance.get(URL("https://example.com/dead"))

    assert e.value.response is dead
    assert e.value.response.status_code == 404
    assert instance.pages_fetched == 0
    assert instance.pages_failed == 1


@pytest.mark.parametrize("status", [204, 304, 429, 503])
def test_any_non_200_status_raises_with_its_response(domain, status):
    instance, _, _, _, requester, _, _ = domain
    requester.send_following_redirects.return_value = _response(status)

    with pytest.raises(httpx.HTTPStatusError) as e:
        instance.get(URL("https://example.com/dead"))

    assert e.value.response.status_code == status


@pytest.mark.parametrize("error", [
    httpx.ConnectError("down"),
    Disallowed("redirect refused"),
    httpx.TooManyRedirects("loop"),
])
def test_requester_errors_count_as_failed(domain, error):
    instance, _, _, _, requester, _, _ = domain
    requester.send_following_redirects.side_effect = error

    with pytest.raises(type(error)):
        instance.get(URL("https://example.com/page"))

    assert instance.pages_fetched == 0
    assert instance.pages_failed == 1


def test_get_stops_once_failed_budget_is_exhausted(domain):
    instance, _, _, robots, requester, _, _ = domain
    requester.send_following_redirects.return_value = _response(404)

    for _ in range(instance.max_failed_pages):
        with pytest.raises(httpx.HTTPStatusError):
            instance.get(URL("https://example.com/dead"))

    requester.send_following_redirects.reset_mock()
    robots.allowed.reset_mock()

    with pytest.raises(
        FailedPageBudgetExceeded, match="max_failed_pages=2 reached"
    ):
        instance.get(URL("https://example.com/another"))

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


def test_admit_redirect_checks_robots_even_when_api_call_skips_them(domain):
    instance, entry, _, robots, *_ = domain
    _with_api(entry, check_robots=False)
    instance.call_api({})
    robots.allowed.return_value = False

    with pytest.raises(Disallowed, match="disallowed by robots.txt"):
        instance._admit_redirect(URL("https://example.com/private"))

"""I'd like to thank ChatGPT again."""
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from ascendingscraping.requests.polite_requester import PoliteRequester
import ascendingscraping.requests.polite_requester as requester_module
from ascendingscraping.domain.url import URL


@pytest.fixture
def config():
    return SimpleNamespace(
        delay_seconds=0.5,
        max_crawl_delay_seconds=10.0,
        max_retries=2,
        max_redirects=2,
        max_retry_delay_seconds=120.0,
    )


@pytest.fixture
def fake_time():
    state = {"now": 100.0, "slept": []}

    def clock():
        return state["now"]

    def sleep(seconds):
        state["slept"].append(seconds)
        state["now"] += seconds

    return state, clock, sleep


def test_send_returns_response_without_retry(config, fake_time):
    state, clock, sleep = fake_time
    requester = PoliteRequester(config, clock=clock, sleep=sleep)
    response = httpx.Response(200)
    client = Mock()
    client.get.return_value = response

    url = URL("https://example.com/path")
    result = requester.send(client, url)

    assert result is response
    client.get.assert_called_once_with("https://example.com/path")
    assert state["slept"] == []


def test_send_retries_retryable_status_then_returns_success(
    config, fake_time, monkeypatch
):
    state, clock, sleep = fake_time
    requester = PoliteRequester(config, clock=clock, sleep=sleep)
    retry_response = httpx.Response(503)
    success_response = httpx.Response(200)
    client = Mock()
    client.get.side_effect = [retry_response, success_response]

    monkeypatch.setattr(requester_module, "_retry_after", lambda *_: 3.0)

    result = requester.send(client, URL("https://example.com/path"))

    assert result is success_response
    assert client.get.call_count == 2
    assert state["slept"] == [3.0]


def test_send_retries_transport_error(config, fake_time):
    state, clock, sleep = fake_time
    requester = PoliteRequester(config, clock=clock, sleep=sleep)
    client = Mock()
    client.get.side_effect = [
        httpx.ConnectError("connection failed"),
        httpx.Response(200),
    ]

    result = requester.send(client, URL("https://example.com/path"))

    assert result.status_code == 200
    assert client.get.call_count == 2
    # First retry uses min(2**1, 30) = 2.
    assert state["slept"] == [2]


def test_send_returns_transport_error_after_exhausting_retries(
    config, fake_time
):
    _, clock, sleep = fake_time
    requester = PoliteRequester(config, clock=clock, sleep=sleep)
    client = Mock()
    client.get.side_effect = httpx.ConnectError("connection failed")

    with pytest.raises(
        httpx.TransportError,
        match=(
            "unreachable: exhausted "
            f"{requester.polite_configuration.max_retries}"
            " retries"
        )
    ):
        requester.send(client, URL("https://example.com/path"))

    assert client.get.call_count == config.max_retries + 1


def test_send_waits_for_next_request_to_same_host(config, fake_time):
    state, clock, sleep = fake_time
    requester = PoliteRequester(config, clock=clock, sleep=sleep)
    client = Mock()
    client.get.return_value = httpx.Response(200)

    requester.send(client, URL("https://example.com/one"))
    requester.send(client, URL("https://example.com/two"))

    assert state["slept"] == [config.delay_seconds]


def _maxlag_response(retry_after: str | None = None) -> httpx.Response:
    headers = {"X-Database-Lag": "7"}
    if retry_after is not None:
        headers["Retry-After"] = retry_after

    return httpx.Response(
        200,
        headers=headers,
        json={"error": {
            "code": "maxlag", "info": "Waiting for db1: 7 seconds lagged"
        }},
    )


def test_send_retries_maxlag_using_retry_after(config, fake_time):
    state, clock, sleep = fake_time
    requester = PoliteRequester(config, clock=clock, sleep=sleep)
    success_response = httpx.Response(200, json={"query": {}})
    client = Mock()
    client.get.side_effect = [_maxlag_response("8"), success_response]

    result = requester.send(client, URL("https://example.com/w/api.php"))

    assert result is success_response
    assert client.get.call_count == 2
    assert state["slept"] == [8.0]


def test_send_waits_at_least_five_seconds_on_maxlag(config, fake_time):
    state, clock, sleep = fake_time
    requester = PoliteRequester(config, clock=clock, sleep=sleep)
    client = Mock()
    client.get.side_effect = [_maxlag_response("1"), httpx.Response(200)]

    requester.send(client, URL("https://example.com/w/api.php"))

    assert state["slept"] == [requester_module.MIN_MAXLAG_WAIT_SECONDS]


def test_send_returns_maxlag_response_after_exhausting_retries(
    config, fake_time
):
    _, clock, sleep = fake_time
    requester = PoliteRequester(config, clock=clock, sleep=sleep)
    client = Mock()
    client.get.side_effect = lambda _: _maxlag_response()

    result = requester.send(client, URL("https://example.com/w/api.php"))

    assert result.json()["error"]["code"] == "maxlag"
    assert client.get.call_count == config.max_retries + 1


def test_send_does_not_retry_other_api_errors(config, fake_time):
    state, clock, sleep = fake_time
    requester = PoliteRequester(config, clock=clock, sleep=sleep)
    response = httpx.Response(200, json={"error": {"code": "badvalue"}})
    client = Mock()
    client.get.return_value = response

    assert requester.send(
        client, URL("https://example.com/w/api.php")
    ) is response
    assert client.get.call_count == 1
    assert state["slept"] == []


def _redirect(location: str) -> httpx.Response:
    return httpx.Response(301, headers={"Location": location})


def test_send_following_redirects_follows_with_delay(config, fake_time):
    state, clock, sleep = fake_time
    requester = PoliteRequester(config, clock=clock, sleep=sleep)
    final = httpx.Response(200)
    client = Mock()
    client.get.side_effect = [_redirect("/moved"), final]
    admit = Mock(return_value=4.0)

    result = requester.send_following_redirects(
        client, URL("https://example.com/page"), admit_redirect=admit
    )

    assert result is final
    admit.assert_called_once_with(URL("https://example.com/moved"))
    client.get.assert_called_with("https://example.com/moved")
    assert state["slept"] == [4.0]  # the target's crawl delay was used


def test_send_following_redirects_refuses(config, fake_time):
    _, clock, sleep = fake_time
    requester = PoliteRequester(config, clock=clock, sleep=sleep)
    client = Mock()
    client.get.return_value = _redirect("https://evil.example/")
    admit = Mock(side_effect=requester_module.Disallowed("nope"))

    with pytest.raises(requester_module.Disallowed):
        requester.send_following_redirects(
            client, URL("https://example.com/page"), admit_redirect=admit
        )

    assert client.get.call_count == 1


def test_send_following_does_not_follow_non_http(config, fake_time):
    _, clock, sleep = fake_time
    requester = PoliteRequester(config, clock=clock, sleep=sleep)
    client = Mock()
    client.get.return_value = _redirect("ftp://example.com/file")

    with pytest.raises(requester_module.Disallowed, match="invalid URL"):
        requester.send_following_redirects(
            client, URL("https://example.com/page"), admit_redirect=Mock()
        )


def test_send_following_redirects_max_redirects(config, fake_time):
    _, clock, sleep = fake_time
    requester = PoliteRequester(config, clock=clock, sleep=sleep)
    client = Mock()
    client.get.return_value = _redirect("/loop")
    admit = Mock(return_value=None)

    with pytest.raises(httpx.TooManyRedirects, match="Exceeded 2 redirects"):
        requester.send_following_redirects(
            client, URL("https://example.com/page"), admit_redirect=admit
        )

    assert client.get.call_count == config.max_redirects + 1
    assert admit.call_count == config.max_redirects


def _retry_after_response(value: str) -> httpx.Response:
    return httpx.Response(503, headers={"Retry-After": value})


def test_retry_after_accepts_seconds_up_to_max():
    response = _retry_after_response("120")
    assert requester_module._retry_after(response, 120.0) == 120.0


def test_retry_after_raises_when_seconds_exceed_max():
    response = _retry_after_response("121")
    with pytest.raises(requester_module.DelayTooLarge):
        requester_module._retry_after(response, 120.0)

"""ChatGPT wrote these tests. I just reviewed and refined them."""

import pytest

from ascendingscraping.domain.url import URL
from ascendingscraping.domain.allowlist import (
    Allowlist,
    AllowlistEntry,
    ApiConfiguration,
)


def test_rejects_url_on_same_host_when_patterns_are_empty():
    entry = AllowlistEntry(name="service", base_url=URL("https://example.com"))

    assert not entry.permits(URL("https://example.com/anything"))


def test_rejects_url_on_different_host():
    entry = AllowlistEntry(name="service", base_url=URL("https://example.com"))

    assert not entry.permits(URL("https://other.example/path"))


def test_url_allow_pattern_must_match():
    entry = AllowlistEntry(
        name="service",
        base_url=URL("https://example.com"),
        url_allow=(r"^https://example.com/public/",),
    )

    assert entry.permits(URL("https://example.com/public/items"))
    assert not entry.permits(URL("https://example.com/private/items"))


def test_any_matching_pattern_permits_url():
    entry = AllowlistEntry(
        name="service",
        base_url=URL("https://example.com"),
        url_allow=(
            r"^https://example.com/v1/",
            r"^https://example.com/health$"
        ),
    )

    assert entry.permits(URL("https://example.com/health"))
    assert entry.permits(URL("https://example.com/v1/health"))
    assert not entry.permits(URL("https://example.com/private"))


def test_url_allow_pattern_is_applied_to_decoded_url():
    entry = AllowlistEntry(
        name="service",
        base_url=URL("https://example.com"),
        url_allow=(r"^https://example.com/public files/",),
    )

    assert entry.permits(URL("https://example.com/public%20files/item"))


def test_api_endpoint_is_permitted_without_matching_url_allow():
    entry = AllowlistEntry(
        name="service",
        base_url=URL("https://example.com"),
        api=ApiConfiguration("mediawiki", URL("https://example.com/api")),
        url_allow=(r"^https://example.com/public/",),
    )

    assert entry.permits(URL("https://example.com/api"))
    assert not entry.permits(URL("https://example.com/private"))


def test_api_endpoint_match_ignores_query_string():
    entry = AllowlistEntry(
        name="service",
        base_url=URL("https://example.com"),
        api=ApiConfiguration("mediawiki", URL("https://example.com/api")),
        url_allow=(r"^https://example.com/public/",),
    )

    assert entry.permits(URL("https://example.com/api?key=value"))


def test_api_endpoint_match_does_not_match_a_different_path():
    entry = AllowlistEntry(
        name="service",
        base_url=URL("https://example.com"),
        api=ApiConfiguration("mediawiki", URL("https://example.com/api")),
        url_allow=(r"^https://example.com/public/",),
    )

    assert not entry.permits(URL("https://example.com/api/extra"))


def test_allowlist_rejects_duplicate_names():
    entries = [
        AllowlistEntry(name="service", base_url=URL("https://one.example")),
        AllowlistEntry(name="service", base_url=URL("https://two.example")),
    ]

    with pytest.raises(ValueError, match="names must be unique"):
        Allowlist(entries)


def test_get_returns_entry_with_matching_name():
    entry = AllowlistEntry(name="service", base_url=URL("https://example.com"))
    allowlist = Allowlist([entry])

    assert allowlist.get("service") is entry


def test_get_raises_for_unknown_name():
    allowlist = Allowlist([])

    with pytest.raises(KeyError, match="not on the allowlist"):
        allowlist.get("missing")


def test_api_endpoint_match_compares_normalized_urls():
    entry = AllowlistEntry(
        name="service",
        base_url=URL("https://example.com"),
        api=ApiConfiguration(
            "mediawiki", URL("https://EXAMPLE.com:443/w/./api.php")
        ),
        url_allow=(r"^https://example.com/public/",),
    )

    assert entry.permits(URL("https://example.com/w/x/../api.php?a=1"))
    assert not entry.permits(URL("http://example.com/w/api.php"))


def test_url_deny_overrides_url_allow_on_decoded_url():
    entry = AllowlistEntry(
        name="wiki",
        base_url=URL("https://da.example"),
        url_allow=(r"^https://da\.example/wiki/",),
        url_deny=(r"/wiki/(Speciel|Hjælp):", r"[?&]oldid="),
    )

    assert entry.permits(URL("https://da.example/wiki/København"))
    assert not entry.permits(URL("https://da.example/wiki/Speciel:Tilfældig"))
    assert not entry.permits(URL("https://da.example/wiki/Hj%C3%A6lp:X"))
    assert not entry.permits(URL("https://da.example/wiki/X?oldid=1"))

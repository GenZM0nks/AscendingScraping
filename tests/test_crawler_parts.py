"""Unit tests for the crawler's small parts: canonical, page info, language."""

import pytest

from ascendingscraping.crawler.canonical import canonical, crawlable
from ascendingscraping.crawler.frontier import Frontier
from ascendingscraping.crawler.page_info import extract_page_info
from ascendingscraping.domain.allowlist import (
    Allowlist,
    AllowlistEntry,
    ApiConfiguration,
)
from ascendingscraping.domain.url import URL


@pytest.mark.parametrize("href, expected", [
    ("B#section", "https://w.example/wiki/B"),
    ("/wiki/C", "https://w.example/wiki/C"),
    ("//other.example/x", "https://other.example/x"),
    ("mailto:a@b.c", None),
    ("javascript:void(0)", None),
    ("#top", "https://w.example/wiki/A"),
    ("http://[::1", None),  # urljoin itself raises on these two
    ("https://℀.org/", None),
])
def test_canonical_resolves_and_drops_fragment(href, expected):
    result = canonical(href, base="https://w.example/wiki/A")
    assert (result.raw if result else None) == expected


def test_crawlable_excludes_api_endpoint_and_denied():
    entry = AllowlistEntry(
        name="w",
        base_url=URL("https://w.example"),
        api=ApiConfiguration("mediawiki", URL("https://w.example/w/api.php")),
        url_allow=("^https://w[.]example/",),
        url_deny=("Special:",),
    )
    allowlist = Allowlist([entry])

    assert crawlable(URL("https://w.example/wiki/A"), allowlist) is entry
    assert crawlable(URL("https://w.example/w/api.php"), allowlist) is None

    assert crawlable(
        URL("https://w.example/wiki/Special:X"), allowlist
    ) is None

    assert crawlable(URL("https://x.example/wiki/A"), allowlist) is None


def test_frontier_deduplicates():
    frontier = Frontier()
    a, b = URL("https://w.example/a"), URL("https://w.example/b")

    assert frontier.add(a) and frontier.add(b)
    assert not frontier.add(a)
    frontier.mark_seen(URL("https://w.example/c"))
    assert not frontier.add(URL("https://w.example/c"))


def test_page_info_collects_everything():
    info = extract_page_info(
        "<html LANG='da'><head><base href='/base/'><base href='/ignored/'>"
        "<LINK REL='Alternate CANONICAL' href='/canon'>"
        "<meta NAME='ROBOTS' content='NoIndex, follow'>"
        "<style>.x{}</style><script>var a;</script></head>"
        "<body>Hej <a href='x' rel='NOFOLLOW'>X <b>bold</b></a>"
        "<a href='y'>Y<a href='z'>Z</a>"
        "<a href>no value</a><a href=''>empty</a><a>no href</a></body></html>"
    )

    assert info.lang == "da"
    assert info.base_href == "/base/"  # only the first <base> counts
    assert info.canonical_href == "/canon"
    assert info.noindex and not info.nofollow
    # An <a> inside an unclosed <a> closes it (HTML5 rules); links without
    # a usable href are dropped.
    assert [(link.href, link.anchor_text, link.nofollow)
            for link in info.links] == [
        ("x", "X bold", True), ("y", "Y", False), ("z", "Z", False)]


def test_page_info_content_id_keeps_only_links_inside_it():
    info = extract_page_info(
        "<a href='nav'>Main info</a>"
        "<article id='content'><div><a href='in1'>1</a></div>"
        "<article><a href='in2'>2</a></article><a href='in3'>3</a></article>"
        "<footer><a href='foot'>f</a></footer>",
        content_id="content",
    )

    assert [link.href for link in info.links] == ["in1", "in2", "in3"]


def test_page_info_content_id_missing_falls_back_to_all_links():
    info = extract_page_info(
        "<a href='a'>a</a><div><a href='b'>b</a></div>",
        content_id="mw-content-text",
    )

    assert [link.href for link in info.links] == ["a", "b"]

"""
Crawler end to end: a real Session, Domain and Store over
httpx.MockTransport, with a fake clock. Only what needs the whole stack is
tested here; the parts have unit tests (test_crawler_parts, test_store,
test_allowlist, ...).
"""

import sqlite3
import zlib

import httpx
import pytest

from ascendingscraping.config.config import (
    Configuration,
    CrawlConfiguration,
    PolitenessConfiguration,
)
from ascendingscraping.crawler import Crawler, Store
from ascendingscraping.domain.allowlist import Allowlist, AllowlistEntry
from ascendingscraping.domain.url import URL
from ascendingscraping.requests.session import Session

UA = "TestBot/1.0"


def generate_html(body: str, head: str = "", lang: str = "en") -> str:
    return (f"<!doctype html><html lang='{lang}'><head>{head}</head>"
            f"<body>{body}</body></html>")


def generate_allowlist_entry(name, host, **kwargs):
    return AllowlistEntry(
        name=name,
        base_url=URL(f"https://{host}"),
        url_allow=(f"^https://{host.replace('.', '[.]')}/wiki/",),
        **kwargs,  # Allows us to fill out (or not) remaining args dynamically
    )


def make_configuration(entries, max_pages=50, max_failed_pages=10, **crawl):
    return Configuration(
        user_agent=UA,
        max_pages=max_pages,
        max_failed_pages=max_failed_pages,
        politeness=PolitenessConfiguration(max_retries=0),
        allowlist=Allowlist(entries),
        crawl=CrawlConfiguration(**crawl),
    )


class Site:
    def __init__(self, pages):
        self.pages = pages
        self.requests: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/robots.txt"):
            return httpx.Response(404)

        self.requests.append(url)
        page = self.pages.get(url)

        if page is None:
            return httpx.Response(404)

        if callable(page):
            return page(request)

        return httpx.Response(200, text=page,
                              headers={"Content-Type": "text/html"})


@pytest.fixture
def run(tmp_path):
    """
    run(config, site, seeds, resume=False) -> (stats, db connection).
    Every call in a test writes to the same db.
    """
    def _run(config, site, seeds, resume=False):
        clock = {"now": 0.0}

        def sleep(seconds):
            clock["now"] += seconds

        session = Session(config, transport=httpx.MockTransport(site),
                          sleep=sleep, clock=lambda: clock["now"])

        with session, Store(tmp_path / "crawl.db") as store:
            crawler = Crawler(session, store)
            previous = store.previous() if resume else None
            stats = crawler.run((URL(s) for s in seeds), previous)

        return stats, sqlite3.connect(tmp_path / "crawl.db")

    return _run


def get_stored_urls(db):
    return [
        r[0] for r in db.execute(
            "SELECT canonical FROM pages ORDER BY id"
        )
    ]


W = "https://w.example/wiki/"


def edges_from(db, source):
    return db.execute(
        "SELECT destination, anchor_text, on_allowlist FROM links "
        "WHERE source = ?", (source,),
    ).fetchall()


def test_crawl_stores_pages_and_links_in_fifo_order(run):
    page_a = generate_html(
        "<a href='B'>b</a><a href='C#x'>c</a>"
        "<a href='https://elsewhere.example/x'>out</a>",
        lang="da-DK",
    )
    site = Site({
        W + "A": page_a,
        W + "B": generate_html("<a href='/wiki/D'>d</a><a href='C#y'>c</a>"),
        W + "C": generate_html("<a href='A#top'>a</a>"),
        W + "D": generate_html("end"),
    })
    config = make_configuration(
        [generate_allowlist_entry("w", "w.example", language=("en",))]
    )

    stats, db = run(config, site, [W + "A"])

    # FIFO, each page once despite fragments; off-allowlist never requested
    assert site.requests == [W + "A", W + "B", W + "C", W + "D"]
    assert get_stored_urls(db) == [W + "A", W + "B", W + "C", W + "D"]
    assert stats.stored == 4

    blob, language = db.execute(
        "SELECT html, language FROM pages WHERE url = ?", (W + "A",)
    ).fetchone()

    assert zlib.decompress(blob).decode("utf-8") == page_a
    assert language == "da"  # <html lang> beats the entry's language
    assert edges_from(db, W + "A") == [
        (W + "B", "b", 1),
        (W + "C", "c", 1),
        ("https://elsewhere.example/x", "out", 0),  # recorded, not crawled
    ]


def test_redirects_and_canonicals_store_a_page_once(run):
    canon = f"<link rel='canonical' href='{W}Target'>"
    site = Site({
        W + "Old": lambda r: httpx.Response(301, headers={"Location": "New"}),
        W + "New":
            generate_html("<a href='Old'>old</a><a href='Target'>t</a>"),
        W + "Target": generate_html("<a href='Alias'>alias</a>", head=canon),
        W + "Alias": generate_html("same content", head=canon),
    })
    config = make_configuration([generate_allowlist_entry("w", "w.example")])

    _, db = run(config, site, [W + "Old"])

    # New is never requested again; Alias is fetched but not stored
    assert site.requests == [W + "Old", W + "New", W + "Target", W + "Alias"]

    assert db.execute(
        "SELECT url, final_url FROM pages ORDER BY id"
    ).fetchall() == [(W + "Old", W + "New"), (W + "Target", W + "Target")]

    assert db.execute(
        "SELECT outcome, detail FROM fetches WHERE url = ?", (W + "Alias",)
    ).fetchone() == ("skipped", f"duplicate of {W}Target")


def test_link_rules_decide_what_is_requested(run):
    site = Site({
        W + "A": generate_html(
            "<nav><a href='Main_Page'>main</a></nav>"
            "<div id='mw-content-text'>"
            "<a href='NoIndex'>1</a><a href='NoFollow'>2</a>"
            "<a rel='nofollow' href='Skip'>3</a>"
            "<a href='/wiki/Special:Random'>trap</a><a href='Go'>4</a>"
            "</div>"
        ),
        W + "NoIndex": generate_html(
            "<a href='FromNoIndex'>x</a>",
            head="<meta name='robots' content='noindex'>"
        ),
        W + "NoFollow": generate_html(
            "<a href='Never'>x</a>",
            head="<meta name='robots' content='nofollow'>"
        ),
        W + "Go": lambda r: httpx.Response(
            302, headers={"Location": "/wiki/Special:Random"}),
        W + "FromNoIndex": generate_html(""),
    })
    config = make_configuration([generate_allowlist_entry(
        "w", "w.example",
        links_within="mw-content-text",
        url_deny=("/wiki/Special:",),
    )])

    _, db = run(config, site, [W + "A"])

    # Never requested: nav link, rel=nofollow link, links of a nofollow
    # page, a denied link, and a redirect to a denied target.
    assert site.requests == [
        W + "A", W + "NoIndex", W + "NoFollow", W + "Go", W + "FromNoIndex"
    ]

    # noindex: not stored, but its links are followed
    assert get_stored_urls(db) == [W + "A", W + "NoFollow", W + "FromNoIndex"]
    assert "not on the allowlist" in db.execute(
        "SELECT detail FROM fetches WHERE url = ?", (W + "Go",)
    ).fetchone()[0]


def test_failures_and_budget_stop_a_domain_not_the_crawl(run):
    pages = "".join(f"<a href='P{i}'>p</a>" for i in range(6))

    site = Site({
        W + "A": generate_html(
            "<a href='Gone'>x</a><a href='Pdf'>y</a>" + pages
        ),
        W + "Pdf": lambda r: httpx.Response(
            200, content=b"%PDF", headers={"Content-Type": "application/pdf"}
        ),
        **{W + f"P{i}": generate_html("") for i in range(6)},
    })

    config = make_configuration(
        [generate_allowlist_entry("w", "w.example")],
        max_pages=3
    )

    stats, db = run(config, site, [W + "A"])

    # A, Pdf and P0 use the 3 pages; P1 hits the budget and retires the
    # domain, so P2..P5 are never requested.
    assert site.requests == [W + "A", W + "Gone", W + "Pdf", W + "P0"]
    assert get_stored_urls(db) == [W + "A", W + "P0"]
    assert (stats.stored, stats.failed, stats.skipped, stats.unvisited) == (
        2, 1, 2, 4)

    outcomes = dict(db.execute("SELECT url, outcome FROM fetches"))
    assert outcomes[W + "Gone"] == "failed"
    assert outcomes[W + "Pdf"] == "skipped"  # We only want HTML


def test_resume_skips_stored_pages_and_continues_from_their_links(run):
    site = Site({
        W + "A": generate_html(
            "<a href='Gone'>g</a><a href='B'>b</a>"
            "<a href='C'>c</a><a href='D'>d</a>"
        ),
        W + "B": generate_html(""),
        W + "C": generate_html(""),
        W + "D": generate_html(""),
        W + "E": generate_html("<a href='B'>b</a>"),
    })
    config = make_configuration(
        [generate_allowlist_entry("w", "w.example")], max_pages=3
    )

    run(config, site, [W + "A"])
    # Gone fails; D is past the budget and never requested
    assert site.requests == [W + "A", W + "Gone", W + "B", W + "C"]

    site.pages[W + "Gone"] = generate_html("")
    site.requests.clear()
    _, db = run(config, site, [W + "A", W + "E"], resume=True)

    # A and B are stored already; the new seed E comes before the pending
    # Gone (retried) and D
    assert site.requests == [W + "E", W + "Gone", W + "D"]
    assert get_stored_urls(db) == [
        W + "A", W + "B", W + "C", W + "E", W + "Gone", W + "D"
    ]

"""Store.add_page output, and Store.previous reading it back."""

import zlib
from dataclasses import replace

import pytest

from ascendingscraping.crawler.store import DatabaseInUse, Page, Store

PAGE = Page(
    url="https://w.example/wiki/A",
    final_url="https://w.example/wiki/A",
    canonical="https://w.example/wiki/A",
    domain="w",
    status=200,
    html="<p>hej</p>",
    content_type="text/html",
    language="da",
)


@pytest.fixture
def store(tmp_path):
    with Store(tmp_path / "out.db") as s:
        s.start_run()
        yield s


def test_add_page_stores_row_and_links(store):
    store.add_page(PAGE, [("https://x.example/", "x", False, True)])

    row = store.connection.execute(
        "SELECT run_id, url, domain, status, language, html FROM pages"
    ).fetchone()
    assert row[:5] == (store.run_id, PAGE.url, "w", 200, "da")
    assert zlib.decompress(row[5]).decode("utf-8") == PAGE.html
    assert store.connection.execute(
        "SELECT source, destination, on_allowlist, follow FROM links"
    ).fetchall() == [(PAGE.final_url, "https://x.example/", 0, 1)]


def test_optional_fields_may_be_none(store):
    store.add_page(replace(PAGE, content_type=None, language=None), [])

    row = store.connection.execute(
        "SELECT content_type, language FROM pages").fetchone()
    assert row == (None, None)


def test_add_page_before_start_run_fails(tmp_path):
    with Store(tmp_path / "out.db") as s:
        with pytest.raises(RuntimeError, match="start_run"):
            s.add_page(PAGE, [])


def test_lock_holds_through_a_symlink(tmp_path):
    link = tmp_path / "link.db"
    link.symlink_to(tmp_path / "out.db")
    with Store(tmp_path / "out.db"):
        with pytest.raises(DatabaseInUse):
            Store(link)


def test_previous_of_empty_db(store):
    assert store.previous().done == frozenset()
    assert store.previous().pending == ()


def test_previous_done_has_fetched_urls_of_a_page(store):
    store.add_page(replace(PAGE, url="https://w.example/wiki/a",
                           final_url="https://w.example/wiki/A_"), [])

    # The canonical is only the page's claim: not done, and not proven,
    # since the page's final URL isn't its canonical
    assert store.previous().done == {
        "https://w.example/wiki/a",
        "https://w.example/wiki/A_",
    }
    assert store.previous().canonicals == frozenset()


def test_previous_pending_is_unvisited_followable_links(store):
    w = "https://w.example/wiki/"
    store.add_page(PAGE, [
        (w + "B", "b", True, True),
        ("https://x.example/", "off allowlist then", False, True),
        (w + "C", "nofollow", True, False),
        (w + "A", "already stored", True, True),
        (w + "D", "d", True, True),
        (w + "B", "b again", True, True),
    ])

    assert store.previous().pending == (
        w + "B", "https://x.example/", w + "D"
    )

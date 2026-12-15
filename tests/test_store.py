"""Store.add_page output."""

import zlib
from dataclasses import replace

import pytest

from ascendingscraping.crawler.store import Page, Store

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
    store.add_page(PAGE, [("https://x.example/", "x", False)])

    row = store.connection.execute(
        "SELECT run_id, url, domain, status, language, html FROM pages"
    ).fetchone()
    assert row[:5] == (store.run_id, PAGE.url, "w", 200, "da")
    assert zlib.decompress(row[5]).decode("utf-8") == PAGE.html
    assert store.connection.execute(
        "SELECT source, destination, on_allowlist FROM links"
    ).fetchall() == [(PAGE.canonical, "https://x.example/", 0)]


def test_optional_fields_may_be_none(store):
    store.add_page(replace(PAGE, content_type=None, language=None), [])

    row = store.connection.execute(
        "SELECT content_type, language FROM pages").fetchone()
    assert row == (None, None)


def test_add_page_before_start_run_fails(tmp_path):
    with Store(tmp_path / "out.db") as s:
        with pytest.raises(RuntimeError, match="start_run"):
            s.add_page(PAGE, [])

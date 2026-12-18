"""Crawl database to CSV, through DefaultColumnConverter."""

import csv

import pytest

from ascendingscraping.crawler.store import Page, Store
from ascendingscraping.database_entry_converter.default_column_converter \
    import DefaultColumnConverter


def _page(url, html, language="en"):
    return Page(url=url, final_url=url, canonical=url, domain="w", status=200,
                html=html, content_type="text/html", language=language)


FULL_HTML = "<main><p>hello</p></main>"
EMPTY_HTML = "<main><script>x()</script></main>"


@pytest.mark.parametrize("html, language, missing", [
    (EMPTY_HTML, "en", "content"),
    (FULL_HTML, None, "language"),
    (EMPTY_HTML, None, "language or content"),
])
def test_page_missing_a_required_column_is_skipped_with_a_warning(
        tmp_path, caplog, html, language, missing):
    full, bad = "https://w.example/full", "https://w.example/bad"
    db, output = tmp_path / "crawl.db", tmp_path / "pages.csv"
    with Store(db) as store:
        store.start_run()
        store.add_page(_page(bad, html, language), [])
        store.add_page(_page(full, FULL_HTML), [])

    DefaultColumnConverter(db, output).convert()

    with open(output, newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    assert [(row["url"], row["content"]) for row in rows] == [(full, "hello")]
    assert [(r.levelname, r.getMessage()) for r in caplog.records] == [
        ("WARNING", f"skipped, no {missing}: {bad}")
    ]

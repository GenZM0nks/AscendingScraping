"""Store.add_page validation and output."""

import zlib

import pytest

from ascendingscraping.crawler.store import Store

PAGE = {
    "url": "https://w.example/wiki/A",
    "final_url": "https://w.example/wiki/A",
    "canonical": "https://w.example/wiki/A",
    "domain": "w",
    "status": 200,
    "content_type": "text/html",
    "language": "da",
    "html": "<p>hej</p>",
}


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
    assert row[:5] == (store.run_id, PAGE["url"], "w", 200, "da")
    assert zlib.decompress(row[5]).decode("utf-8") == PAGE["html"]
    assert store.connection.execute(
        "SELECT source, destination, on_allowlist FROM links"
    ).fetchall() == [(PAGE["canonical"], "https://x.example/", 0)]


def test_optional_keys_may_be_missing_or_none(store):
    page = {k: v for k, v in PAGE.items() if k != "language"}
    store.add_page(dict(page, content_type=None), [])

    row = store.connection.execute(
        "SELECT content_type, language FROM pages").fetchone()
    assert row == (None, None)


@pytest.mark.parametrize("change, message", [
    ({"url": None}, "non-empty strings"),
    ({"canonical": ""}, "non-empty strings"),
    ({"status": "200"}, "status"),
    ({"status": True}, "status"),
    ({"html": b"<p>"}, "html"),
    ({"language": 1}, "str or None"),
    ({"extra; DROP TABLE pages": 1}, "unknown"),
])
def test_add_page_rejects_bad_values(store, change, message):
    with pytest.raises(ValueError, match=message):
        store.add_page(dict(PAGE, **change), [])
    assert store.connection.execute(
        "SELECT count(*) FROM pages").fetchone() == (0,)


@pytest.mark.parametrize("key", ["url", "final_url", "canonical", "domain",
                                 "status", "html"])
def test_add_page_rejects_missing_required_key(store, key):
    page = {k: v for k, v in PAGE.items() if k != key}

    with pytest.raises(ValueError, match=f"missing keys \\['{key}'\\]"):
        store.add_page(page, [])


def test_add_page_before_start_run_fails(tmp_path):
    with Store(tmp_path / "out.db") as s:
        with pytest.raises(RuntimeError, match="start_run"):
            s.add_page(PAGE, [])

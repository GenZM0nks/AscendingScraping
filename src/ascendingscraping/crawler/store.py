"""
Store: the crawl's output, one SQLite file. Write-only for the crawler;
it never reads anything back, so every run starts fresh.

Each run gets a row in `runs`. A run that was canceled keeps
finished_at = NULL; its pages stay, marked by that run_id.

The tables are defined in schema.sql next to this module.

pages.html holds the page as UTF-8, zlib-compressed:
    zlib.decompress(html).decode("utf-8")
"""

from __future__ import annotations

import sqlite3
import zlib
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path

SCHEMA = (
    resources.files(__package__)
    .joinpath("schema.sql")
    .read_text(encoding="utf-8")
)

# pages columns the caller to add_page provides.
REQUIRED_PAGE_KEYS = (
    "url", "final_url", "canonical", "domain", "status", "html"
)

OPTIONAL_PAGE_KEYS = ("content_type", "language")
PAGE_KEYS = REQUIRED_PAGE_KEYS + OPTIONAL_PAGE_KEYS

_PAGE_COLUMNS = ("run_id", "fetched_at") + PAGE_KEYS
_INSERT_PAGE_SQL = (
    f"INSERT INTO pages ({', '.join(_PAGE_COLUMNS)}) "
    f"VALUES ({', '.join(':' + c for c in _PAGE_COLUMNS)})"
)


def _check_page(page: dict) -> None:
    """
    Raise ValueError unless `page` has every required key with a value
    of the right type, optional keys as str or None, and nothing else.
    """
    missing = [k for k in REQUIRED_PAGE_KEYS if k not in page]
    unknown = sorted(set(page) - set(PAGE_KEYS))
    if missing or unknown:
        raise ValueError(f"page: missing keys {missing}, unknown {unknown}")

    empty = [k for k in ("url", "final_url", "canonical", "domain")
             if not isinstance(page[k], str) or not page[k]]
    if empty:
        raise ValueError(f"page: {empty} must be non-empty strings")

    # bool is an int subclass.
    status = page["status"]
    if isinstance(status, bool) or not isinstance(status, int):
        raise ValueError(f"page: status must be an int, got {status!r}")

    if not isinstance(page["html"], str):
        raise ValueError("page: html must be a str")

    wrong = [k for k in OPTIONAL_PAGE_KEYS
             if page.get(k) is not None and not isinstance(page[k], str)]
    if wrong:
        raise ValueError(f"page: {wrong} must be str or None")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str | Path):
        self.connection = sqlite3.connect(str(path))
        self.connection.executescript(SCHEMA)
        self.run_id: int | None = None

    def start_run(self) -> int:
        with self.connection:
            cursor = self.connection.execute(
                "INSERT INTO runs (started_at) VALUES (?)", (_now(),)
            )

        self.run_id = cursor.lastrowid
        return self.run_id

    def finish_run(self) -> None:
        with self.connection:
            self.connection.execute(
                "UPDATE runs SET finished_at = ? WHERE id = ?",
                (_now(), self.run_id),
            )

    def add_page(self, page: dict, links: list[tuple[str, str, bool]]) -> None:
        """
        Store one page and its links in one transaction.

        `page` has exactly the keys in REQUIRED_PAGE_KEYS and
        OPTIONAL_PAGE_KEYS (html as text); see _check_page. `links` are
        (destination, anchor_text, on_allowlist).
        """
        if self.run_id is None:
            raise RuntimeError("add_page before start_run")
        _check_page(page)

        row = {key: page.get(key) for key in PAGE_KEYS}
        row.update(run_id=self.run_id, fetched_at=_now(),
                   html=zlib.compress(page["html"].encode("utf-8")))

        with self.connection:
            self.connection.execute(_INSERT_PAGE_SQL, row)

            self.connection.executemany(
                "INSERT INTO links VALUES (?, ?, ?, ?, ?)",
                [(self.run_id, page["canonical"], destination, text, int(on))
                 for destination, text, on in links],
            )

            self._log(page["url"], "stored", None)

    def log(self, url: str, outcome: str, detail: str | None = None) -> None:
        with self.connection:
            self._log(url, outcome, detail)

    def _log(self, url: str, outcome: str, detail: str | None) -> None:
        self.connection.execute(
            "INSERT INTO fetches VALUES (?, ?, ?, ?, ?)",
            (self.run_id, url, outcome, detail, _now()),
        )

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

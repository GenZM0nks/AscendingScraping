"""
Store: the crawl's output, one SQLite file. The crawler only reads it back
through previous(), for --resume; otherwise every run starts fresh.

Each run gets a row in `runs`. A run that was canceled keeps
finished_at = NULL; its pages stay, marked by that run_id.

The tables are defined in schema.sql next to this module.

pages.html holds the page as UTF-8, zlib-compressed:
    zlib.decompress(html).decode("utf-8")
"""

from __future__ import annotations

import sqlite3
import zlib
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path

SCHEMA = (
    resources.files(__package__)
    .joinpath("schema.sql")
    .read_text(encoding="utf-8")
)


@dataclass(frozen=True)
class Page:
    """One row of `pages`, as the crawler hands it over (html as text)."""
    url: str  # as requested
    final_url: str  # after redirects
    canonical: str  # canonical if usable, else final_url
    domain: str  # allowlist entry name
    status: int
    html: str
    content_type: str | None = None
    language: str | None = None


_PAGE_COLUMNS = ("run_id", "fetched_at") + tuple(f.name for f in fields(Page))
_INSERT_PAGE_SQL = (
    f"INSERT INTO pages ({', '.join(_PAGE_COLUMNS)}) "
    f"VALUES ({', '.join(':' + c for c in _PAGE_COLUMNS)})"
)


@dataclass(frozen=True)
class Previous:
    """What earlier runs left: URLs of stored pages, and unvisited links."""
    done: frozenset[str]
    pending: tuple[str, ...]  # in the order first found


# Every URL a stored page was known by.
_DONE_SQL = (
    "SELECT url FROM pages UNION SELECT final_url FROM pages "
    "UNION SELECT canonical FROM pages"
)

_PENDING_SQL = (
    "SELECT destination FROM links WHERE on_allowlist = 1 AND follow = 1 "
    f"AND destination NOT IN ({_DONE_SQL}) "
    "GROUP BY destination ORDER BY MIN(rowid)"
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str | Path):
        self.connection = sqlite3.connect(str(path))
        self.connection.executescript(SCHEMA)
        self.run_id: int | None = None

    def previous(self) -> Previous:
        done = frozenset(r[0] for r in self.connection.execute(_DONE_SQL))
        pending = tuple(r[0] for r in self.connection.execute(_PENDING_SQL))
        return Previous(done, pending)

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

    def add_page(
        self, page: Page, links: list[tuple[str, str, bool, bool]]
    ) -> None:
        """
        Store one page and its links in one transaction. `links` are
        (destination, anchor_text, on_allowlist, follow).
        """
        if self.run_id is None:
            raise RuntimeError("add_page before start_run")

        row = asdict(page)
        row.update(run_id=self.run_id, fetched_at=_now(),
                   html=zlib.compress(page.html.encode("utf-8")))

        with self.connection:
            self.connection.execute(_INSERT_PAGE_SQL, row)

            self.connection.executemany(
                "INSERT INTO links (run_id, source, destination, anchor_text,"
                " on_allowlist, follow) VALUES (?, ?, ?, ?, ?, ?)",
                [(self.run_id, page.canonical, destination, text, int(on),
                  int(follow))
                 for destination, text, on, follow in links],
            )

            self._log(page.url, "stored", None)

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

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
    """What earlier runs left: URLs they got a page from, proven canonicals
    of the pages they stored, and unvisited work."""
    done: frozenset[str]
    canonicals: frozenset[str]
    # Unproven canonicals, then unvisited links, each in the order found
    pending: tuple[str, ...]


# URLs we got a page from, as requested and after redirects.
_DONE_SQL = "SELECT url FROM visited UNION SELECT final_url FROM visited"

# Proven canonicals: a stored page's final URL is its canonical.
_CANONICALS_SQL = (
    "SELECT DISTINCT canonical FROM pages WHERE final_url = canonical"
)

# Canonicals fetched pages (stored or noindex) claimed, but we never
# fetched, so never proven
_UNPROVEN_SQL = (
    "SELECT canonical FROM visited WHERE canonical IS NOT NULL "
    f"AND canonical NOT IN ({_DONE_SQL}) "
    "GROUP BY canonical ORDER BY MIN(rowid)"
)

_PENDING_SQL = (
    "SELECT destination FROM links WHERE follow = 1 "
    f"AND destination NOT IN ({_DONE_SQL}) "
    "GROUP BY destination ORDER BY MIN(rowid)"
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DatabaseInUse(Exception):
    """Another process (a crawl or a convert) holds this database's lock."""


def lock_path(path: str | Path) -> Path:
    """The lock file of a database, beside the file it names: every path to
    one database (symlinks, relative paths) shares one lock."""
    resolved = Path(path).resolve()
    return resolved.with_name(f"{resolved.name}.lock")


def _lock(path: str | Path) -> sqlite3.Connection:
    """
    Hold an exclusive transaction lock until
    the returned connection is closed. Crashes / aborts unlock it.
    """
    lock = sqlite3.connect(lock_path(path), timeout=0, isolation_level=None)
    try:
        lock.execute("BEGIN EXCLUSIVE")
    except sqlite3.OperationalError as error:
        lock.close()
        if "locked" not in str(error):
            raise
        raise DatabaseInUse(f"another process is using {path}") from None
    return lock


class Store:
    def __init__(self, path: str | Path):
        self._lock = _lock(path)  # one Store per database: runs never overlap
        self.connection = sqlite3.connect(str(path))
        self.connection.executescript(SCHEMA)
        self.run_id: int | None = None

    def previous(self) -> Previous:
        def column(sql: str) -> list[str]:
            return [r[0] for r in self.connection.execute(sql)]

        return Previous(
            done=frozenset(column(_DONE_SQL)),
            canonicals=frozenset(column(_CANONICALS_SQL)),
            pending=tuple(dict.fromkeys(
                column(_UNPROVEN_SQL) + column(_PENDING_SQL)
            )),
        )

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
            self._insert_links(page.final_url, links)
            self._insert_visited(page.url, page.final_url, page.canonical)
            self._log(page.url, "stored", None)

    def add_visited(
        self,
        url: str,
        final_url: str,
        canonical: str | None = None,
        links: list[tuple[str, str, bool, bool]] = (),
    ) -> None:
        """
        Record a page we got but didn't store (noindex, duplicate, not
        HTML), its canonical, and the links found on it, in one transaction.
        """
        with self.connection:
            if links:
                self._insert_links(final_url, links)
            self._insert_visited(url, final_url, canonical)

    def _insert_links(
        self, source: str, links: list[tuple[str, str, bool, bool]]
    ) -> None:
        self.connection.executemany(
            "INSERT INTO links (run_id, source, destination, anchor_text,"
            " on_allowlist, follow) VALUES (?, ?, ?, ?, ?, ?)",
            [(self.run_id, source, destination, text, int(on), int(follow))
             for destination, text, on, follow in links],
        )

    def _insert_visited(
        self, url: str, final_url: str, canonical: str | None = None
    ) -> None:
        self.connection.execute(
            "INSERT INTO visited (run_id, url, final_url, canonical, at)"
            " VALUES (?, ?, ?, ?, ?)",
            (self.run_id, url, final_url, canonical, _now()),
        )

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
        self._lock.close()  # releases the lock

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

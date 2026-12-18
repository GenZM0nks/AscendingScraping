"""
DatabaseEntryConverter: Reads HTML from pages in crawler output DB
and extracts text content into database column values.
"""
import csv
import logging
import os
import sqlite3
import zlib
from contextlib import closing
from dataclasses import dataclass
from typing import Any, Callable, Dict
from pathlib import Path

from selectolax.lexbor import LexborHTMLParser

from ascendingscraping.crawler.store import _lock, lock_path

log = logging.getLogger(__name__)

# The import reads an empty field as NULL, which these NOT NULL columns
# reject, failing every other page with it
_REQUIRED_COLUMNS = ("language", "content")

# Only pages fetched at their own canonical: a claimed rel=canonical alone
# must not decide which production row a page overwrites.
# Oldest first: scripts/import_pages.sql keeps a URL's last row
_PAGES_SQL = (
    "SELECT canonical, domain, language, fetched_at, html"
    " FROM pages WHERE final_url = canonical ORDER BY id"
)


class OutputIsDatabase(ValueError):
    """The output path names the crawl database or its lock file."""


def _same_file(a: Path, b: Path) -> bool:
    """True if both paths reach one file (also via symlinks or hardlinks).
    A missing file still matches its own path: the lock file appears later."""
    try:
        return Path(a).samefile(b)
    except FileNotFoundError:
        return Path(a).resolve() == Path(b).resolve()


@dataclass(frozen=True)
class CrawledPage:
    """One stored page, as conversion functions get it."""
    url: str  # canonical
    domain: str  # allowlist entry name
    language: str | None
    fetched_at: str
    tree: LexborHTMLParser  # the whole document, parsed


@dataclass(frozen=True)
class ColumnConversionFunction:
    """
    A function to convert a crawled page into a column value for
    AscendingMonk's database
    """
    column_to_output: str
    conversion_function: Callable[[CrawledPage], Any]


@dataclass(frozen=True)
class ColumnConverterFunctions:
    """
    Maps column names to conversion functions for building them
    from HTML
    """
    converter_functions: Dict[str, ColumnConversionFunction]


class ColumnConverter():
    """Converts `Page`s into table columns"""
    def __init__(
            self,
            converter_functions: ColumnConverterFunctions,
            db_path: Path,
            output_file_path: Path
    ):
        self.converter_functions = converter_functions
        self.db_path = db_path
        self.output_path = output_file_path

    def convert(self) -> str:
        """Write one CSV row per stored page fetched at its canonical URL,
        except pages without language or content; return the output path."""
        self._check_output()
        functions = self.converter_functions.converter_functions

        with closing(_lock(self.db_path)):
            _write_atomically(Path(self.output_path), functions,
                              self._get_rows(functions))

        return str(self.output_path)

    def _check_output(self) -> None:
        # Replacing the output must never hit the database or its lock file
        # (a CSV in place of the lock file breaks every later run)
        for protected in (self.db_path, lock_path(self.db_path)):
            if _same_file(self.output_path, protected):
                raise OutputIsDatabase(
                    f"output {self.output_path} is {protected},"
                    " used by the crawl database"
                )

    def _get_rows(self, functions):
        # Read-only, so a wrong path fails instead of creating an empty DB
        uri = f"{Path(self.db_path).resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            for *row, compressed in connection.execute(_PAGES_SQL):
                html = zlib.decompress(compressed).decode("utf-8")
                page = CrawledPage(*row, LexborHTMLParser(html))
                values = {name: f.conversion_function(page)
                          for name, f in functions.items()}
                missing = [name for name in _REQUIRED_COLUMNS
                           if name in values and not values[name]]
                if missing:
                    log.warning("skipped, no %s: %s",
                                " or ".join(missing), page.url)
                    continue
                yield list(values.values())


def _write_atomically(path: Path, header, rows) -> None:
    # Write beside the output, then rename: a failed or interrupted run
    # leaves the previous CSV whole instead of a valid-looking broken one
    partial = path.with_name(f".{path.name}.{os.getpid()}.partial")
    try:
        with open(partial, "x", newline="", encoding="utf-8") as output:
            writer = csv.writer(output)
            writer.writerow(header)
            writer.writerows(rows)
            output.flush()
            os.fsync(output.fileno())
        os.replace(partial, path)
    except BaseException:  # also Ctrl-C
        partial.unlink(missing_ok=True)
        raise

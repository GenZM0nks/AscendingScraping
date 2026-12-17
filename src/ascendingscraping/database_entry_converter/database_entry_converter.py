"""
DatabaseEntryConverter: Reads HTML from pages in crawler output DB
and extracts text content into database column values.
"""
import csv
import os
import sqlite3
import zlib
from contextlib import closing
from dataclasses import dataclass
from typing import Any, Callable, Dict
from pathlib import Path

from selectolax.lexbor import LexborHTMLParser

from ascendingscraping.crawler.store import _lock, lock_path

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
        """Write one CSV row per stored page fetched at its canonical URL;
        return the output path."""
        functions = self.converter_functions.converter_functions

        # Replacing the output must never hit the database or its lock file
        # (a CSV in place of the lock file breaks every later run)
        for protected in (self.db_path, lock_path(self.db_path)):
            if _same_file(self.output_path, protected):
                raise OutputIsDatabase(
                    f"output {self.output_path} is {protected},"
                    " used by the crawl database"
                )

        # Write beside the output, then rename: a failed or interrupted run
        # leaves the previous CSV whole instead of a valid-looking prefix
        output_path = Path(self.output_path)
        partial = output_path.with_name(
            f".{output_path.name}.{os.getpid()}.partial"
        )
        try:
            with closing(_lock(self.db_path)), \
                    closing(self._connect()) as connection, \
                    open(partial, "x", newline="", encoding="utf-8") as output:

                writer = csv.writer(output)
                writer.writerow(functions)

                for *row, compressed in connection.execute(_PAGES_SQL):
                    html = zlib.decompress(compressed).decode("utf-8")
                    page = CrawledPage(*row, LexborHTMLParser(html))
                    writer.writerow([
                        function.conversion_function(page)
                        for function in functions.values()
                    ])

                output.flush()
                os.fsync(output.fileno())

            os.replace(partial, output_path)
        except BaseException:  # also Ctrl-C
            partial.unlink(missing_ok=True)
            raise

        return str(self.output_path)

    def _connect(self) -> sqlite3.Connection:
        # Read-only, so a wrong path fails instead of creating an empty DB
        return sqlite3.connect(
            f"{Path(self.db_path).resolve().as_uri()}?mode=ro", uri=True
        )

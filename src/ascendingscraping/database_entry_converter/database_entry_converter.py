"""
DatabaseEntryConverter: Reads HTML from pages in crawler output DB
and extracts text content into database column values.
"""
import csv
import sqlite3
import zlib
from contextlib import closing
from dataclasses import dataclass
from typing import Any, Callable, Dict
from pathlib import Path

from selectolax.lexbor import LexborHTMLParser

from ascendingscraping.crawler.store import _lock

# Columns every output row starts with, before the converted ones
_BASE_COLUMNS = ("url", "fetched_at")

_PAGES_SQL = "SELECT canonical, fetched_at, html FROM pages ORDER BY id"


@dataclass(frozen=True)
class ColumnConversionFunction:
    """
    A function to convert HTML into a column value for
    AscendingMonk's database
    """
    column_to_output: str
    conversion_function: Callable[[str], Any]


@dataclass(frozen=True)
class ColumnConverterFunctions:
    """
    Maps column names to conversion functions for building them
    from HTML
    """
    converter_functions: Dict[str, ColumnConversionFunction]


def _body(html: str) -> str:
    body = LexborHTMLParser(html).body
    return body.html if body is not None else html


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
        """Write one CSV row per stored page; return the output path."""
        functions = self.converter_functions.converter_functions
        clashes = set(functions) & set(_BASE_COLUMNS)
        if clashes:
            raise ValueError(
                f"attempt to modify reserved columns: {sorted(clashes)}"
            )

        with closing(_lock(self.db_path)), \
                closing(self._connect()) as connection, \
                open(self.output_path, "w", newline="",
                     encoding="utf-8") as output:

            writer = csv.writer(output)
            writer.writerow(_BASE_COLUMNS + tuple(functions))

            for url, fetched_at, compressed in connection.execute(_PAGES_SQL):
                body = _body(zlib.decompress(compressed).decode("utf-8"))
                writer.writerow([url, fetched_at] + [
                    function.conversion_function(body)
                    for function in functions.values()
                ])

        return str(self.output_path)

    def _connect(self) -> sqlite3.Connection:
        # Read-only, so a wrong path fails instead of creating an empty DB
        return sqlite3.connect(
            f"{Path(self.db_path).resolve().as_uri()}?mode=ro", uri=True
        )

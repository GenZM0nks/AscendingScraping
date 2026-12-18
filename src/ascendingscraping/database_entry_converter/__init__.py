"""
Command line: `ascendingscraping convert --db PATH OUT_SINK_PATH`.
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path


def add_parser(commands: argparse._SubParsersAction) -> None:
    convert = commands.add_parser(
        "convert",
        help="convert scraped HTML into database-values for batch insertion"
    )

    convert.add_argument(
        "--db",
        type=Path,
        required=True,
        # No default: crawl picks its database from config, so a default
        # here could quietly convert a different crawl
        help="Path to the crawled database"
    )

    convert.add_argument(
        "out_sink_path",
        metavar="OUT_SINK_PATH",
        type=Path,
        help="The path to a converted batch file. Will create "
        "if it does not exist."
    )


def run(args: argparse.Namespace) -> int:
    return _convert(args.db, args.out_sink_path)


def _convert(db_path: Path, out_sink_path: Path) -> int:
    from ascendingscraping.crawler.store import DatabaseInUse
    from ascendingscraping.database_entry_converter.database_entry_converter \
        import OutputIsDatabase
    from ascendingscraping.database_entry_converter.default_column_converter \
        import DefaultColumnConverter

    if not db_path.is_file():
        logging.error("no crawl database at %s", db_path)
        return 1

    try:
        output = DefaultColumnConverter(db_path, out_sink_path).convert()
    except (DatabaseInUse, OutputIsDatabase) as error:
        logging.error("%s", error)
        return 1

    logging.info("wrote %s", output)
    return 0

"""
Command line: `ascendingscraping crawl [--config PATH] [--db PATH] [--resume]`
and `ascendingscraping convert ...` (see database_entry_converter).
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from ascendingscraping import database_entry_converter


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ascendingscraping")
    commands = parser.add_subparsers(dest="command", required=True)

    crawl = commands.add_parser(
        "crawl", help="crawl from the configured seeds"
    )

    crawl.add_argument("--config", type=Path, default=None,
                       help="config file (default: config.yaml)")

    crawl.add_argument("--db", type=Path, default=None,
                       help="SQLite output (default: crawl.db_path)")

    crawl.add_argument("--resume", action="store_true",
                       help="skip pages earlier runs in the database stored, "
                            "and queue the links they found but never fetched")

    database_entry_converter.add_parser(commands)

    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")

    if args.command == "convert":
        return database_entry_converter.run(args)
    return _crawl(args.config, args.db, args.resume)


def _crawl(config_path: Path | None, db_path: Path | None,
           resume: bool) -> int:
    from ascendingscraping.config.config import load_config
    from ascendingscraping.crawler import Crawler, Store, seed_urls
    from ascendingscraping.crawler.store import DatabaseInUse
    from ascendingscraping.requests.session import Session

    config = load_config(config_path)
    try:
        store = Store(db_path or config.crawl.db_path)
    except DatabaseInUse as error:
        logging.error("%s", error)
        return 1

    with Session(config) as session, store:

        previous = None
        if resume:
            previous = store.previous()
            logging.info("resuming: %d URLs done, %d links pending",
                         len(previous.done), len(previous.pending))

        crawler = Crawler(session, store)
        try:
            stats = crawler.run(seed_urls(session, config), previous)
        except KeyboardInterrupt:
            logging.warning("canceled: run %s left unfinished", store.run_id)
            return 130

    logging.info("done: %s", stats)
    return 0

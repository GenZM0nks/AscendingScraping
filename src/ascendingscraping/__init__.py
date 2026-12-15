"""Command line: `ascendingscraping crawl [--config PATH] [--db PATH]`."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path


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

    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")

    return _crawl(args.config, args.db)


def _crawl(config_path: Path | None, db_path: Path | None) -> int:
    from ascendingscraping.config.config import load_config
    from ascendingscraping.crawler import Crawler, Store, seed_urls
    from ascendingscraping.requests.session import Session

    config = load_config(config_path)
    with Session(config) as session, \
            Store(db_path or config.crawl.db_path) as store:

        crawler = Crawler(session, store)
        try:
            stats = crawler.run(seed_urls(session, config))
        except KeyboardInterrupt:
            logging.warning("canceled: run %s left unfinished", store.run_id)
            return 130

    logging.info("done: %s", stats)
    return 0

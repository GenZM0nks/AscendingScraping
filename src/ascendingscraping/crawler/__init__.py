"""
Crawler: seeds -> fetch (one at a time, through Session) -> parse -> store,
following allowlisted links until every domain's budget is used up or no
URLs are left.
"""

from ascendingscraping.crawler.crawler import Crawler, CrawlStats
from ascendingscraping.crawler.seeds import seed_urls
from ascendingscraping.crawler.store import Store

__all__ = ["Crawler", "CrawlStats", "Store", "seed_urls"]

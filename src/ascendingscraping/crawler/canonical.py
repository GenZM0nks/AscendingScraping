"""Canonical crawl keys and the "should we crawl this?" filter."""

from __future__ import annotations

from urllib.parse import urljoin, urlsplit, urlunsplit

from ascendingscraping.domain.allowlist import Allowlist, AllowlistEntry
from ascendingscraping.domain.url import URL


def canonical(url: str | URL, base: str | URL | None = None) -> URL | None:
    """`url` (resolved against `base`) without its #fragment, or None if it
    isn't an absolute http(s) URL (mailto:, javascript:, garbage, ...)."""
    try:  # urljoin raises on some malformed hrefs too, e.g. "http://[::1"
        raw = urljoin(str(base), str(url)) if base is not None else str(url)
        parts = urlsplit(raw)
        return URL(urlunsplit(parts._replace(fragment="")))
    except ValueError:
        return None


def crawlable(url: URL, allowlist: Allowlist) -> AllowlistEntry | None:
    """
    The entry owning `url` if the crawler should queue it, else None.
    """
    entry = allowlist.entry_for(url)
    if entry is None or entry.is_api_endpoint(url):  # Crawl HTML only
        return None

    return entry

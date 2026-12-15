"""Allowlist: the only domains (and URLs on them) we may contact."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import unquote

from .url import URL


@dataclass(frozen=True)
class ApiConfiguration:
    """An entry's search API: the `api:` block in config.yaml."""
    type: str  # picks the ApiAgent, e.g. "mediawiki"
    url: URL
    check_robots: bool = True
    # language -> locale, e.g. {"da": "da-dk"}; the first is the default
    locales: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class AllowlistEntry:
    name: str
    base_url: URL
    api: ApiConfiguration | None = None
    url_allow: tuple[str, ...] = ()  # regexes from config; empty => nothing
    url_deny: tuple[str, ...] = ()  # regexes refused even if url_allow hits
    seeds: tuple[URL, ...] = ()  # where a crawl of this entry starts
    language: tuple[str, ...] = ()  # e.g. ("da",); empty => use api.locales
    # element id (no "#"): only links inside it are crawled; None => all
    links_within: str | None = None

    @property
    def languages(self) -> tuple[str, ...]:
        """Languages this entry serves: `language`, else api.locales' keys."""
        if self.language:
            return self.language
        return tuple(self.api.locales) if self.api else ()

    @property
    def host(self) -> str:
        return self.base_url.host

    def permits(self, url: URL) -> bool:
        """The entry's own API endpoint, or a URL that matches url_allow
        and no url_deny (traps like Special:Random, talk pages, ...)."""
        if url.host != self.host:
            return False
        if self.is_api_endpoint(url):
            return True  # the domain's own API endpoint
        decoded = unquote(url.raw)
        if any(re.search(p, decoded) for p in self.url_deny):
            return False
        return any(re.search(p, decoded) for p in self.url_allow)

    def is_api_endpoint(self, url: URL) -> bool:
        return (
            self.api is not None
            and url.origin == self.api.url.origin
            and url.path == self.api.url.path
        )


class Allowlist:
    def __init__(self, entries: list[AllowlistEntry]):
        names = [e.name for e in entries]
        if len(names) != len(set(names)):
            raise ValueError("allowlist names must be unique")
        self.entries = list(entries)

    def get(self, name: str) -> AllowlistEntry:
        for e in self.entries:
            if e.name == name:
                return e
        raise KeyError(f"{name!r} is not on the allowlist")

    def entry_for(self, url: URL) -> AllowlistEntry | None:
        return next((e for e in self.entries if e.permits(url)), None)

    def permits(self, url: URL) -> bool:
        return self.entry_for(url) is not None

    def __iter__(self):
        return iter(self.entries)

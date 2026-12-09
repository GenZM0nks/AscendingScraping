"""Allowlist: the only domains (and URLs on them) we may contact."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote

from .url import URL


@dataclass(frozen=True)
class AllowlistEntry:
    name: str
    base_url: str
    api: dict[str, Any] = field(default_factory=dict)  # api in config
    url_allow: tuple[str, ...] = ()  # regexes from config; empty => anything on the host

    @property
    def host(self) -> str:
        return URL(self.base_url).host

    def permits(self, url: URL) -> bool:
        if url.host != self.host:
            return False
        if self.api.get("url") and url.raw.split("?", 1)[0] == self.api["url"]:
            return True  # the domain's own API endpoint
        if not self.url_allow:
            return True
        
        decoded = unquote(url.raw)
        return any(re.search(p, decoded) for p in self.url_allow)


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
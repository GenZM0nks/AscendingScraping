"""URL: a validated absolute http(s) URL with all parts."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit, urlunsplit

from url_normalize import url_normalize


@dataclass(frozen=True)
class URL:
    raw: str

    def __post_init__(self) -> None:
        parts = urlsplit(self.raw)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError(f"not an absolute http(s) URL: {self.raw!r}")

        # Normalize once (RFC 3986), so allowlist, robots and transmission
        # all see the same URL: "%2e" -> ".", "." / ".." segments resolved,
        # host lowercased, default port dropped.
        object.__setattr__(self, "raw", url_normalize(self.raw))

    @property
    def scheme(self) -> str:
        return urlsplit(self.raw).scheme

    @property
    def host(self) -> str:  # hostname is the domain name
        return urlsplit(self.raw).hostname or ""

    @property
    def origin(self) -> str:
        """scheme://domain[:port]"""
        p = urlsplit(self.raw)
        return f"{p.scheme}://{p.netloc}"

    @property
    def path(self) -> str:
        return urlsplit(self.raw).path or "/"

    @property
    def path_and_query(self) -> str:
        """What robots.txt rules are matched against."""
        p = urlsplit(self.raw)
        return (p.path or "/") + (f"?{p.query}" if p.query else "")

    def with_params(self, params: dict | None) -> URL:
        """Append query parameters, so robots/allowlist checks the real URL."""
        if not params:
            return self

        p = urlsplit(self.raw)
        extra = urlencode({k: v for k, v in params.items() if v is not None})
        query = f"{p.query}&{extra}" if p.query else extra
        return URL(urlunsplit((p.scheme, p.netloc, p.path, query, p.fragment)))

    def __str__(self) -> str:
        return self.raw

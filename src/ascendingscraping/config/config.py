"""Object to hold the config at runtime."""

from __future__ import annotations

from dataclasses import dataclass, field, fields
import math
import re
from pathlib import Path
from typing import Any, Mapping

import yaml

from ascendingscraping.domain.allowlist import (
    Allowlist,
    AllowlistEntry,
    ApiConfiguration,
)
from ascendingscraping.domain.url import URL

DEFAULT_CONFIG = Path(__file__).resolve().parents[3] / "config.yaml"


@dataclass(frozen=True)
class PolitenessConfiguration:
    delay_seconds: float = 1.0
    max_crawl_delay_seconds: float = 30.0
    timeout_seconds: float = 20.0
    max_retries: int = 3
    max_redirects: int = 3
    max_retry_delay_seconds: float = 120.0
    max_response_bytes: int = 10_000_000  # decoded body size
    max_response_seconds: float = 60.0  # to receive a whole body


@dataclass(frozen=True)
class CrawlConfiguration:
    db_path: Path = Path("crawl.sqlite3")
    # language -> queries; each query goes to every entry serving that language
    seed_queries: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    seed_query_limit: int = 10  # search results used per query and entry


@dataclass(frozen=True)
class Configuration:
    user_agent: str
    max_pages: int
    max_failed_pages: int
    politeness: PolitenessConfiguration
    allowlist: Allowlist
    crawl: CrawlConfiguration = field(default_factory=CrawlConfiguration)


# _ for "private" functions
def _positive_number(
    raw: Mapping[str, Any],
    key: str,
    default: float,
) -> float:
    value = raw.get(key, default)  # Set default value if key was missing
    if value is None:
        print(f"{key} was None, using default")
        return default

    # bool is a subclass of int in case you're wondering about the first check
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        print(f"{key} was not a number, using default")
        return default

    value = float(value)
    if not math.isfinite(value):
        print(f"{key} was not finite, using default")
        return default

    return max(1.0, value)


def _enforce_minimum_politeness_config(
    raw: Mapping[str, Any],
) -> PolitenessConfiguration:
    defaults = PolitenessConfiguration()
    values = {}
    for f in fields(PolitenessConfiguration):
        default = getattr(defaults, f.name)
        value = _positive_number(raw, f.name, default)
        is_count = isinstance(default, int)
        values[f.name] = math.ceil(value) if is_count else value

    return PolitenessConfiguration(**values)


def _config_url(value: Any, where: str) -> URL:
    """Normalize a URL from the config, naming where it came from on error."""
    if not isinstance(value, str):
        raise ValueError(f"{where} must be a URL string, got {value!r}")
    try:
        return URL(value)
    except ValueError as e:
        raise ValueError(f"{where}: {e}") from None


def _config_url_allow_deny(
    value: Any, where: str, allow_empty: bool = False
) -> tuple[str, ...]:
    """Validate url_allow as a list of regex strings, naming where on error."""
    if allow_empty and value is None:
        return ()
    if not isinstance(value, list) or not (value or allow_empty):
        raise ValueError(
            f"{where} must be a non-empty list of regex strings, got {value!r}"
        )
    for i, pattern in enumerate(value):
        if not isinstance(pattern, str):
            raise ValueError(
                f"{where}[{i}] must be a regex string, got {pattern!r}"
            )
        try:
            re.compile(pattern)
        except re.error as e:
            raise ValueError(
                f"{where}[{i}] is not a valid regex {pattern!r}: {e}"
            ) from None
    return tuple(value)


def _allowlist_entry(raw: Mapping[str, Any]) -> AllowlistEntry:
    name = raw["name"]
    at = f"allowlist[{name}]."  # error-message prefix for this entry's keys

    return AllowlistEntry(
        name=name,
        base_url=_config_url(raw.get("base_url"), at + "base_url"),
        api=_api_config(raw.get("api"), at + "api"),
        url_allow=_config_url_allow_deny(
            raw.get("url_allow"), at + "url_allow"
        ),
        url_deny=_config_url_allow_deny(
            raw.get("url_deny"), at + "url_deny", allow_empty=True
        ),
        seeds=tuple(
            _config_url(u, f"{at}seeds[{i}]")
            for i, u in enumerate(_list(raw.get("seeds"), at + "seeds"))
        ),
        language=tuple(
            _list(raw.get("language"), at + "language", scalar_ok=True)
        ),
        links_within=_links_within(
            raw.get("links_within"), at + "links_within"
        ),
    )


def _api_config(value: Any, where: str) -> ApiConfiguration | None:
    """None, or an ApiConfiguration with a type and url; else a config error.
    """
    if value is None:
        return None

    if not isinstance(value, dict):
        raise ValueError(f"{where} must be a mapping, got {value!r}")

    kind = value.get("type")
    if not isinstance(kind, str) or not kind:
        raise ValueError(
            f"{where}.type must be an API type like 'mediawiki', got {kind!r}"
        )

    check_robots = value.get("check_robots", True)
    if not isinstance(check_robots, bool):
        raise ValueError(
            f"{where}.check_robots must be true or false, "
            f"got {check_robots!r}"
        )

    locales = value.get("locales") or {}
    if not isinstance(locales, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in locales.items()
    ):
        raise ValueError(f"{where}.locales must map a language to a locale")

    return ApiConfiguration(
        type=kind,
        url=_config_url(value.get("url"), where + ".url"),
        check_robots=check_robots,
        locales=dict(locales),
    )


# A letter, then letters, digits, "_" or "-": always safe to use as "#id".
ELEMENT_ID = re.compile(r"^[A-Za-z][\w-]*$")


def _links_within(value: Any, where: str) -> str | None:
    """None, or an element id (without "#"); else a config error."""
    if value is None:
        return None

    if isinstance(value, str) and value.startswith("#"):
        raise ValueError(f"{where}: write the id without '#', got {value!r}")

    if not isinstance(value, str) or not ELEMENT_ID.match(value):
        raise ValueError(
            f"{where} must be an element id like 'mw-content-text', "
            f"got {value!r}"
        )

    return value


def _list(value: Any, name: str, scalar_ok: bool = False) -> list:
    if value is None:
        return []

    if scalar_ok and not isinstance(value, list):
        value = [value]

    if not isinstance(value, list):
        raise ValueError(f"{name} must be a list")

    for i, item in enumerate(value):
        if not isinstance(item, str) or not item:
            raise ValueError(
                f"{name}[{i}] must be a non-empty string, got {item!r}; "
            )

    return value


def _crawl_configuration(raw: Mapping[str, Any]) -> CrawlConfiguration:
    defaults = CrawlConfiguration()
    queries = raw.get("seed_queries") or {}

    if not isinstance(queries, dict) or not all(
        isinstance(q, list) and all(isinstance(x, str) for x in q)
        for q in queries.values()
    ):
        raise ValueError(
            "crawl.seed_queries must map a language to a list of queries"
        )

    return CrawlConfiguration(
        db_path=Path(raw.get("db_path") or defaults.db_path),
        seed_queries={str(k): tuple(v) for k, v in queries.items()},
        seed_query_limit=_int_at_least_one(
            raw, "seed_query_limit", defaults.seed_query_limit, "crawl."
        ),
    )


def _int_at_least_one(
    raw: Mapping[str, Any], key: str, default: int, where: str = ""
) -> int:
    value = raw.get(key, default)
    # bool is an int subclass; "5" and 2.7 are refused.
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{where}{key} must be an int, got {value!r}")
    if value < 1:
        raise ValueError(f"{where}{key} must be >= 1")
    return value


def load_config(path: str | Path | None = None) -> Configuration:
    with open(path or DEFAULT_CONFIG, encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}

    user_agent = (raw.get("user_agent") or "").strip()
    if not user_agent:
        raise ValueError("user_agent is required")

    entries = [_allowlist_entry(e) for e in raw.get("allowlist") or []]

    return Configuration(
        user_agent=user_agent,
        max_pages=_int_at_least_one(raw, "max_pages", 50),
        max_failed_pages=_int_at_least_one(raw, "max_failed_pages", 10),
        politeness=_enforce_minimum_politeness_config(
            raw.get("politeness") or {}),
        allowlist=Allowlist(entries),
        crawl=_crawl_configuration(raw.get("crawl") or {}),
    )

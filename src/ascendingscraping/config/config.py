"""Object to hold the config at runtime."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import re
from pathlib import Path
from typing import Any, Mapping

import yaml

from ascendingscraping.domain.allowlist import Allowlist, AllowlistEntry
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
) -> float | None:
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
    configuration_yaml_raw: dict[str, Any],
) -> PolitenessConfiguration:
    defaults = PolitenessConfiguration()

    delay_seconds = _positive_number(
        configuration_yaml_raw, "delay_seconds", defaults.delay_seconds)
    crawl_delay = _positive_number(
        configuration_yaml_raw,
        "max_crawl_delay_seconds",
        defaults.max_crawl_delay_seconds
    )
    timeout = _positive_number(
        configuration_yaml_raw, "timeout_seconds", defaults.timeout_seconds)
    retries = _positive_number(
        configuration_yaml_raw, "max_retries", defaults.max_retries)
    redirects = _positive_number(
        configuration_yaml_raw, "max_redirects", defaults.max_redirects)
    retry_delay = _positive_number(
        configuration_yaml_raw,
        "max_retry_delay_seconds",
        defaults.max_retry_delay_seconds
    )

    # I know the max_retries line is borderline criminal, but saves duplication
    return PolitenessConfiguration(
        delay_seconds,
        crawl_delay,
        timeout,
        math.ceil(retries),
        math.ceil(redirects),
        retry_delay,
    )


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

    api = dict(raw.get("api") or {})
    if "url" in api:
        api["url"] = _config_url(api["url"], f"allowlist[{name}].api.url")

    return AllowlistEntry(
        name=name,
        base_url=_config_url(
            raw.get("base_url"), f"allowlist[{name}].base_url"
        ),
        api=api,
        url_allow=_config_url_allow_deny(
            raw.get("url_allow"), f"allowlist[{name}].url_allow"
        ),
        url_deny=_config_url_allow_deny(
            raw.get("url_deny"),
            f"allowlist[{name}].url_deny",
            allow_empty=True
        ),
        seeds=tuple(
            _config_url(u, f"allowlist[{name}].seeds[{i}]")
            for i, u in enumerate(_list(raw.get("seeds"), name, "seeds"))
        ),
        language=tuple(
            _list(raw.get("language"), name, "language", scalar_ok=True)
        ),
        links_within=_links_within(raw.get("links_within"), name),
    )


# A letter, then letters, digits, "_" or "-": always safe to use as "#id".
ELEMENT_ID = re.compile(r"^[A-Za-z][\w-]*$")


def _links_within(value: Any, name: str) -> str | None:
    """None, or an element id (without "#"); else a config error."""
    if value is None:
        return None

    where = f"allowlist[{name}].links_within"
    if isinstance(value, str) and value.startswith("#"):
        raise ValueError(f"{where}: write the id without '#', got {value!r}")

    if not isinstance(value, str) or not ELEMENT_ID.match(value):
        raise ValueError(
            f"{where} must be an element id like 'mw-content-text', "
            f"got {value!r}"
        )

    return value


def _list(value: Any, name: str, key: str, scalar_ok: bool = False) -> list:
    if value is None:
        return []

    if scalar_ok and isinstance(value, str):
        return [value]

    if not isinstance(value, list):
        raise ValueError(f"allowlist[{name}].{key} must be a list")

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

    limit = int(raw.get("seed_query_limit", defaults.seed_query_limit))
    if limit < 1:
        raise ValueError("crawl.seed_query_limit must be >= 1")

    return CrawlConfiguration(
        db_path=Path(raw.get("db_path") or defaults.db_path),
        seed_queries={str(k): tuple(v) for k, v in queries.items()},
        seed_query_limit=limit,
    )


def load_config(path: str | Path | None = None) -> Configuration:
    with open(path or DEFAULT_CONFIG, encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}

    user_agent = (raw.get("user_agent") or "").strip()
    if not user_agent:
        raise ValueError("user_agent is required")

    max_pages = int(raw.get("max_pages", 50))
    if max_pages < 1:
        raise ValueError("max_pages must be >= 1")

    max_failed_pages = int(raw.get("max_failed_pages", 10))
    if max_failed_pages < 1:
        raise ValueError("max_failed_pages must be >= 1")

    entries = [_allowlist_entry(e) for e in raw.get("allowlist") or []]

    return Configuration(
        user_agent=user_agent,
        max_pages=max_pages,
        max_failed_pages=max_failed_pages,
        politeness=_enforce_minimum_politeness_config(
            raw.get("politeness") or {}),
        allowlist=Allowlist(entries),
        crawl=_crawl_configuration(raw.get("crawl") or {}),
    )

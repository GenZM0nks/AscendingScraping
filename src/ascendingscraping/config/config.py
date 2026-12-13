"""Object to hold the config at runtime."""

from __future__ import annotations

from dataclasses import dataclass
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
class Configuration:
    user_agent: str
    max_pages: int
    max_failed_pages: int
    politeness: PolitenessConfiguration
    allowlist: Allowlist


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


def _config_url_allow(value: Any, where: str) -> tuple[str, ...]:
    """Validate url_allow as a list of regex strings, naming where on error."""
    if not isinstance(value, list) or not value:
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
        url_allow=_config_url_allow(
            raw.get("url_allow"), f"allowlist[{name}].url_allow"
        ),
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
    )

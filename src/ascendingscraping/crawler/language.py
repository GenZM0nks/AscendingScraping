"""
A page's language, from the first source that answers:
<html lang>, a known locale starting the URL path (/da-dk/) that is one of
the entry's languages if it declares any, then the allowlist
entry's language if it serves exactly one. Otherwise None.
"""

from __future__ import annotations

import locale
import re

from ascendingscraping.domain.url import URL

# Only the first path segment: deeper ones are titles like /wiki/Hi-Fi.
_URL_LOCALE = re.compile(
    r"^/([a-z]{2,3})-([a-z]{2,4})(?:/|$)", re.IGNORECASE
)
_LANG_TAG = re.compile(r"^([a-z]{2,3})(?:[-_]|$)", re.IGNORECASE)


def _primary(tag: str | None) -> str | None:
    """"da-DK" -> "da"; None for empty or malformed tags."""
    match = _LANG_TAG.match((tag or "").strip())
    return match.group(1).lower() if match else None


def detect_language(
    html_lang: str | None,
    url: URL,
    entry_languages: tuple[str, ...],
) -> str | None:
    from_html = _primary(html_lang)
    if from_html:
        return from_html

    match = _URL_LOCALE.match(url.path)
    if match:
        from_url, region = match.group(1).lower(), match.group(2).lower()
        # Python's locale table (meant for setlocale) knows da_dk and en_us,
        # but not slugs like op_ed or hi_fi. It misses zh_hans and es_419.
        known = f"{from_url}_{region}" in locale.locale_alias
        if known and (not entry_languages or from_url in entry_languages):
            return from_url

    if len(entry_languages) == 1:
        return entry_languages[0]

    return None

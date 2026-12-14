"""
A page's language, from the first source that answers:
<html lang>, a locale in the URL path (/da-dk/), then the allowlist
entry's language if it serves exactly one. Otherwise None.
"""

from __future__ import annotations

import re

from ascendingscraping.domain.url import URL

_URL_LOCALE = re.compile(r"/([a-z]{2})-[a-z]{2,4}(?:/|$)", re.IGNORECASE)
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

    locale = _URL_LOCALE.search(url.path)
    if locale:
        return locale.group(1).lower()

    if len(entry_languages) == 1:
        return entry_languages[0]

    return None

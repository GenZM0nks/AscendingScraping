"""
DefaultColumnConverter: rows for AscendingMonk's V1 pages table
(title, url, language, last_updated, content).

Also a best-effort attempt to remove noise.
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from selectolax.lexbor import LexborHTMLParser

from ascendingscraping.database_entry_converter.database_entry_converter \
    import (ColumnConversionFunction, ColumnConverter,
            ColumnConverterFunctions, CrawledPage)

_CONTENT_SELECTORS = ("#mw-content-text", "main")

_NOISE_SELECTOR = ", ".join((
    "script", "style", "noscript", "button", "figure",
    # MediaWiki: reference markers and lists, boxes, navigation
    ".mw-editsection", ".noprint", ".printfooter", ".mw-empty-elt",
    "sup.reference", ".references", ".reflist", ".refbegin",
    ".metadata", ".ambox", ".hatnote", ".side-box", ".sistersitebox",
    ".navbox", ".navbox-styles", ".sidebar", ".navbar",
    ".infobox", ".vcard", ".thumb", ".gallery", ".toc",
    ".NavFrame:has(.translations)", ".audiotable",
    # MS Learn: hidden text, page header, outline, feedback, overview
    ".visually-hidden", ".display-none-print", "#article-header",
    "#at-a-glance", ".is-hidden-tablet",
))

# Elements whose text starts and ends a line
_BLOCK_SELECTOR = ", ".join((
    "address", "article", "aside", "blockquote", "caption", "dd", "details",
    "div", "dl", "dt", "fieldset", "figcaption", "footer", "form",
    "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li", "main", "nav",
    "ol", "p", "pre", "section", "summary", "table", "tr", "ul",
))

# Wikipedia sections (by heading id) holding no article text
_NOISE_SECTIONS = (
    "References", "Notes", "Citations", "See_also", "External_links",
    "Further_reading", "Referencer", "Noter", "Kilder", "Kilder/referencer",
    "Se_også", "Eksterne_henvisninger", "Ekstern_henvisning",
    "Eksterne_links", "Litteratur",
)

_NOISE_SECTION_SELECTOR = ", ".join(
    f'section > .mw-heading > [id="{id_}"]' for id_ in _NOISE_SECTIONS
)

_MONTHS = {
    name: number
    for names in (
        ("january", "february", "march", "april", "may", "june", "july",
         "august", "september", "october", "november", "december"),
        ("januar", "februar", "marts", "april", "maj", "juni", "juli",
         "august", "september", "oktober", "november", "december"),
    )
    for number, name in enumerate(names, 1)
}

# MediaWiki's footer, e.g. "... last edited on 15 December 2026, at 16:39"
# or "... senest ændret den 1. november 2026 kl. 16:38"
_FOOTER_DATE = re.compile(
    r"(\d{1,2})\.? (\w+) (\d{4}),? (?:at|kl\.) (\d{1,2}):(\d{2})"
)
# The footer is in the wiki's own time zone
_FOOTER_ZONES = {"en": timezone.utc, "da": ZoneInfo("Europe/Copenhagen")}


def _title(page: CrawledPage) -> str:
    h1 = page.tree.css_first("h1")
    heading = " ".join(h1.text().split()) if h1 else page.url
    # Headings repeat across sites and languages, so we use "DevOps
    # (en.wikipedia)" as it is more likely to be unique (title is PK)
    site = page.domain
    if page.language and not site.startswith(f"{page.language}."):
        site = f"{site}, {page.language}"

    return f"{heading} ({site})"


def _url(page: CrawledPage) -> str:
    return page.url


def _language(page: CrawledPage) -> str | None:
    return page.language


def _iso_date(text: str) -> datetime | None:
    try:
        when = datetime.fromisoformat(text.strip())
    except ValueError:
        return None

    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _meta_date(page: CrawledPage) -> datetime | None:
    meta = page.tree.css_first("meta[name=updated_at]")  # MS Learn
    content = meta.attributes.get("content") if meta else None
    return _iso_date(content) if content else None


def _json_ld_date(page: CrawledPage) -> datetime | None:  # Wikipedia
    for script in page.tree.css('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.text())
        except ValueError:
            continue
        if isinstance(data, dict) and "dateModified" in data:
            return _iso_date(str(data["dateModified"]))
    return None


def _footer_date(page: CrawledPage) -> datetime | None:
    footer = page.tree.css_first("#footer-info-lastmod")
    zone = _FOOTER_ZONES.get(page.language)
    match = _FOOTER_DATE.search(footer.text()) if footer and zone else None
    if not match or match.group(2).lower() not in _MONTHS:
        return None

    day, month, year, hour, minute = match.groups()
    return datetime(int(year), _MONTHS[month.lower()], int(day),
                    int(hour), int(minute), tzinfo=zone)


def _last_updated(page: CrawledPage) -> str | None:
    when = _meta_date(page) or _json_ld_date(page) or _footer_date(page)
    return when.astimezone(timezone.utc).isoformat() if when else None


def _content(page: CrawledPage) -> str:
    root = next(filter(None, (
        page.tree.css_first(selector) for selector in _CONTENT_SELECTORS
    )), None) or page.tree.body
    if root is None:
        return ""

    # A copy, so other columns still see the whole page
    copy = LexborHTMLParser(root.html)

    while heading := copy.css_first(_NOISE_SECTION_SELECTOR):
        heading.parent.parent.decompose()

    # A space, so "end.<sup>[1]</sup>Next" doesn't become "end.Next"
    while node := copy.css_first(_NOISE_SELECTOR):
        node.replace_with(" ")

    # text() joins text nodes as they are, so <p>a</p><p>b</p> gives "ab".
    # Mark block boundaries ourselves; inline tags (Hel<em>lo</em>) still join
    for node in copy.css(_BLOCK_SELECTOR):
        node.insert_before("\n")
        node.insert_after("\n")
    for node in copy.css("td, th"):
        node.insert_after(" ")
    for node in copy.css("br"):
        node.replace_with("\n")

    # One line per block, single spaces inside, no blank lines
    lines = (" ".join(line.split()) for line in copy.body.text().splitlines())
    return "\n".join(line for line in lines if line)


DEFAULT_COLUMNS = ColumnConverterFunctions({
    name: ColumnConversionFunction(name, function)
    for name, function in (
        ("title", _title),
        ("url", _url),
        ("language", _language),
        ("last_updated", _last_updated),
        ("content", _content),
    )
})


class DefaultColumnConverter(ColumnConverter):
    """A ColumnConverter with the columns of AscendingMonk's pages table."""
    def __init__(self, db_path: Path, output_file_path: Path):
        super().__init__(DEFAULT_COLUMNS, db_path, output_file_path)

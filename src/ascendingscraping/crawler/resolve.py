"""
Resolve a fetched HTML page: turn what PageInfo found (relative hrefs,
<base>, rel=canonical, <html lang>, robots directives) into absolute URLs
and the row to store. Pure: no frontier, store or stats.
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from ascendingscraping.crawler.canonical import canonical, crawlable
from ascendingscraping.crawler.language import detect_language
from ascendingscraping.crawler.page_info import PageInfo, extract_page_info
from ascendingscraping.crawler.store import Page
from ascendingscraping.domain.allowlist import Allowlist, AllowlistEntry
from ascendingscraping.domain.url import URL


@dataclass(frozen=True)
class ResolvedLink:
    url: URL
    anchor_text: str
    follow: bool  # neither the link nor the page says nofollow
    on_allowlist: bool  # the crawler may queue it


@dataclass(frozen=True)
class ResolvedPage:
    page: Page  # the row to store
    canonical: URL
    noindex: bool
    links: list[ResolvedLink]  # every usable content link


def resolve_page(
    url: URL,
    final: URL,
    response: httpx.Response,
    entry: AllowlistEntry,
    allowlist: Allowlist,
) -> ResolvedPage:
    """`url` as requested, `final` after redirects; both belong to `entry`."""
    info = extract_page_info(response.text, content_id=entry.links_within)
    base = _base_of(info, final)
    canon = _canonical_of(info, base, final, entry, allowlist)

    return ResolvedPage(
        page=Page(
            url=url.raw,
            final_url=final.raw,
            canonical=canon.raw,
            domain=entry.name,
            status=response.status_code,
            html=response.text,
            content_type=response.headers.get("Content-Type"),
            language=detect_language(info.lang, final, entry.languages),
        ),
        canonical=canon,
        noindex=info.noindex,
        links=_links(info, base, allowlist),
    )


def _base_of(info: PageInfo, final: URL) -> URL:
    if info.base_href:
        return canonical(info.base_href, base=final) or final
    return final


def _canonical_of(
    info: PageInfo,
    base: URL,
    final: URL,
    entry: AllowlistEntry,
    allowlist: Allowlist,
) -> URL:
    """rel=canonical if it points within the same allowlist entry, else the
    final URL.

    See https://en.wikipedia.org/wiki/Canonical_link_element
    """
    if info.canonical_href:
        target = canonical(info.canonical_href, base=base)
        if target and allowlist.entry_for(target) is entry:
            return target

    return final


def _links(
    info: PageInfo, base: URL, allowlist: Allowlist
) -> list[ResolvedLink]:
    links = []
    for link in info.links:
        target = canonical(link.href, base=base)
        if target is not None:
            links.append(ResolvedLink(
                url=target,
                anchor_text=link.anchor_text,
                follow=not (info.nofollow or link.nofollow),
                on_allowlist=crawlable(target, allowlist) is not None,
            ))

    return links

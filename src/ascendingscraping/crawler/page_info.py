"""
PageInfo: what the crawler needs from a page to decide what to store and
where to go next: links, <base>, rel=canonical, <meta name=robots>
directives and the document language.

HTML is read with selectolax (Lexbor, an HTML5 parser), so broken markup
is read the way browsers read it.

`content_id` (the entry's links_within) limits links to the element with
that id, the page's content, so navigation, sidebars and footers (Main
page, Help, ...) don't eat the crawl budget. If the page has no such
element, all links are used, so a page never dead-ends the crawl.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from selectolax.lexbor import LexborHTMLParser, LexborNode


@dataclass(frozen=True)
class Link:
    href: str
    anchor_text: str = ""
    nofollow: bool = False


@dataclass
class PageInfo:
    links: list[Link] = field(default_factory=list)  # content links only
    base_href: str | None = None
    canonical_href: str | None = None
    robots: set[str] = field(default_factory=set)  # e.g. {"noindex"}
    lang: str | None = None  # <html lang>

    @property
    def noindex(self) -> bool:
        return bool(self.robots & {"noindex", "none"})

    @property
    def nofollow(self) -> bool:
        return bool(self.robots & {"nofollow", "none"})


def _tokens(value: str | None) -> set[str]:
    return {t.strip().lower() for t in (value or "").split(",") if t.strip()}


def _attr(node: LexborNode | None, name: str) -> str | None:
    """The attribute's value, or None if the node or a value is missing."""
    return (node.attributes.get(name) or None) if node else None


def _link(a: LexborNode) -> Link:
    rel = (a.attributes.get("rel") or "").lower().split()
    return Link(
        href=a.attributes["href"],
        anchor_text=" ".join(a.text().split()),
        nofollow="nofollow" in rel,
    )


def extract_page_info(
    html: str, content_id: str | None = None
) -> PageInfo:
    tree = LexborHTMLParser(html)
    content = tree.css_first(f"#{content_id}") if content_id else None
    root = content or tree.root
    return PageInfo(
        links=[_link(a) for a in root.css("a[href]") if a.attributes["href"]],
        base_href=_attr(tree.css_first("base[href]"), "href"),
        canonical_href=_attr(
            tree.css_first("link[rel~=canonical i][href]"), "href"
        ),
        robots={
            token for meta in tree.css("meta[name=robots i]")
            for token in _tokens(meta.attributes.get("content"))
        },
        lang=_attr(tree.css_first("html"), "lang"),
    )

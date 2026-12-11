"""
Wikipedia / Wiktionary: MediaWiki Action API, `list=search`.

Follows API etiquette (mediawiki.org/wiki/API:Etiquette):
    descriptive UA, serial requests, `maxlag`.
"""

from __future__ import annotations

from urllib.parse import quote

from ascendingscraping.scraping_agents.base_agent import ApiAgent, SearchResult


class MediaWikiAgent(ApiAgent):
    kind = "mediawiki"

    def search(self,
               query: str, *,
               limit: int = 10,
               ) -> list[SearchResult]:
        data = self.call({
            "action": "query",
            "list": "search",
            "srsearch": query,
            "srlimit": limit,
            "srnamespace": 0,
            "srprop": "timestamp",
            "format": "json",
            "formatversion": 2,
            "maxlag": 5,
        })

        article_path = self.domain.entry.base_url.rstrip("/") + "/wiki/"

        return [
            SearchResult(
                title=h["title"],
                url=article_path + quote(
                    h["title"].replace(" ", "_"),
                    safe="/:()_,'"
                ),
                updated_datetime=h.get("timestamp"),
            )
            for h in data.get("query", {}).get("search", [])
        ]

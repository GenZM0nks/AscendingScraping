"""
Wikipedia / Wiktionary: MediaWiki Action API, `list=search`.

Follows API etiquette (mediawiki.org/wiki/API:Etiquette):
    descriptive UA, serial requests, `maxlag`.
"""

from __future__ import annotations

from urllib.parse import quote

from ascendingscraping.scraping_agents.base_agent import (
    ApiAgent,
    ApiError,
    SearchResult,
)


class MediaWikiApiError(ApiError):
    """The API still answered with a maxlag error after all retries."""


class MediaWikiAgent(ApiAgent):
    kind = "mediawiki"

    def call(self, parameters: dict):
        # Errors come back as HTTP 200, so raise_for_status() won't catch them.
        # PoliteRequester has already retried maxlag errors at this point.
        data = super().call(parameters)
        error = data.get("error")
        if isinstance(error, dict) and error.get("code") == "maxlag":
            raise MediaWikiApiError(
                f"{self.domain.name}: {error.get('code')}: {error.get('info')}"
            )

        return data

    def search(self,
               query: str,
               limit: int = 10,
               language: str | None = None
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

        article_path = str(self.domain.entry.base_url).rstrip("/") + "/wiki/"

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
            if h.get("title")
        ]

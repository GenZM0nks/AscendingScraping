"""
learn.microsoft.com public search API (supports da-dk)
"""

from __future__ import annotations

from ascendingscraping.scraping_agents.base_agent import (
    ApiAgent,
    ApiError,
    SearchResult,
)


class MsLearnAgent(ApiAgent):
    kind = "mslearn"

    def locale(self, language: str | None) -> str:
        locales = self.api.locales or {"en": "en-us"}

        if language is None:
            return next(iter(locales.values()))

        try:
            return locales[language]
        except KeyError:
            raise ApiError(
                f"{self.domain.name}: no locale for language {language!r}"
            ) from None

    def search(
            self,
            query: str,
            limit: int = 10,
            language: str | None = None
    ) -> list[SearchResult]:

        data = self.call(
            {"search": query, "locale": self.locale(language), "$top": limit}
        )

        return [
            SearchResult(
                title=r.get("title") or r.get("url"),
                url=r.get("url"),
                updated_datetime=r.get("lastUpdatedDate")
            )
            for r in data.get("results", [])
            if r.get("url")
        ]

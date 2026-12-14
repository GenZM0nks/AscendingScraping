"""
API-agent: talks to one Domain's own search API, always through that Domain.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import ClassVar

from ascendingscraping.domain.domain import Domain


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    updated_datetime: str | None = None


class ApiAgent(ABC):
    kind: ClassVar[str]  # matches `api.type` in config

    def __init__(self, domain: Domain):
        self.domain = domain
        self.api = domain.api

    @property
    def check_robots(self) -> bool:
        return bool(self.api.get("check_robots", True))

    def call(self, parameters: dict):
        response = self.domain.get(
            self.api["url"],
            parameters,
            check_robots=self.check_robots,
            count_page=False,  # max_pages counts content pages, not API calls
        )

        response.raise_for_status()
        return response.json()

    @abstractmethod
    def search(
        self,
        query: str,
        limit: int = 10,
        language: str | None = None
        ) -> list[SearchResult]: ...

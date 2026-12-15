"""
API-agent: talks to one Domain's own search API, always through that Domain.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import ClassVar

from ascendingscraping.domain.allowlist import ApiConfiguration
from ascendingscraping.domain.domain import Domain


class ApiError(Exception):
    """The API answered, but not with something the agent can use."""


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    updated_datetime: str | None = None


class ApiAgent(ABC):
    kind: ClassVar[str]  # matches `api.type` in config

    def __init__(self, domain: Domain):
        self.domain = domain
        self.api: ApiConfiguration = domain.entry.api

    def call(self, parameters: dict) -> dict:
        response = self.domain.get(
            self.api.url,
            parameters,
            check_robots=self.api.check_robots,
            count_page=False,  # max_pages counts content pages, not API calls
        )

        response.raise_for_status()
        try:
            data = response.json()
        except ValueError as error:
            raise ApiError(f"{self.domain.name}: not JSON: {error}") from None

        if not isinstance(data, dict):
            raise ApiError(f"{self.domain.name}: not a JSON object: {data!r}")

        return data

    @abstractmethod
    def search(
        self,
        query: str,
        limit: int = 10,
        language: str | None = None
        ) -> list[SearchResult]: ...

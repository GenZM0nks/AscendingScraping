"""Frontier: one FIFO queue of URLs to visit, plus every URL seen so far."""

from __future__ import annotations

from collections import deque

from ascendingscraping.domain.url import URL


class Frontier:
    def __init__(self) -> None:
        self._queue: deque[URL] = deque()
        self._seen: set[str] = set()

    def add(self, url: URL) -> bool:
        if url.raw in self._seen:
            return False

        self._seen.add(url.raw)
        self._queue.append(url)
        return True

    def mark_seen(self, url: URL) -> None:
        self._seen.add(url.raw)

    def seen(self, url: URL) -> bool:
        return url.raw in self._seen

    def pop(self) -> URL | None:
        return self._queue.popleft() if self._queue else None

    def __len__(self) -> int:
        return len(self._queue)

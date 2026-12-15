"""
Limits on a response body, so one response can't exhaust memory or hold a
request open forever.
"""

from __future__ import annotations

import time
from collections.abc import Callable

import httpx


class ResponseLimitExceeded(httpx.HTTPError):
    """The body was over max_response_bytes, or took longer than
    max_response_seconds to arrive. Not a TransportError: never retried."""


def limit_body(
    max_bytes: int,
    max_seconds: float,
    clock: Callable[[], float] = time.monotonic,
) -> Callable[[httpx.Response], None]:
    """
    An httpx response hook which response limits size and time to decode body
    """
    def hook(response: httpx.Response) -> None:
        deadline = clock() + max_seconds
        chunks: list[bytes] = []
        size = 0

        for chunk in response.iter_bytes():
            size += len(chunk)
            if size > max_bytes:
                raise ResponseLimitExceeded(
                    f"{response.request.url}: body over {max_bytes} bytes"
                )

            if clock() > deadline:
                raise ResponseLimitExceeded(
                    f"{response.request.url}: body took over "
                    f"{max_seconds} seconds"
                )

            chunks.append(chunk)

        response._content = b"".join(chunks)

    return hook

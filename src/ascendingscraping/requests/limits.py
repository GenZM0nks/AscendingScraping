"""
Limits on a response body, so one response can't exhaust memory or hold a
request open forever.
"""

from __future__ import annotations

import time
from collections.abc import Callable

import httpx


class ResponseLimitExceeded(httpx.HTTPError):
    """
    The body was over max_response_bytes, took longer than
    max_response_seconds to arrive.
    Not a TransportError: never retried.
    """


class StackedEncodingsForbidden(httpx.HTTPError):
    """
    The input gzip chunk had stacked (multiple) Content-Encodings.
    """


def limit_body(
    max_bytes: int,
    max_seconds: float,
    clock: Callable[[], float] = time.monotonic,
) -> Callable[[httpx.Response], None]:
    """
    An httpx response hook which response limits size and time to decode body
    """
    def hook(response: httpx.Response) -> None:
        # httpx decodes each listed encoding in turn, and every gzip layer
        # multiplies the expansion of one network chunk by up to ~1000x.
        encodings = [
            value.strip().lower()
            for value in response.headers.get_list(
                "Content-Encoding", split_commas=True
            )
        ]
        if len([e for e in encodings if e != "identity"]) > 1:
            raise StackedEncodingsForbidden(
                f"{response.request.url}: stacked Content-Encoding {encodings}"
            )

        # Checked between reads, so it can fire up to one read timeout late.
        # Hooks run once headers are in: slow headers are bounded only by
        # the read timeout per read, as sync httpx has no total timeout.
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

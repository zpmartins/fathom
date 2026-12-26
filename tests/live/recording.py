"""Record a run's model traffic, with nothing in it that must stay private.

One file per attempt (YAML, vcrpy's format), kept next to the report so the
run can be replayed offline later (roadmap C7). What is stored: the request's
method, path and body and the reply. What is not: every request header (the
key is in one), the query string (some providers put the key there), the
server's address, and every reply header but the content type.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

HOST = "http://model.invalid"


def _request(request: Any) -> Any:
    request.uri = HOST + urlsplit(request.uri).path
    request.headers = {}
    return request


def _response(response: dict[str, Any]) -> dict[str, Any]:
    headers = response.get("headers") or {}
    response["headers"] = {
        k: v for k, v in headers.items() if k.lower() == "content-type"
    }
    return response


@contextmanager
def recorded(path: Path) -> Iterator[None]:
    """Every call goes to the real server and is written to ``path``."""
    import vcr

    recorder = vcr.VCR(
        record_mode="all",
        decode_compressed_response=True,
        before_record_request=_request,
        before_record_response=_response,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with recorder.use_cassette(str(path)):
        yield

"""Masking secret values in what the web UI sends (shared by the API and SSE)."""

from __future__ import annotations

from fathom.core.redaction import redactor_for

__all__ = ["TOOL_RESULT_LEN", "redactor_for", "shorten"]

TOOL_RESULT_LEN = 2000


def shorten(text: str, limit: int = TOOL_RESULT_LEN) -> str:
    """``text`` cut to ``limit`` characters, marked with an ellipsis.

    Mask before shortening: a secret cut in half no longer matches, and its
    first half would show."""
    return text if len(text) <= limit else text[:limit] + " …"

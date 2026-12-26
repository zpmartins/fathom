"""Shared text helpers: accent folding, frontmatter splitting, wikilinks."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

import yaml

_WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)")


def fold(text: str) -> str:
    """Accent- and case-insensitive normal form."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def split_page(text: str) -> tuple[dict[str, Any], str]:
    """Split a page into (frontmatter dict, body). Invalid YAML -> no frontmatter."""
    m = re.match(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", text, re.DOTALL)
    if not m:
        return {}, text
    try:
        data = yaml.safe_load(m.group(1))
    except yaml.YAMLError:
        return {}, text
    if not isinstance(data, dict):
        return {}, text
    return data, text[m.end() :]


def link_name(value: Any) -> str:
    """Folded target of a ``[[wikilink]]`` (or of a plain string)."""
    m = _WIKILINK_RE.search(str(value))
    return fold((m.group(1) if m else str(value)).strip())


def wikilinks(text: str) -> list[str]:
    """Targets of ``[[x]]``, ``[[x|y]]`` and ``[[x#h]]``, as ``x``."""
    return [m.strip() for m in _WIKILINK_RE.findall(text)]

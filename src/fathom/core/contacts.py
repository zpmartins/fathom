"""Contacts: duplicate detection for person and organisation pages.

Read-only: candidates are proposed, never merged here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from itertools import combinations
from typing import Any

from fathom.core.search.indexer import Indexer
from fathom.core.text import fold, split_page
from fathom.core.vault import Vault

_DIRS = {"person": "people", "org": "orgs"}
_NAME_RATIO = 0.85


@dataclass(frozen=True)
class Candidate:
    a: str
    b: str
    reasons: list[str] = field(default_factory=list)
    score: float = 0.0


@dataclass(frozen=True)
class Contact:
    stem: str
    names: list[str]
    emails: list[str]
    org: str
    role: str


def _as_list(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [str(value).strip()]


def load_contacts(vault: Vault, type: str = "person") -> list[Contact]:
    if type not in _DIRS:
        raise ValueError(f"type must be 'person' or 'org', not '{type}'")
    folder = vault.root / "wiki" / _DIRS[type]
    out: list[Contact] = []
    if not folder.is_dir():
        return out
    for p in sorted(folder.glob("*.md")):
        fm, _ = split_page(p.read_text(encoding="utf-8", errors="replace"))
        title = str(fm.get("title") or fm.get("name") or "").strip() or p.stem
        out.append(
            Contact(
                stem=p.stem,
                names=[title, *_as_list(fm.get("aliases"))],
                emails=[fold(e) for e in _as_list(fm.get("email"))],
                org=str(fm.get("org") or "").strip(),
                role=str(fm.get("role") or "").strip(),
            )
        )
    return out


def _tokens(name: str) -> list[str]:
    return [t for t in re.split(r"[\s.]+", fold(name)) if t]


def _initial_match(x: str, y: str) -> bool:
    return (
        x == y or (len(x) == 1 and y.startswith(x)) or (len(y) == 1 and x.startswith(y))
    )


def _names_similar(n1: str, n2: str) -> bool:
    f1, f2 = fold(n1).strip(), fold(n2).strip()
    if not f1 or not f2:
        return False
    if SequenceMatcher(None, f1, f2).ratio() >= _NAME_RATIO:
        return True
    t1, t2 = _tokens(n1), _tokens(n2)
    return (
        len(t1) >= 2
        and len(t2) >= 2
        and t1[-1] == t2[-1]
        and _initial_match(t1[0], t2[0])
    )


def duplicate_candidates(
    vault: Vault, indexer: Indexer | None = None, type: str = "person"
) -> list[Candidate]:
    contacts = load_contacts(vault, type)
    similar: set[tuple[str, str]] = set()
    if indexer is not None:
        for a, b, _ in indexer.near_duplicates(type):
            similar.add((min(a, b), max(a, b)))
    found: list[Candidate] = []
    for x, y in combinations(contacts, 2):
        a, b = sorted((x.stem, y.stem))
        reasons: list[str] = []
        if set(x.emails) & set(y.emails):
            reasons.append("same email")
        if any(_names_similar(n, m) for n in x.names for m in y.names):
            reasons.append("similar name")
        if (a, b) in similar:
            reasons.append("similar content")
        if reasons:
            found.append(Candidate(a, b, reasons, float(len(reasons))))
    return sorted(found, key=lambda c: (-c.score, c.a, c.b))

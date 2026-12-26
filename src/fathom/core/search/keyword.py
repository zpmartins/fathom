"""Keyword (grep-style) search over wiki pages: the fallback and the 1A behaviour."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from fathom.core.search.chunks import chunk_document
from fathom.core.text import fold, link_name, split_page
from fathom.core.vault import Vault


@dataclass
class PageHit:
    path: str
    stem: str
    type: str
    title: str
    snippet: str
    score: float


def _as_list(value) -> list:
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def name_keys(vault: Vault, folder: str, name: str | None) -> set[str] | None:
    """Folded names a filter value matches: the stem and title of its page.

    ``folder`` is ``initiatives``, ``platforms`` or ``communities``. The page is found by stem
    first, then by title (as the status engine does), so ``cloud-migration``,
    ``Cloud migration`` and ``[[cloud-migration]]`` all give the same set.
    With no such page the filter matches its own folded text only.
    """
    if not name or not name.strip():
        return None
    key = link_name(name)
    d = vault.root / "wiki" / folder
    pages = []
    for p in sorted(d.glob("*.md")) if d.is_dir() else []:
        fm, _ = split_page(p.read_text(encoding="utf-8", errors="replace"))
        pages.append((fold(p.stem), fold(str(fm.get("title") or p.stem).strip())))
    for i in (0, 1):  # stem first, then title
        for pg in pages:
            if pg[i] == key:
                return set(pg)
    return {key}


def page_date(fm: dict) -> str:
    for k in ("date", "created", "saved"):
        if fm.get(k):
            return str(fm[k])
    return ""


def keyword_search(
    vault: Vault,
    query: str,
    limit: int,
    type: str | None = None,
    initiative: str | None = None,
    platform: str | None = None,
    person: str | None = None,
    since: str | None = None,
    community: str | None = None,
) -> list[PageHit]:
    terms = list(dict.fromkeys(fold(query).split()))
    if not terms:
        return []
    limit = max(1, min(50, int(limit)))
    want_type = fold(type) if type else None
    want_initiative = name_keys(vault, "initiatives", initiative)
    want_platform = name_keys(vault, "platforms", platform)
    want_community = name_keys(vault, "communities", community)
    want_person = fold(person).strip() if person else None
    want_since = str(since)[:10] if since else None
    wiki = vault.root / "wiki"
    paths: list[Path] = sorted(wiki.rglob("*.md")) if wiki.is_dir() else []
    scored: list[PageHit] = []
    for path in paths:
        text = path.read_text(encoding="utf-8", errors="replace")
        fm, body = split_page(text)
        folded = fold(text)
        score = sum(1 for t in terms if t in folded)
        if score == 0:
            continue
        ptype = fm.get("type")
        if want_type and fold(str(ptype or "")) != want_type:
            continue
        if want_initiative or want_platform or want_community:
            rel_path = path.relative_to(vault.root).as_posix()
            (chunk,) = chunk_document(rel_path, text, 10**9)[:1]
            if want_initiative and not want_initiative & set(chunk.initiatives):
                continue
            if want_platform and not want_platform & set(chunk.platforms):
                continue
            if want_community and not want_community & set(chunk.communities):
                continue
        if want_person:
            people = [
                link_name(p)
                for k in ("people", "attendees")
                for p in _as_list(fm.get(k))
            ]
            if not any(want_person in n for n in people):
                continue
        if want_since:
            d = page_date(fm)[:10]
            if not d or d < want_since:
                continue
        line = ""
        for raw_line in body.splitlines():
            if any(t in fold(raw_line) for t in terms):
                line = raw_line.strip()[:160]
                break
        rel = path.relative_to(vault.root).as_posix()
        scored.append(
            PageHit(
                path=rel,
                stem=path.stem,
                type=str(ptype or "page"),
                title=str(fm.get("title") or path.stem),
                snippet=line,
                score=float(score),
            )
        )
    scored.sort(key=lambda h: (-h.score, h.path))
    return scored[:limit]

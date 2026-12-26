"""Split documents into heading-bounded chunks for the vector index."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from fathom.core.text import fold, link_name, split_page

_HEADING_RE = re.compile(r"^#{1,6} +(.*?)\s*#*\s*$")


@dataclass(frozen=True)
class Chunk:
    key: str
    path: str
    layer: str
    type: str
    title: str
    heading: str
    text: str
    initiatives: tuple[str, ...]
    platforms: tuple[str, ...]
    people: tuple[str, ...]
    date: str
    hash: str
    communities: tuple[str, ...] = ()


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def _links(value: Any) -> tuple[str, ...]:
    """Folded link targets; mapping entries are read from their ``platform`` key."""
    out: list[str] = []
    for item in _as_list(value):
        if isinstance(item, dict):
            if "platform" not in item or item["platform"] is None:
                continue
            item = item["platform"]
        if not isinstance(item, str):
            continue
        name = link_name(item)
        if name:
            out.append(name)
    return tuple(dict.fromkeys(out))


def _sections(body: str) -> list[tuple[str, str]]:
    sections: list[tuple[str, list[str]]] = [("", [])]
    in_fence = False
    for line in body.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        m = None if in_fence else _HEADING_RE.match(line)
        if m and not line.lstrip().startswith("```"):
            sections.append((m.group(1).strip(), []))
        else:
            sections[-1][1].append(line)
    return [(h, "\n".join(lines).strip()) for h, lines in sections]


def _pieces(section: str, max_chars: int) -> list[str]:
    if len(section) <= max_chars:
        return [section]
    out: list[str] = []
    cur = ""
    for para in re.split(r"\n\s*\n", section):
        para = para.strip()
        if not para:
            continue
        cand = f"{cur}\n\n{para}" if cur else para
        if len(cand) <= max_chars:
            cur = cand
            continue
        if cur:
            out.append(cur)
            cur = ""
        while len(para) > max_chars:
            out.append(para[:max_chars])
            para = para[max_chars:]
        cur = para
    if cur:
        out.append(cur)
    return out


def chunk_document(path: str, content: str, max_chars: int) -> list[Chunk]:
    fm, body = split_page(content)
    layer = "raw" if path.startswith("raw/") else "wiki"
    stem = PurePosixPath(path).stem
    title = str(fm.get("title") or stem)
    ctype = str(fm.get("type") or ("source" if layer == "raw" else "page"))
    initiatives = _links(fm.get("initiatives"))
    platforms = _links(fm.get("platforms"))
    if ctype == "initiative":
        initiatives = tuple(dict.fromkeys((*initiatives, fold(stem))))
    elif ctype == "platform":
        platforms = tuple(dict.fromkeys((*platforms, fold(stem))))
    communities = _links(fm.get("communities"))
    if ctype == "community":
        communities = tuple(dict.fromkeys((*communities, fold(stem))))
    people = tuple(
        link_name(p) for k in ("people", "attendees") for p in _as_list(fm.get(k))
    )
    date = ""
    for k in ("date", "created", "saved"):
        if fm.get(k):
            date = str(fm[k])
            break

    def make(n: int, heading: str, section: str) -> Chunk:
        text = f"{title}\n{heading}\n{section}".strip()
        return Chunk(
            key=f"{path}#{n}",
            path=path,
            layer=layer,
            type=ctype,
            title=title,
            heading=heading,
            text=text,
            initiatives=initiatives,
            platforms=platforms,
            communities=communities,
            people=people,
            date=date,
            hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        )

    chunks: list[Chunk] = []
    for heading, section in _sections(body):
        if not section:
            continue
        for piece in _pieces(section, max_chars):
            chunks.append(make(len(chunks), heading, piece))
    return chunks or [make(0, "", "")]

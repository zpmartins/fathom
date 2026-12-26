"""Slides from a page (F-032): a wiki page as a Marp slide deck, no model.

``page_slides`` turns a page into Markdown that Marp (https://marp.app: the
VS Code extension, or ``npx @marp-team/marp-cli deck.md --pptx``) shows as
slides, or exports to PowerPoint or PDF:

- a title slide: the page title, its type and date, and its first paragraph;
- one slide per ``##`` section, its ``###`` parts kept as bold lines;
- a long section is cut into several slides (``(2)``, ``(3)``) so none holds
  more than ``MAX_LINES`` lines;
- wiki links become their plain names, generated-block markers and HTML
  comments are dropped, frontmatter is left out;
- a last slide names the page the deck came from.

The page is not changed; the deck is printed or saved where the owner says.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from fathom.core.text import split_page

MAX_LINES = 12
_LINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_FENCE_RE = re.compile(r"^(```|~~~)")


@dataclass
class _Section:
    title: str
    lines: list[str] = field(default_factory=list)


def _plain_links(text: str) -> str:
    return _LINK_RE.sub(lambda m: (m.group(2) or m.group(1)).strip(), text)


def _sections(body: str) -> tuple[str, list[str], list[_Section]]:
    """``(h1, lines before the first ##, sections)``."""
    h1 = ""
    lead: list[str] = []
    out: list[_Section] = []
    fenced = False
    for line in body.split("\n"):
        if _FENCE_RE.match(line.strip()):
            fenced = not fenced
        if not fenced and line.startswith("# ") and not h1 and not out:
            h1 = line[2:].strip()
            continue
        if not fenced and line.startswith("## "):
            out.append(_Section(line[3:].strip()))
            continue
        if not fenced and line.startswith("### "):
            line = f"**{line[4:].strip()}**"
        (out[-1].lines if out else lead).append(line.rstrip())
    return h1, lead, out


def _trim(lines: list[str]) -> list[str]:
    """Without blank lines at the ends and runs of blank lines."""
    out: list[str] = []
    for line in lines:
        if not line.strip() and (not out or not out[-1].strip()):
            continue
        out.append(line)
    while out and not out[-1].strip():
        out.pop()
    return out


def _chunks(lines: list[str]) -> list[list[str]]:
    """``lines`` cut into slides of at most ``MAX_LINES`` lines, at blank
    lines or list items where possible, never inside a code fence or table."""
    chunks: list[list[str]] = [[]]
    fenced = False
    for line in lines:
        cur = chunks[-1]
        starts_item = line.lstrip().startswith(("- ", "* ", "|")) or not line.strip()
        if (
            len(cur) >= MAX_LINES
            and not fenced
            and starts_item
            and not line.lstrip().startswith("|")
        ):
            chunks.append([])
            cur = chunks[-1]
            if not line.strip():
                continue
        if _FENCE_RE.match(line.strip()):
            fenced = not fenced
        cur.append(line)
    return [_trim(c) for c in chunks if _trim(c)]


def _first_paragraph(lines: list[str]) -> str:
    para: list[str] = []
    for line in _trim(lines):
        if not line.strip():
            if para:
                break
            continue
        if line.lstrip().startswith(("|", "```", "- ", "* ", "**")) and not para:
            break
        para.append(line.strip())
    return " ".join(para)


def page_slides(text: str, rel: str) -> str:
    """The Marp deck of one page (``text``, at vault path ``rel``)."""
    fm, body = split_page(text)
    body = _COMMENT_RE.sub("", _plain_links(body))
    h1, lead, sections = _sections(body)
    title = str(fm.get("title") or h1 or rel.rsplit("/", 1)[-1].removesuffix(".md"))
    title = _plain_links(title)
    facts = [str(fm[k]) for k in ("type", "status") if fm.get(k)]
    day = (
        fm.get("updated")
        or fm.get("status_date")
        or fm.get("date")
        or fm.get("created")
    )
    if day:
        facts.append(str(day)[:10])
    slides: list[str] = []
    cover = [f"# {title}"]
    if facts:
        cover.append(" · ".join(facts))
    summary = _first_paragraph(lead) or next(
        (str(fm[k]) for k in ("summary", "description", "goal") if fm.get(k)), ""
    )
    if summary:
        cover += ["", summary]
    slides.append("\n".join(cover))
    rest = _trim(lead)
    if rest and _first_paragraph(rest) == summary:
        # the lead's first paragraph is on the cover; the rest gets a slide
        i = next((n for n, s in enumerate(rest) if not s.strip()), len(rest))
        rest = _trim(rest[i:])
    if rest:
        sections.insert(0, _Section("Overview", rest))
    for s in sections:
        parts = _chunks(_trim(s.lines))
        if not parts:
            slides.append(f"## {s.title}")
            continue
        for n, part in enumerate(parts, 1):
            head = s.title if len(parts) == 1 or n == 1 else f"{s.title} ({n})"
            slides.append(f"## {head}\n\n" + "\n".join(part))
    slides.append(f"From the Fathom page `{rel}`")
    safe = title.replace('"', "'")
    header = (
        f'---\nmarp: true\ntheme: default\npaginate: true\ntitle: "{safe}"\n---\n\n'
    )
    return header + "\n\n---\n\n".join(slides) + "\n"

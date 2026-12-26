"""Working notes: what the owner taught, kept on subject pages.

A note line lives under ``## Working notes`` on a people, org, platform,
initiative or community page::

    - 📌 <text> · YYYY-MM-DD · from [[<source-stem>]] · answer A-<id> ^n-<id>

The section is owner text: Fathom only appends to it (``append_note``), and
every other byte of the page stays unchanged. Other lines in the section are
owner prose, read as notes without an id.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from fathom.core.actions import new_action_id
from fathom.core.text import fold, split_page
from fathom.core.vault import Vault

SECTION = "## Working notes"
NOTE_MARK = "- 📌"
SUBJECT_FOLDERS = ("people", "orgs", "platforms", "initiatives", "communities")
NOTE_RE = re.compile(
    r"^- 📌 (?P<text>\S.*?) · (?P<date>\d{4}-\d{2}-\d{2})"
    r" · from \[\[(?P<source>[^\]|#]+)\]\]"
    r" · answer (?P<answer>A-[a-z0-9]{4,12})"
    r" \^n-(?P<id>[a-z0-9]{4,12})[ \t]*$"
)
NOTE_ID_RE = re.compile(r"\^n-([a-z0-9]{4,12})\b")


@dataclass(frozen=True)
class Note:
    text: str
    date: str
    source: str
    answer_id: str  # "A-xxxx"
    note_id: str  # without "n-"


def today() -> date:
    return date.today()


def parse_note(line: str) -> Note | None:
    m = NOTE_RE.match(line.rstrip("\r\n"))
    if not m:
        return None
    return Note(m["text"], m["date"], m["source"], m["answer"], m["id"])


_NEUTRALISE = (("[[", "["), ("]]", "]"), ("^n-", "n-"))


def clean_text(text: str) -> str:
    """A note's text on one line: whitespace runs (newlines too) become one
    space, and ``[[``, ``]]`` and ``^n-`` are neutralised so the text cannot
    fake a link, a source or a note id."""
    out = " ".join(text.split())
    changed = True
    while changed:
        before = out
        for old, new in _NEUTRALISE:
            out = out.replace(old, new)
        changed = out != before
    return out


def format_note(text: str, day: date, source: str, answer_id: str, note_id: str) -> str:
    answer = answer_id if answer_id.startswith("A-") else f"A-{answer_id}"
    nid = note_id.removeprefix("^").removeprefix("n-")
    return (
        f"{NOTE_MARK} {clean_text(text)} · {day.isoformat()} · from [[{source}]]"
        f" · answer {answer} ^n-{nid}"
    )


def new_note_id(existing: set[str]) -> str:
    return new_action_id(existing)


def _is_heading(line: str) -> bool:
    return line.startswith("## ")


def _is_section(line: str) -> bool:
    return line.rstrip() == SECTION


def _section_span(lines: list[str]) -> tuple[int, int] | None:
    """(heading index, end index exclusive) of the first ``## Working notes``."""
    for i, line in enumerate(lines):
        if _is_section(line.rstrip("\r\n")):
            end = next(
                (
                    j
                    for j in range(i + 1, len(lines))
                    if _is_heading(lines[j].rstrip("\r\n"))
                ),
                len(lines),
            )
            return i, end
    return None


def section_line_numbers(lines: list[str]) -> list[int]:
    """Indexes of the lines inside every ``## Working notes`` section
    (headings excluded)."""
    out: list[int] = []
    inside = False
    for i, line in enumerate(lines):
        bare = line.rstrip("\r\n")
        if _is_section(bare):
            inside = True
        elif _is_heading(bare):
            inside = False
        elif inside:
            out.append(i)
    return out


def has_section(text: str) -> bool:
    return any(_is_section(ln.rstrip("\r")) for ln in text.split("\n"))


def all_notes_sections(text: str) -> list[list[str]]:
    """The non-blank lines of every ``## Working notes`` section, in order."""
    lines = [ln.rstrip("\r") for ln in text.split("\n")]
    out: list[list[str]] = []
    i = 0
    while i < len(lines):
        if _is_section(lines[i]):
            j = i + 1
            while j < len(lines) and not _is_heading(lines[j]):
                j += 1
            out.append([ln for ln in lines[i + 1 : j] if ln.strip()])
            i = j
        else:
            i += 1
    return out


def remove_note_line(text: str, note_id: str) -> str | None:
    """``text`` without the one note line under a ``## Working notes`` carrying
    ``^n-<note_id>``; None if no note line or several carry it. No other byte
    changes."""
    lines = text.splitlines(keepends=True)
    hits = [
        i
        for i in section_line_numbers(lines)
        if (n := parse_note(lines[i].strip())) is not None and n.note_id == note_id
    ]
    if len(hits) != 1:
        return None
    del lines[hits[0]]
    return "".join(lines)


def find_notes(vault: Vault, note_id: str) -> list[tuple[Path, Note]]:
    """Every note line with ``^n-<note_id>`` under a ``## Working notes`` in the
    wiki (a look-alike line elsewhere on a page is not a note)."""
    out = []
    for p in wiki_pages(vault):
        text = p.read_text(encoding="utf-8", errors="replace")
        for ln in (ln for section in all_notes_sections(text) for ln in section):
            n = parse_note(ln.strip())
            if n is not None and n.note_id == note_id:
                out.append((p, n))
    return out


def notes_section(text: str) -> list[str]:
    """The non-blank lines under ``## Working notes``, up to the next ``## ``."""
    lines = text.split("\n")
    span = _section_span(lines)
    if span is None:
        return []
    return [ln.rstrip("\r") for ln in lines[span[0] + 1 : span[1]] if ln.strip()]


def append_note(text: str, line: str) -> str:
    """Append ``line`` to the section (after its last line), or add the section
    at the end of the page. Every other byte of ``text`` is kept."""
    lines = text.splitlines(keepends=True)
    span = _section_span(lines)
    if span is None:
        sep = "" if text.endswith("\n") or not text else "\n"
        return f"{text}{sep}\n{SECTION}\n\n{line}\n"
    start, end = span
    last = next((j for j in range(end - 1, start, -1) if lines[j].strip()), None)
    if last is None:  # an empty section: a blank line, the note, then the rest
        head = "".join(lines[: start + 1])
        if not head.endswith("\n"):
            head += "\n"
        rest = "".join(lines[start + 1 :])
        gap = "\n" if rest and rest.strip() and not rest.startswith("\n") else ""
        return f"{head}\n{line}\n{gap}{rest}"
    head = "".join(lines[: last + 1])
    if not head.endswith("\n"):
        head += "\n"
    return f"{head}{line}\n{''.join(lines[last + 1 :])}"


# -- pages ---------------------------------------------------------------------


def wiki_pages(vault: Vault) -> list[Path]:
    wiki = vault.root / "wiki"
    return sorted(wiki.rglob("*.md")) if wiki.is_dir() else []


def is_subject_page(vault: Vault, path: Path) -> bool:
    """Is the page's real path under ``wiki/{people,orgs,platforms,initiatives,communities}/``?"""
    try:
        parts = path.resolve().relative_to(vault.root.resolve()).parts
    except (ValueError, OSError):
        return False
    return len(parts) >= 3 and parts[0] == "wiki" and parts[1] in SUBJECT_FOLDERS


def page_title(path: Path) -> str:
    fm, _ = split_page(path.read_text(encoding="utf-8", errors="replace"))
    title = fm.get("title")
    return str(title) if title else path.stem


def resolve_page(vault: Vault, ref: str, prefer_subject: bool = False) -> Path | None:
    """A wiki page by ``wiki/x.md`` path, stem or title (accent/case-insensitive).

    ``ref`` is already stripped of ``[[...]]`` and ``/vault/``. Stems win over
    titles; with ``prefer_subject`` a subject page wins among equal matches.
    """
    ref = ref.strip()
    if not ref:
        return None
    if "/" in ref or ref.endswith(".md"):
        rel = ref if ref.endswith(".md") else f"{ref}.md"
        path = (vault.root / rel).resolve()
        wiki = (vault.root / "wiki").resolve()
        if path.is_relative_to(wiki) and path.is_file():
            return vault.root / path.relative_to(vault.root.resolve())
        return None
    pages = wiki_pages(vault)
    key = fold(ref)

    def pick(found: list[Path]) -> Path | None:
        if prefer_subject:
            found = sorted(found, key=lambda p: not is_subject_page(vault, p))
        return found[0] if found else None

    return pick([p for p in pages if fold(p.stem) == key]) or pick(
        [p for p in pages if fold(page_title(p)) == key]
    )


def note_ids(vault: Vault) -> set[str]:
    out: set[str] = set()
    for p in wiki_pages(vault):
        out.update(NOTE_ID_RE.findall(p.read_text(encoding="utf-8", errors="replace")))
    return out

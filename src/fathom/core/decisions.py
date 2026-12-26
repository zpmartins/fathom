"""The decision log.

Decisions come from two places, read without a model:

- **Meeting notes**: each bullet under a meeting page's ``## Decisions``,
  dated by the meeting and linked to the initiatives, platforms and
  communities in its frontmatter (and to any ``#initiative/<slug>`` tag on
  the bullet itself).
- **The log page** ``wiki/decisions.md``: one line per decision under
  ``## Logged``, ``- YYYY-MM-DD what was decided #initiative/<slug>``. Quick
  capture writes it for ``decision: …`` (web, phone, CLI, Fathom's MCP server
  for coding agents, and a ``[fathom decision]`` mail); chat agents and the
  owner can add lines by hand.

The status-page refresh lists them, newest first, in a generated
``## Decision log`` block on each initiative, platform and community page,
and all of them, by subject, at the end of the log page.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from fathom.core.text import split_page
from fathom.core.vault import Vault

LOG = "wiki/decisions.md"
ALL_BLOCK = ("decisions-all", "## All decisions")
PAGE_BLOCK = ("decisions", "## Decision log")
LOGGED = "## Logged"
SHOWN = 15  # newest decisions listed on a status page
MAX_TEXT = 500

_TEMPLATE = """---
type: decision-log
title: Decisions
---
# Decisions

Every decision in one place: the ones you log here and the ones in meeting
notes. Log one per line under **Logged**, newest last:
`- 2026-12-19 What was decided #initiative/<slug>`. Quick capture does it for
`decision: …`. The list at the end is generated; edit the lines instead.

## Logged

"""
SCOPE_FIELDS = ("initiatives", "platforms", "communities")
_TAG_FIELD = {"initiative": "initiatives", "platform": "platforms", "community": "communities"}
# the slug stops before trailing sentence punctuation ("#initiative/billing.")
TAG_RE = re.compile(
    r"(?<![\w/])#(initiative|platform|community)/([^\s#\]\[|^]*[^\s#\]\[|^.,;:!?)])"
)
_LOG_LINE_RE = re.compile(r"^\s*[-*]\s+(\d{4}-\d{2}-\d{2})\s+(.+?)\s*$")
# a top-level bullet only: an indented one is a detail of the decision above
_BULLET_RE = re.compile(r"^[-*]\s+(?!\[[ xX]\])(.+?)\s*$")
_H2_RE = re.compile(r"^## (.+?)\s*$", re.MULTILINE)
_NONE = {"none", "none.", "(none)", "-", "n/a"}

Origin = Literal["meeting", "log"]


@dataclass(frozen=True)
class Decision:
    when: str | None  # YYYY-MM-DD
    text: str  # without its subject tags
    page: str  # the stem of the page it is on
    origin: Origin
    # (field, name): field is initiatives / platforms / communities, name a
    # link target or a tag slug as written (the refresh resolves it).
    scopes: tuple[tuple[str, str], ...] = ()


def _section(body: str, heading: str) -> str:
    ms = list(_H2_RE.finditer(body))
    for i, m in enumerate(ms):
        if m.group(1).strip().lower() == heading.lower():
            end = ms[i + 1].start() if i + 1 < len(ms) else len(body)
            return body[m.end() : end]
    return ""


def split_tags(text: str) -> tuple[str, tuple[tuple[str, str], ...]]:
    """The text without its ``#initiative/<slug>`` tags, and the tags as scopes."""
    scopes = tuple((_TAG_FIELD[m[1]], m[2]) for m in TAG_RE.finditer(text))
    plain = " ".join(TAG_RE.sub("", text).split())
    plain = re.sub(r"\s+([.,;:!?])", r"\1", plain)  # "in March ." -> "in March."
    return plain, scopes


def _targets(value: object) -> list[str]:
    items = value if isinstance(value, list) else [value] if value else []
    out = []
    for v in items:
        if not isinstance(v, str):
            continue
        name = v.strip()
        if name.startswith("[[") and name.endswith("]]"):
            name = name[2:-2]
        name = name.split("|")[0].split("#")[0].strip()
        if name:
            out.append(name)
    return out


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def from_meetings(vault: Vault) -> list[Decision]:
    folder = vault.root / "wiki" / "meetings"
    out: list[Decision] = []
    for p in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        fm, body = split_page(_read(p))
        when = fm.get("date")
        when = str(when)[:10] if when else None
        page_scopes = tuple(
            (f, name) for f in SCOPE_FIELDS for name in _targets(fm.get(f))
        )
        for line in _section(body, "Decisions").splitlines():
            m = _BULLET_RE.match(line)
            if not m or m[1].strip().lower() in _NONE:
                continue
            text, tags = split_tags(m[1])
            if text:
                scopes = tuple(dict.fromkeys(page_scopes + tags))
                out.append(Decision(when, text, p.stem, "meeting", scopes))
    return out


def from_log(vault: Vault) -> list[Decision]:
    _, body = split_page(_read(vault.root / LOG))
    out = []
    for line in _section(body, LOGGED.removeprefix("## ")).splitlines():
        m = _LOG_LINE_RE.match(line)
        if m:
            text, scopes = split_tags(m[2])
            if text:
                out.append(Decision(m[1], text, Path(LOG).stem, "log", scopes))
    return out


def scan(vault: Vault) -> list[Decision]:
    """Every decision, newest first (undated last)."""
    found = from_meetings(vault) + from_log(vault)
    return sorted(found, key=lambda d: (d.when is not None, d.when or ""), reverse=True)


def line(d: Decision) -> str:
    """One decision as a list line: date, text, and where it is from."""
    when = f"{d.when} " if d.when else ""
    where = f" ([[{d.page}]])" if d.origin == "meeting" else ""
    return f"- {when}{d.text}{where}"


def page_block(found: list[Decision]) -> str:
    """The ``## Decision log`` block of one status page."""
    if not found:
        return "None yet: decisions from its meetings and the decision log appear here."
    lines = [line(d) for d in found[:SHOWN]]
    if len(found) > SHOWN:
        lines.append(f"- … {len(found) - SHOWN} older in [[decisions]]")
    return "\n".join(lines)


@dataclass
class Logged:
    text: str
    when: str
    tags: list[str]
    line: str
    commit: str | None = None


def add_decision(
    vault: Vault,
    text: str,
    now: datetime | None = None,
    source: str = "web",
    wait: bool = True,
    tags: list[str] | None = None,
) -> Logged:
    """Append a decision to the log page and commit it (under the vault lock).
    ``tags`` (``#initiative/<slug>`` …) are added after the text's own."""
    from fathom.core.derived import refresh_derived
    from fathom.core.quick_capture import _insert
    from fathom.core.worklog import VaultBusy

    now = now or datetime.now()
    text = " ".join(str(text or "").split())
    plain, _ = split_tags(text)
    if not plain:
        raise ValueError("say what was decided")
    if len(plain) > MAX_TEXT:
        raise ValueError(f"a decision is at most {MAX_TEXT} characters; shorten it")
    written = [f"#{m[1]}/{m[2]}" for m in TAG_RE.finditer(text)]
    for t in tags or []:
        if t not in written:
            written.append(t)
    entry = " ".join([f"- {now:%Y-%m-%d}", plain, *written])
    path = vault.root / LOG

    def busy() -> None:
        if not wait:
            raise VaultBusy("Fathom is busy with a turn; try again in a minute")

    with vault.lock(on_wait=busy):
        vault.commit_owner_edits()
        page = _read(path) if path.is_file() else _TEMPLATE
        page = _insert(page, LOGGED, entry)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(page, encoding="utf-8")
        refresh_derived(vault, {LOG}, now.date())
        short = plain if len(plain) <= 60 else plain[:57] + "..."
        commit = vault.commit(f"fathom: logged decision ({source}): {short}")
    return Logged(plain, f"{now:%Y-%m-%d}", written, entry, commit)

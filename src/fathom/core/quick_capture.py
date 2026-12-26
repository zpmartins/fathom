"""Quick capture: jot a to-do or a note now, file it properly later.

A capture lands at once, with no model call, in the vault's inbox page
``wiki/inbox.md``: a to-do as a normal action line (so it is in To-dos, Today
and the digest straight away), a note as a timestamped line under
``## Notes``. Each capture is one commit. ``filing_request`` is the prompt of
the optional agent turn that files the notes into the right pages and takes
them out of the inbox.

A to-do's text may say who and when, in plain words:

- ``@Ana`` or ``@"Ana Silva"`` or ``[[Ana Silva]]``: the owner, matched to a
  person page by name or alias where one fits;
- ``by friday``, ``due tomorrow``, ``today``, ``by 2026-12-18``, ``next week``,
  ``by 18/12``: the due date (the next such day; ``next week`` is Monday);
- ``note:`` or ``idea:`` first makes a note (an idea's text starts "Idea:");
  ``log:`` a worklog line;
- ``in the guild Data``, ``for the project billing``, ``initiative Atlas``:
  a community, platform or initiative page named right after a word that
  says its kind (in any naming style) tags the to-do with it
  (``#community/<stem>``), so it shows on that page.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal

from fathom.core.actions import meta_text, new_action_id, next_due, scan_actions
from fathom.core.contacts import load_contacts
from fathom.core.derived import refresh_derived
from fathom.core.text import fold
from fathom.core.vault import Vault
from fathom.core.worklog import Logged, Pages, VaultBusy, add_entry, link_names

INBOX = "wiki/inbox.md"
MAX_TEXT = 2000
Kind = Literal["todo", "note", "log", "decision"]

_TEMPLATE = """---
type: inbox
title: Inbox
---

# Inbox

Quick captures land here (web UI, `fathom capture`, MCP clients). To-dos are
ordinary action items; notes wait to be filed into the right pages.

## To-dos

## Notes
"""

_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_FULL_DAY = "|".join(_DAYS)
_SHORT_DAY = "|".join(d[:3] for d in _DAYS)
# Words that are a date wherever they stand ...
_STRONG = (
    r"today|tomorrow|tmrw|next\s+week|(?:next\s+)?(?:" + _FULL_DAY + r")"
    r"|\d{4}-\d{2}-\d{2}"
)
# ... and ones that are only a date after by/due/on/until ("buy sun cream",
# "the 3/4 split" are not dates).
_WEAK = r"(?:next\s+)?(?:" + _SHORT_DAY + r")|\d{1,2}/\d{1,2}"
_DUE_RE = re.compile(
    r"(?:^|\s)(?:(?:by|due|on|until)\s+(?P<w1>" + _STRONG + "|" + _WEAK + r")"
    r"|(?P<w2>" + _STRONG + r"))(?![\w'’/-])",
    re.IGNORECASE,
)
_OWNER_RE = re.compile(r'(?:^|\s)@(?:"(?P<q>[^"]{1,80})"|(?P<w>[^\s@,.;:!?]{1,60}))')
_LINK_RE = re.compile(r"\[\[(?P<n>[^\]|#]{1,80})(?:[|#][^\]]*)?\]\]")
# "note: ..." or "todo - ..." (a colon or dash after the word), or "[ ] ...".
# "decision" takes a colon or a spaced dash only ("decision-making" is a word).
_PREFIX_RE = re.compile(
    r"^\s*(?:(?P<p>todo|to-do|task|note|idea|log|worklog|decision(?=\s*:|\s+-\s))\s*[:\-]\s*|\[\s?\]\s+)",
    re.IGNORECASE,
)
_MARKERS = ("^a-", "👤", "📅", "[[", "]]", "|", "#")


@dataclass
class Captured:
    kind: Kind
    text: str
    owner: str | None = None
    due: date | None = None
    priority: str | None = None  # high | medium | low, from "!", "!!", "!low"
    recur: str | None = None  # "every week", ...
    id: str | None = None  # the to-do's action id (a worklog entry's id)
    line: str = ""
    commit: str | None = None
    logged: Logged | None = None  # a worklog entry (F-021)
    tags: list[str] | None = None  # "#community/data", from "in the guild Data"


_TAG_KINDS = ("initiative", "platform", "community")  # in the order tags are written
_TAG_SAFE_RE = re.compile(r"^[^\s#\]\[|^]+$")


def _group_tags(text: str, vault: Vault) -> list[str]:
    """``#<kind>/<stem>`` for each initiative, platform or community page the
    text names right after a word saying its kind ("in the guild Data")."""
    try:
        cued = link_names(text, Pages(vault), unknown=False).cued
    except OSError:
        return []
    out = []
    for kind in _TAG_KINDS:
        for ref in cued:
            tag = f"#{kind}/{ref.stem}"
            if ref.type == kind and _TAG_SAFE_RE.match(ref.stem) and tag not in out:
                out.append(tag)
    return out


def _resolve_due(word: str, today: date) -> date | None:
    w = " ".join(word.lower().split())
    if w == "today":
        return today
    if w in ("tomorrow", "tmrw"):
        return today + timedelta(days=1)
    if w == "next week":
        return today + timedelta(days=7 - today.weekday())
    nxt = w.startswith("next ")
    w = w.removeprefix("next ")
    for i, d in enumerate(_DAYS):
        if w in (d, d[:3]):
            if nxt:  # that day in the coming Monday-to-Sunday week
                return today + timedelta(days=7 - today.weekday() + i)
            # the next such day; "friday" said on a Friday is a week away
            return today + timedelta(days=(i - today.weekday()) % 7 or 7)
    try:
        return date.fromisoformat(w)
    except ValueError:
        pass
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})", w)
    if m:  # day/month, the next one from today (29/2: the next leap year)
        for year in range(today.year, today.year + 9):
            try:
                d = date(year, int(m[2]), int(m[1]))
            except ValueError:
                continue
            if d >= today:
                return d
    return None


def _clean(name: str) -> str:
    """A name or text that cannot break an action line's markers."""
    for m in _MARKERS:
        name = name.replace(m, " ")
    return " ".join(name.split())


def _person(token: str, vault: Vault) -> str | None:
    """The person page title that ``token`` names (name, alias or a first
    name only one person has), or None."""
    key = fold(token).strip()
    exact: str | None = None
    firsts: list[str] = []
    for c in load_contacts(vault):
        names = [fold(n).strip() for n in c.names]
        if key in names:
            exact = c.names[0]
            break
        if any(n.split()[:1] == [key] for n in names if n):
            firsts.append(c.names[0])
    if exact:
        return exact
    if len(firsts) == 1:
        return firsts[0]
    return None


_PRIO_RE = re.compile(r"(?<!\S)(?:!!?|!(high|medium|med|low))(?!\S)", re.IGNORECASE)
_RECUR_WORDS_RE = re.compile(
    r"(?<![\w'’/-])every (?:([1-9][0-9]?) )?(days?|weekdays?|weeks?|months?|years?"
    r"|monday|tuesday|wednesday|thursday|friday|saturday|sunday)(?![\w'’/-])",
    re.IGNORECASE,
)


def _take(
    text: str, masked: str, rx: re.Pattern[str]
) -> tuple[str, str, re.Match[str] | None]:
    """Remove the last match of ``rx`` found outside [[links]]."""
    hits = list(rx.finditer(masked))
    if not hits:
        return text, masked, None
    m = hits[-1]
    cut = lambda t: (t[: m.start()] + t[m.end() :]).replace("  ", " ")
    return cut(text), cut(masked), m


def parse_capture(
    text: str, vault: Vault, today: date, kind: Kind | None = None
) -> Captured:
    """Split a typed capture into kind, text, owner and due date."""
    from fathom.core.issue_todos import mark_keys

    text = mark_keys(" ".join(text.split()))[:MAX_TEXT]
    m = _PREFIX_RE.match(text)
    if m:
        # A typed "note:" wins over the default; "todo:" over nothing.
        word = (m["p"] or "").lower()
        if word in ("note", "idea"):
            kind = "note"
        if word in ("log", "worklog"):
            raise ValueError("a worklog entry is not a to-do or a note")
        if word == "decision":
            raise ValueError("a decision is not a to-do or a note")
        kind = kind or "todo"
        text = text[m.end() :]
        if word == "idea":  # an idea is a note that says so
            text = f"Idea: {text}" if text else ""
    if kind == "note":
        return Captured("note", text or "(no text)")
    owner = None
    om = _OWNER_RE.search(text)
    if om:
        token = om["q"] or om["w"]
        owner = _person(token, vault) or _clean(token) or None
        text = (text[: om.start()] + text[om.end() :]).strip()
    else:  # a link to a person page names the owner (other links do not)
        for lm in _LINK_RE.finditer(text):
            owner = _person(lm["n"], vault)
            if owner:
                break
    # Dates, priority and repeat words are looked for outside [[links]] only.
    masked = _LINK_RE.sub(lambda x: "\0" * len(x[0]), text)
    priority = recur = None
    text, masked, pm = _take(text, masked, _PRIO_RE)
    if pm:
        word = (pm[1] or "").lower()
        priority = {
            "": "high",
            "high": "high",
            "medium": "medium",
            "med": "medium",
            "low": "low",
        }[word]
    text, masked, rm = _take(text, masked, _RECUR_WORDS_RE)
    if rm:
        recur = f"every {rm[1] + ' ' if rm[1] else ''}{rm[2].lower()}"
    due = None
    hits = list(_DUE_RE.finditer(masked))
    if hits:  # the last date phrase wins
        dm = hits[-1]
        due = _resolve_due(dm["w1"] or dm["w2"], today)
        if due is not None:
            text = (text[: dm.start()] + text[dm.end() :]).strip()
    text = text.strip(" ,;-") or "(no text)"
    # A to-do line must stay one parsable line: no markers of its own
    # outside its [[links]].
    text = text.replace("^a-", "^ a-")
    for sign in ("👤", "📅", "⏫", "🔼", "🔽", "🔁", "⏳"):
        text = text.replace(sign, "")
    text = " ".join(text.split()) or "(no text)"
    tags = _group_tags(text, vault)
    if recur and due is None:
        # "every monday" starts on the next Monday (today if it is one);
        # "every week" starts today.
        weekdayish = recur.split()[-1].rstrip("s") in (
            "weekday",
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
            "sunday",
        )
        due = next_due(recur, today - timedelta(days=1)) if weekdayish else today
    return Captured("todo", text, owner, due, priority, recur, tags=tags)


def _insert(page: str, heading: str, line: str) -> str:
    """Add ``line`` at the end of the ``heading`` section."""
    lines = page.rstrip("\n").split("\n")
    try:
        start = lines.index(heading)
    except ValueError:
        return page.rstrip("\n") + f"\n\n{heading}\n\n{line}\n"
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    pad = [""] if end == start + 1 else []
    lines[end:end] = [*pad, line]
    return "\n".join(lines) + "\n"


def add_capture(
    vault: Vault,
    text: str,
    kind: Kind | None = None,
    now: datetime | None = None,
    source: str = "web",
    wait: bool = True,
) -> Captured:
    """Append a capture to the inbox page and commit it (under the vault lock).

    With ``wait=False`` a vault held by a turn raises ``VaultBusy`` at once."""
    now = now or datetime.now()
    if not text.strip():
        raise ValueError("nothing to capture")
    m = _PREFIX_RE.match(text)
    if m and (m["p"] or "").lower() in ("log", "worklog"):
        kind, text = "log", text[m.end() :]
    if kind == "log":  # a worklog line, on its day page (F-021)
        logged = add_entry(vault, text, now, source, wait)
        plain = _LINK_RE.sub(lambda x: x[0][2:-2].split("|")[-1], logged.draft.text)
        return Captured("log", plain, id=logged.id, commit=logged.commit, logged=logged)
    if m and (m["p"] or "").lower() == "decision":
        kind, text = "decision", text[m.end() :]
    if kind == "decision":  # a line on the decision log page
        from fathom.core.decisions import add_decision

        found = add_decision(
            vault, text, now, source, wait, tags=_group_tags(text, vault)
        )
        return Captured(
            "decision", found.text, commit=found.commit, line=found.line, tags=found.tags
        )
    cap = parse_capture(text, vault, now.date(), kind)
    path = vault.root / INBOX

    def busy() -> None:
        if not wait:
            raise VaultBusy("Fathom is busy with a turn; try again in a minute")

    with vault.lock(on_wait=busy):
        vault.commit_owner_edits()  # the owner's own edits keep their commit
        page = path.read_text(encoding="utf-8") if path.is_file() else _TEMPLATE
        if cap.kind == "todo":
            cap.id = new_action_id({i.id for i in scan_actions(vault)})
            parts = [f"- [ ] {cap.text}"]
            if cap.owner:
                parts.append(f"👤 [[{cap.owner}]]")
            if cap.due:
                parts.append(f"📅 {cap.due.isoformat()}")
            meta = meta_text(cap.priority, cap.recur, None)
            tags = "".join(f" {t}" for t in cap.tags or [])
            cap.line = " ".join(parts) + meta + tags + f" ^a-{cap.id}"
            page = _insert(page, "## To-dos", cap.line)
        else:
            cap.line = f"- {now:%Y-%m-%d %H:%M} {cap.text}"
            page = _insert(page, "## Notes", cap.line)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(page, encoding="utf-8")
        refresh_derived(vault, {INBOX}, now.date())
        label = "to-do" if cap.kind == "todo" else "note"
        short = cap.text if len(cap.text) <= 60 else cap.text[:57] + "..."
        cap.commit = vault.commit(f"fathom: captured {label} ({source}): {short}")
    return cap


def inbox_notes(vault: Vault) -> list[str]:
    """The note lines still waiting under ``## Notes``."""
    path = vault.root / INBOX
    if not path.is_file():
        return []
    out: list[str] = []
    inside = False
    for line in path.read_text(encoding="utf-8").split("\n"):
        if line.startswith("## "):
            inside = line.strip() == "## Notes"
        elif inside and line.startswith("- "):
            out.append(line[2:])
    return out


def filing_request() -> str:
    return (
        f"File the quick notes in /vault/{INBOX} (the lines under ## Notes). For "
        "each note, add what it says to the page it is about (a person, "
        "initiative, platform, meeting or concept page; create a page only when "
        "none fits), with the note's date as the source. A note that is really "
        "a task becomes an action item on the page it belongs to. Then remove "
        "the filed lines from the inbox and keep the rest of the page as it is. "
        "Reply with one line per note: where it went."
    )


def inbox_path(vault_root: Path) -> Path:
    return Path(vault_root) / INBOX

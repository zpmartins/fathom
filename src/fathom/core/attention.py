"""Attention points: the generated ``attention`` block of ``wiki/attention.md``.

Refreshed after every session from the pending threads and the vault:
questions and approvals waiting, email source pages not yet placed on a
subject page, notes learned in the last week, and tasks due soon. Text outside
the block is never touched. ``fathom chat`` prints its counts on start.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from fathom.core.actions import ActionItem, format_item, scan_actions, sort_key
from fathom.core.approval_middleware import redact as redact_keys
from fathom.core.blocks import replace_block
from fathom.core.graph import build_graph
from fathom.core.inbox import message_hash, thread_hash
from fathom.core.notes import SUBJECT_FOLDERS, all_notes_sections, parse_note
from fathom.core.session import PendingInterrupt
from fathom.core.text import split_page
from fathom.core.vault import Vault

ATTENTION_FILE = "wiki/attention.md"
BLOCK = "attention"
HEADING = "# Attention"
NOTES_DAYS = 7
DUE_DAYS = 2
SUMMARY_LEN = 120
SECTIONS = (
    ("questions", "Questions waiting"),
    ("approvals", "Approvals waiting"),
    ("unplaced", "Emails not placed"),
    ("notes_learned", "Notes learned"),
    ("tasks_due", "Tasks due"),
)
_SUBJECTS = tuple(f"wiki/{f}/" for f in SUBJECT_FOLDERS)


def _one_line(text: Any) -> str:
    """One line, with no way to open or close an HTML comment (block markers)."""
    out = " ".join(str(text).split())
    return out.replace("<!--", "<!‐‐").replace("-->", "‐‐>")


def _question_text(p: PendingInterrupt) -> str:
    if p.kind == "note":
        verb = "Remove" if p.payload.get("action") == "remove" else "Save"
        return f'{verb} note on [[{p.payload.get("page")}]]: "{p.payload.get("note")}"?'
    if p.kind == "limit":
        limits = p.payload.get("limits") or []
        return "Token limit reached. " + "; ".join(str(x) for x in limits)
    questions = p.payload.get("questions") or []
    return "; ".join(str(q) for q in questions) or "question"


def _args_summary(args: Any, redact: Callable[[str], str] | None) -> str:
    shown = redact_keys(args) if isinstance(args, dict) else args
    text = json.dumps(shown, ensure_ascii=False, default=str)
    if redact is not None:
        text = redact(text)
    text = " ".join(text.split())
    if len(text) > SUMMARY_LEN:
        text = text[: SUMMARY_LEN - 1] + "…"
    return text


def _email_sources(vault: Vault) -> list[tuple[str, dict]]:
    """``(vault-relative path, frontmatter)`` of each ``kind: email`` source page."""
    folder = vault.root / "wiki" / "sources"
    if not folder.is_dir():
        return []
    out = []
    for p in sorted(folder.rglob("*.md")):
        fm, _ = split_page(p.read_text(encoding="utf-8", errors="replace"))
        if str(fm.get("kind") or "").strip().lower() == "email":
            out.append((p.relative_to(vault.root).as_posix(), fm))
    return out


def _source_by_hash(sources: list[tuple[str, dict]]) -> dict[str, str]:
    """Message hash -> source page stem, from the pages' ``message_id``."""
    out: dict[str, str] = {}
    for rel, fm in sources:
        mid = fm.get("message_id")
        if isinstance(mid, str | int) and str(mid).strip():
            out.setdefault(message_hash(str(mid).strip()), Path(rel).stem)
    return out


def _unplaced(
    vault: Vault, sources: list[tuple[str, dict]], items: list[ActionItem]
) -> list[str]:
    if not sources:
        return []
    tagged = {i.path for i in items if i.initiatives or i.platforms or i.communities}
    g = build_graph(vault)
    by_path = {d.get("path"): n for n, d in g.nodes(data=True)}
    out = []
    for rel, _ in sources:
        if rel in tagged:
            continue
        node = by_path.get(rel)
        linked = node is not None and any(
            str(g.nodes[u].get("path", "")).startswith(_SUBJECTS)
            for u, _ in g.in_edges(node)
        )
        if not linked:
            out.append(Path(rel).stem)
    return sorted(out, reverse=True)  # date-prefixed stems: newest first


def _notes_learned(vault: Vault, today: date) -> list[dict]:
    since = today - timedelta(days=NOTES_DAYS)
    out = []
    for folder in SUBJECT_FOLDERS:
        d = vault.root / "wiki" / folder
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*.md")):
            text = p.read_text(encoding="utf-8", errors="replace")
            for section in all_notes_sections(text):
                for line in section:
                    n = parse_note(line.strip())
                    if n is None:
                        continue
                    try:
                        day = date.fromisoformat(n.date)
                    except ValueError:
                        continue
                    if since <= day <= today:
                        out.append(
                            {
                                "page": p.stem,
                                "text": n.text,
                                "note_id": n.note_id,
                                "answer_id": n.answer_id,
                                "date": n.date,
                            }
                        )
    return sorted(out, key=lambda n: (n["date"], n["page"]), reverse=True)


def tasks_due(items: list[ActionItem], today: date) -> list[ActionItem]:
    """Open items overdue or due within ``DUE_DAYS`` days."""
    cutoff = today + timedelta(days=DUE_DAYS)
    return sorted(
        (i for i in items if not i.done and i.due is not None and i.due <= cutoff),
        key=sort_key,
    )


def attention_data(
    vault: Vault,
    pending: list[PendingInterrupt],
    today: date,
    redact: Callable[[str], str] | None = None,
) -> dict:
    """What needs the owner: one list per section of the attention page.

    ``redact`` masks secret values in question and note text and in approval
    summaries."""
    sources = _email_sources(vault)
    by_hash = _source_by_hash(sources)
    questions, approvals = [], []
    for p in pending:
        if p.kind in ("question", "note", "limit"):
            h = thread_hash(p.thread_id)
            text = _question_text(p)
            questions.append(
                {
                    "thread": p.thread_id,
                    "kind": p.kind,
                    "text": redact(text) if redact is not None else text,
                    "source": by_hash.get(h) if h else None,
                }
            )
        else:
            approvals.append(
                {
                    "thread": p.thread_id,
                    "tool": str(p.payload.get("tool")),
                    "summary": _args_summary(p.payload.get("args"), redact),
                }
            )
    items = scan_actions(vault)
    return {
        "questions": questions,
        "approvals": approvals,
        "unplaced": _unplaced(vault, sources, items),
        "notes_learned": _notes_learned(vault, today),
        "tasks_due": tasks_due(items, today),
    }


def _lines(key: str, data: dict, today: date) -> list[str]:
    if key == "questions":
        return [
            f"- {_one_line(q['thread'])}: {_one_line(q['text'])}"
            + (f" — [[{q['source']}]]" if q["source"] else "")
            for q in data[key]
        ]
    if key == "approvals":
        return [
            f"- {_one_line(a['thread'])}: {_one_line(a['tool'])} — "
            f"{_one_line(a['summary'])}"
            for a in data[key]
        ]
    if key == "unplaced":
        return [f"- [[{stem}]]" for stem in data[key]]
    if key == "notes_learned":
        return [
            f"- [[{n['page']}]]: {_one_line(n['text'])} "
            f"(^n-{n['note_id']}, answer {n['answer_id']})"
            for n in data[key]
        ]
    return [
        format_item(i, ["overdue"] if i.due and i.due < today else None)
        for i in data[key]
    ]


def render_attention(data: dict, today: date) -> str:
    """The content of the ``attention`` block: every section, ``- None.`` if empty."""
    out: list[str] = []
    for key, title in SECTIONS:
        if out:
            out.append("")
        out += [f"### {title}", ""]
        out += _lines(key, data, today) or ["- None."]
    return "\n".join(out)


def update_attention(
    vault: Vault,
    pending: list[PendingInterrupt],
    today: date,
    redact: Callable[[str], str] | None = None,
) -> bool:
    """Rewrite the ``attention`` block; True when the page changed.

    Raises ValueError when the page's block markers are malformed.
    """
    path = vault.root / ATTENTION_FILE
    text = path.read_text(encoding="utf-8") if path.is_file() else f"{HEADING}\n"
    content = render_attention(attention_data(vault, pending, today, redact), today)
    new = replace_block(text, BLOCK, content, heading=HEADING)
    if path.is_file() and new == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new, encoding="utf-8")
    return True

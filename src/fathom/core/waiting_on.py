"""Waiting on others: the open to-dos that other people owe you.

Every to-do line names its owner (``👤 [[Name]]``). Once ``config.yaml`` says
who you are (``me:``, the names, aliases or emails you go by), the open
to-dos owned by anyone else are what you wait on, grouped by person, most
overdue first, with how long each has been open (the date of the page it is
on, for a meeting's notes) and a ready-made nudge to send them. No model is
called; nothing is sent.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

from fathom.core.actions import ActionItem, scan_actions, sort_key
from fathom.core.prep import people_index
from fathom.core.text import fold, link_name, split_page
from fathom.core.vault import Vault

_DATED_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")


@dataclass
class OwedItem:
    id: str
    text: str
    due: str | None
    overdue: bool
    path: str
    since: str | None  # when it was asked for, if the page is dated


@dataclass
class Owed:
    owner: str  # as written on the to-do lines
    page: str | None  # their person page, if there is one
    items: list[OwedItem] = field(default_factory=list)

    @property
    def overdue(self) -> int:
        return sum(1 for i in self.items if i.overdue)

    def to_json(self) -> dict[str, Any]:
        return {**asdict(self), "overdue": self.overdue, "nudge": nudge_text(self)}


def _key(index: dict[str, str], name: str) -> str:
    """One key per person: their page's stem, else the folded name."""
    folded = link_name(name)
    return index.get(folded, folded)


def my_keys(vault: Vault, me: list[str]) -> set[str]:
    index = people_index(vault)
    return {_key(index, n) for n in me if n.strip()}


def is_mine(owner: str | None, keys: set[str], index: dict[str, str]) -> bool:
    return owner is not None and _key(index, owner) in keys


def _since(vault: Vault, item: ActionItem, cache: dict[str, str | None]) -> str | None:
    """The date of the page a to-do is on: frontmatter ``date``, else a date
    in its file name. Inbox and other undated pages give None."""
    if item.path not in cache:
        found = None
        try:
            fm, _ = split_page((vault.root / item.path).read_text(encoding="utf-8"))
            if fm.get("date"):
                found = str(fm["date"])[:10]
        except OSError:
            pass
        if found is None and (m := _DATED_RE.search(item.path.rsplit("/", 1)[-1])):
            found = m.group(1)
        cache[item.path] = found
    return cache[item.path]


def waiting_on(vault: Vault, me: list[str], today: date | None = None) -> list[Owed]:
    """Open to-dos owned by someone other than ``me``, grouped by person:
    the people with the most overdue items first, then the most items."""
    today = today or date.today()
    index = people_index(vault)
    mine = my_keys(vault, me)
    groups: dict[str, Owed] = {}
    since: dict[str, str | None] = {}
    for item in sorted(scan_actions(vault), key=sort_key):
        if item.done or not item.owner or item.snoozed(today):
            continue
        if is_mine(item.owner, mine, index):
            continue
        key = _key(index, item.owner)
        stem = index.get(link_name(item.owner))
        group = groups.setdefault(
            key,
            Owed(
                owner=item.owner,
                page=f"wiki/people/{stem}.md" if stem else None,
            ),
        )
        group.items.append(
            OwedItem(
                id=item.id,
                text=item.text,
                due=item.due.isoformat() if item.due else None,
                overdue=item.due is not None and item.due < today,
                path=item.path,
                since=_since(vault, item, since),
            )
        )
    return sorted(
        groups.values(), key=lambda g: (-g.overdue, -len(g.items), fold(g.owner))
    )


def _first_name(name: str) -> str:
    return name.replace("[[", "").replace("]]", "").split()[0] if name.strip() else ""


def nudge_text(group: Owed) -> str:
    """A short, friendly follow-up to paste into a chat or an email."""
    hi = f"Hi {_first_name(group.owner)},"
    items = group.items[:5]
    if len(items) == 1:
        it = items[0]
        when = f" (due {it.due})" if it.due else ""
        return f"{hi} any news on {it.text}{when}? Thanks!"
    lines = [f"{hi} a quick check on these:"]
    for it in items:
        lines.append(f"- {it.text}" + (f" (due {it.due})" if it.due else ""))
    if len(group.items) > len(items):
        lines.append(f"(and {len(group.items) - len(items)} more)")
    lines.append("Anything blocking? Thanks!")
    return "\n".join(lines)

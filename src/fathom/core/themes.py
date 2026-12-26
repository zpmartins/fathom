"""Themes (F-030): what runs across the wiki, read from the shape of its graph.

The pages and their links (``core/graph.py``) are split into communities, groups of
pages that link to each other more than to the rest (Louvain modularity, as
GraphRAG uses Leiden). This needs no model, and a fixed seed gives the same split
for the same graph. Each community big enough to matter becomes a theme page,
``wiki/themes/<slug>.md`` (``type: theme``), with a generated ``theme`` block:

- a one-paragraph summary: which initiatives, platforms, communities and
  concepts it runs across and who is most involved;
- its central pages (the most linked inside the theme), its pages by kind,
  its latest meetings, how many to-dos are open on its pages, and the
  themes it connects to.

Everything outside the block is the owner's: a better title, a paragraph of
their own. A theme keeps its page from one run to the next while most of its
pages stay together (the new group that shares the most pages with an old one
takes its page). A theme that no longer stands out keeps its page, marked as
faded, and the owner can delete it. ``wiki/index.md`` lists the themes in a
generated ``themes-index`` block under ``## Themes``.

Themes are refreshed by ``fathom themes`` (``--write`` to save) and every night
by ``fathom serve`` (``themes:`` in ``config.yaml``); one commit, ``themes: ...``.
"""

from __future__ import annotations

import contextlib
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Any

import networkx as nx

from fathom.core.blocks import has_block, replace_block, strip_blocks
from fathom.core.graph import build_graph
from fathom.core.health import last_date
from fathom.core.text import fold, split_page, wikilinks
from fathom.core.vault import Vault, slugify_title

log = logging.getLogger(__name__)

JOB_ID = "fathom:themes"
FOLDER = "wiki/themes"
BLOCK = "theme"
INDEX_BLOCK = "themes-index"
INDEX_HEADING = "## Themes"
SEED = 7
MIN_PAGES = 4  # pages in a community before it is a theme
MAX_THEMES = 12
KEEP_OVERLAP = 0.3  # share of pages two runs have in common to keep a page
CENTRAL = 5
LISTED = 12  # pages listed per kind
MEETINGS = 5
# Kinds that can carry a theme; a group of only people or meetings is not one.
ANCHORS = ("initiative", "platform", "community", "concept")
KIND_LABELS = (
    ("initiative", "Initiatives"),
    ("platform", "Platforms"),
    ("community", "Communities"),
    ("concept", "Concepts"),
    ("person", "People"),
    ("org", "Organisations"),
    ("system", "Systems"),
    ("analysis", "Analyses"),
    ("source", "Sources"),
    ("meeting", "Meetings"),
)
# Pages that are views or catalogues, never theme members.
_SKIP_STEMS = {"index", "log", "overview", "actions", "inbox", "attention"}
_SKIP_FOLDERS = ("wiki/themes/", "wiki/worklog/", "wiki/digests/", "wiki/code/")
_OPEN_TODO = re.compile(r"^\s*- \[ \] ", re.MULTILINE)


@dataclass
class Theme:
    slug: str
    title: str
    members: list[str]  # node keys (folded stems), central first
    central: list[str]
    links_inside: int
    neighbours: dict[str, int] = field(default_factory=dict)  # slug -> links
    last: date | None = None
    open_todos: int = 0
    existing: bool = False  # the page was there before this run

    @property
    def path(self) -> str:
        return f"{FOLDER}/{self.slug}.md"


@dataclass
class ThemeRun:
    themes: list[Theme]
    faded: list[str]  # paths of theme pages whose theme no longer stands out
    written: list[str] = field(default_factory=list)
    commit: str | None = None

    def as_json(self) -> dict[str, Any]:
        return {
            "themes": [
                {
                    "slug": t.slug,
                    "title": t.title,
                    "path": t.path,
                    "pages": len(t.members),
                    "central": t.central,
                    "links_inside": t.links_inside,
                    "neighbours": t.neighbours,
                    "last": t.last.isoformat() if t.last else None,
                    "open_todos": t.open_todos,
                    "new": not t.existing,
                }
                for t in self.themes
            ],
            "faded": self.faded,
            "written": self.written,
            "commit": self.commit,
        }


# -- the communities -------------------------------------------------------------


def _member_graph(g: nx.MultiDiGraph) -> nx.Graph:
    """Wiki pages that can belong to a theme, with one weighted edge per pair."""
    keep = {
        n
        for n, d in g.nodes(data=True)
        if str(d.get("path", "")).startswith("wiki/")
        and str(d.get("path", "")).endswith(".md")
        and not str(d.get("path")).startswith(_SKIP_FOLDERS)
        and n not in _SKIP_STEMS
        and d.get("type") != "theme"
    }
    h = nx.Graph()
    h.add_nodes_from(sorted(keep))
    for a, b in g.edges():
        if a in keep and b in keep and a != b:
            w = h[a][b]["weight"] + 1 if h.has_edge(a, b) else 1
            h.add_edge(a, b, weight=w)
    h.remove_nodes_from([n for n in list(h) if h.degree(n) == 0])
    return h


def communities(g: nx.MultiDiGraph) -> list[list[str]]:
    """Groups of pages, each sorted central first; biggest groups first."""
    h = _member_graph(g)
    if h.number_of_edges() == 0:
        return []
    groups = nx.community.louvain_communities(h, weight="weight", seed=SEED)
    out = []
    for group in groups:
        sub = h.subgraph(group)
        ranked = sorted(group, key=lambda n: (-sub.degree(n, weight="weight"), n))
        types = {g.nodes[n].get("type") for n in group}
        if len(group) >= MIN_PAGES and types & set(ANCHORS):
            out.append(ranked)
    out.sort(key=lambda m: (-len(m), m[0]))
    return out[:MAX_THEMES]


# -- naming and keeping pages ----------------------------------------------------


def _existing(root: Path) -> dict[str, set[str]]:
    """Theme pages there now: path -> the pages their block lists."""
    folder = root / FOLDER
    out: dict[str, set[str]] = {}
    if not folder.is_dir():
        return out
    for p in sorted(folder.glob("*.md")):
        if p.is_symlink():
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"<!-- theme:start -->(.*?)<!-- theme:end -->", text, re.DOTALL)
        out[f"{FOLDER}/{p.name}"] = {fold(t) for t in wikilinks(m[1])} if m else set()
    return out


def _title(g: nx.MultiDiGraph, members: list[str]) -> str:
    anchors = [n for n in members if g.nodes[n].get("type") in ANCHORS][:2]
    names = [str(g.nodes[n].get("title") or n) for n in anchors or members[:2]]
    return " and ".join(names)


def _match(groups: list[list[str]], old: dict[str, set[str]]) -> dict[int, str]:
    """Group index -> the old theme page it keeps (most pages in common first)."""
    pairs = []
    for i, grp in enumerate(groups):
        s = set(grp)
        for path, members in old.items():
            if not members:
                continue
            j = len(s & members) / len(s | members)
            if j >= KEEP_OVERLAP:
                pairs.append((j, i, path))
    taken: dict[int, str] = {}
    used: set[str] = set()
    for _, i, path in sorted(pairs, reverse=True):
        if i not in taken and path not in used:
            taken[i] = path
            used.add(path)
    return taken


def find_themes(vault: Vault, g: nx.MultiDiGraph | None = None) -> ThemeRun:
    """The themes in the vault now, matched to the theme pages already there."""
    g = g if g is not None else build_graph(vault)
    groups = communities(g)
    old = _existing(vault.root)
    kept = _match(groups, old)
    used = {PurePosixPath(p).stem for p in old}
    themes: list[Theme] = []
    for i, members in enumerate(groups):
        if i in kept:
            slug, existing = PurePosixPath(kept[i]).stem, True
        else:
            anchor = next(
                (n for n in members if g.nodes[n].get("type") in ANCHORS), members[0]
            )
            base = slugify_title(str(g.nodes[anchor].get("title") or anchor)) or "theme"
            slug, n = base, 2
            while slug in used:
                slug, n = f"{base}-{n}", n + 1
            existing = False
        used.add(slug)
        title = _title(g, members)
        if existing:  # the owner's title wins
            with contextlib.suppress(OSError):
                page = (vault.root / FOLDER / f"{slug}.md").read_text(encoding="utf-8")
                title = str(split_page(page)[0].get("title") or title)
        sub = g.subgraph(members)
        themes.append(
            Theme(
                slug=slug,
                title=title,
                members=members,
                central=members[:CENTRAL],
                links_inside=sum(1 for a, b in sub.edges() if a != b),
                existing=existing,
            )
        )
    # links between themes
    owner = {n: t.slug for t in themes for n in t.members}
    for t in themes:
        counts: Counter[str] = Counter()
        for n in t.members:
            for other in set(g.successors(n)) | set(g.predecessors(n)):
                o = owner.get(other)
                if o and o != t.slug:
                    counts[o] += 1
        t.neighbours = dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:5])
    # activity: the latest date on a member page, and open to-dos
    for t in themes:
        days: list[date] = []
        for n in t.members:
            rel = g.nodes[n].get("path")
            try:
                text = (vault.root / rel).read_text(encoding="utf-8", errors="replace")  # pyright: ignore[reportOperatorIssue] (a missing path is caught as TypeError)
            except (OSError, TypeError):
                continue
            fm, body = split_page(text)
            d = last_date(fm)
            if d:
                days.append(d)
            t.open_todos += len(_OPEN_TODO.findall(strip_blocks(body)))
        t.last = max(days) if days else None
    faded = sorted(set(old) - {t.path for t in themes})
    return ThemeRun(themes=themes, faded=faded)


# -- the pages -------------------------------------------------------------------


def _link(g: nx.MultiDiGraph, n: str) -> str:
    stem = PurePosixPath(str(g.nodes[n].get("path") or n)).stem
    return f"[[{stem}]]"


def _date_of(g: nx.MultiDiGraph, root: Path, n: str) -> date | None:
    try:
        fm = split_page((root / g.nodes[n]["path"]).read_text(encoding="utf-8"))[0]
    except (OSError, KeyError):
        return None
    return last_date(fm)


def summary(g: nx.MultiDiGraph, t: Theme) -> str:
    by_kind: dict[str, list[str]] = {}
    for n in t.members:
        by_kind.setdefault(str(g.nodes[n].get("type")), []).append(n)
    parts = []
    for kind, label in KIND_LABELS[:4]:
        items = by_kind.get(kind, [])[:3]
        if items:
            parts.append(f"{label.lower()} {', '.join(_link(g, n) for n in items)}")
    people = by_kind.get("person", [])[:3]
    text = f"Runs across {'; '.join(parts) or 'its pages'}"
    if people:
        text += f", with {', '.join(_link(g, n) for n in people)} most involved"
    return text + "."


def render(g: nx.MultiDiGraph, root: Path, t: Theme, titles: dict[str, str]) -> str:
    lines = [summary(g, t), ""]
    facts = f"{len(t.members)} pages, {t.links_inside} links between them"
    if t.last:
        facts += f", last activity {t.last.isoformat()}"
    if t.open_todos:
        facts += f", {t.open_todos} open to-do{'s' if t.open_todos != 1 else ''}"
    lines += [facts + ".", ""]
    lines.append("- **Central:** " + ", ".join(_link(g, n) for n in t.central))
    by_kind: dict[str, list[str]] = {}
    for n in t.members:
        by_kind.setdefault(str(g.nodes[n].get("type")), []).append(n)
    known = {k for k, _ in KIND_LABELS}
    for kind, label in KIND_LABELS:
        items = by_kind.get(kind, [])
        if not items or kind == "meeting":
            continue
        more = f" and {len(items) - LISTED} more" if len(items) > LISTED else ""
        links = ", ".join(_link(g, n) for n in sorted(items[:LISTED]))
        lines.append(f"- **{label}:** {links}{more}")
    other = sorted(n for k, ns in by_kind.items() if k not in known for n in ns)
    if other:
        lines.append(
            "- **Other pages:** " + ", ".join(_link(g, n) for n in other[:LISTED])
        )
    meetings = by_kind.get("meeting", [])
    if meetings:
        dated = sorted(
            meetings,
            key=lambda n: (_date_of(g, root, n) or date.min, n),
            reverse=True,
        )
        lines.append(
            f"- **Latest meetings:** {', '.join(_link(g, n) for n in dated[:MEETINGS])}"
            + (f" ({len(meetings)} in all)" if len(meetings) > MEETINGS else "")
        )
    if t.neighbours:
        lines.append(
            "- **Connects to:** "
            + ", ".join(
                f"[[{s}|{titles.get(s, s)}]] ({n} link{'s' if n != 1 else ''})"
                for s, n in t.neighbours.items()
            )
        )
    return "\n".join(lines)


FADED = (
    "This theme no longer stands out in the graph: its pages now link more to "
    "other themes. Keep this page for what you wrote on it, or delete it."
)


def _page(old: str | None, t: Theme, block: str, today: date) -> str:
    if old is None:
        return (
            f"---\ntype: theme\ntitle: {t.title}\ncreated: {today.isoformat()}\n"
            f"updated: {today.isoformat()}\n---\n# {t.title}\n\n"
            "A theme found in the graph of the wiki: pages that link to each other "
            "more than to the rest. Fathom keeps the block below; write your own "
            "notes around it.\n\n"
            f"<!-- {BLOCK}:start -->\n{block}\n<!-- {BLOCK}:end -->\n"
        )
    return replace_block(old, BLOCK, block)


def _index(titles: dict[str, str], themes: list[Theme]) -> str:
    if not themes:
        return "No themes yet."
    return "\n".join(
        f"- [[{t.slug}|{titles[t.slug]}]]: {len(t.members)} pages" for t in themes
    )


def write_themes(vault: Vault, run: ThemeRun, today: date | None = None) -> list[str]:
    """Write the theme pages and the index block; the paths that changed."""
    today = today or date.today()
    g = build_graph(vault)
    root = vault.root
    titles: dict[str, str] = {}
    for t in run.themes:
        titles[t.slug] = t.title
        p = root / t.path
        if p.exists():
            fm = split_page(p.read_text(encoding="utf-8", errors="replace"))[0]
            titles[t.slug] = str(fm.get("title") or t.title)  # the owner's title wins
    changed: list[str] = []
    (root / FOLDER).mkdir(parents=True, exist_ok=True)
    for t in run.themes:
        p = root / t.path
        if p.is_symlink():
            continue
        old = p.read_text(encoding="utf-8") if p.exists() else None
        if old is not None and not has_block(old, BLOCK):
            continue  # the owner removed the block: leave the page alone
        try:
            new = _page(old, t, render(g, root, t, titles), today)
        except ValueError as e:
            log.warning("%s: %s", t.path, e)
            continue
        if new != old:
            if old is not None:
                new = _touch(new, today)
            p.write_text(new, encoding="utf-8")
            changed.append(t.path)
    for rel in run.faded:
        p = root / rel
        if p.is_symlink() or not p.exists():
            continue
        old = p.read_text(encoding="utf-8")
        if not has_block(old, BLOCK):
            continue
        try:
            new = replace_block(old, BLOCK, FADED)
        except ValueError:
            continue
        if new != old:
            p.write_text(new, encoding="utf-8")
            changed.append(rel)
    index = root / "wiki" / "index.md"
    if index.exists() and not index.is_symlink():
        old = index.read_text(encoding="utf-8")
        try:
            new = replace_block(
                old, INDEX_BLOCK, _index(titles, run.themes), heading=INDEX_HEADING
            )
        except ValueError as e:
            log.warning("wiki/index.md: %s", e)
            new = old
        if new != old:
            index.write_text(new, encoding="utf-8")
            changed.append("wiki/index.md")
    run.written = changed
    return changed


def _touch(text: str, today: date) -> str:
    """Set ``updated`` in the frontmatter to ``today``."""
    if not text.startswith("---\n"):
        return text
    end = text.find("\n---", 4)
    if end == -1:
        return text
    head = text[4:end]
    line = f"updated: {today.isoformat()}"
    if re.search(r"(?m)^updated:.*$", head):
        head = re.sub(r"(?m)^updated:.*$", line, head, count=1)
    else:
        head = head + "\n" + line
    return "---\n" + head + text[end:]


def refresh(vault: Vault, today: date | None = None) -> ThemeRun:
    """Find the themes and save them in one commit (when anything changed)."""
    from fathom.core.derived import refresh_derived

    with vault.lock():
        vault.commit_owner_edits()
        run = find_themes(vault)
        changed = write_themes(vault, run, today)
        if changed:
            refresh_derived(vault, set(changed), today)
            n = len(run.themes)
            run.commit = vault.commit(f"themes: {n} theme{'s' if n != 1 else ''}")
    return run


# -- the schedule ------------------------------------------------------------------


def wanted_schedule(cfg: Any) -> str | None:
    tc = getattr(cfg, "themes", None)
    if tc is None or not tc.enabled or not tc.schedule:
        return None
    return tc.schedule


def scheduled_refresh(home: Path) -> None:
    """What the scheduler runs. Never raises."""
    from fathom.core.config import load_config

    try:
        cfg = load_config(Path(home))
        refresh(Vault(cfg.vault))
    except Exception as e:  # noqa: BLE001 - a schedule must not crash serve
        log.warning("themes failed: %s", e)

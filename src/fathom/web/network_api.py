"""Routes for the Graph and People screens (F-009, F-005), read-only.

Both read the vault as it is now: the graph is built from the pages (as
``fathom graph`` builds it), not from ``graph/graph.json``, so an edit shows
without a rebuild. Responses go through the app's redacting response class.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

import networkx as nx
from fastapi import APIRouter, HTTPException

from fathom.core.actions import scan_actions
from fathom.core.graph import MAX_DEPTH, _ego, build_graph
from fathom.core.status_pages import _target, dashboard_data
from fathom.core.text import fold, split_page

MAX_NODES = 400
MAX_INDEX = 5000  # nodes listed for "find" on the Graph screen
MAX_RELATED = 50
# How a person is tied to a page that points at them, by edge kind.
_MEETING_KINDS = {"attendees", "people"}


def _node(g: nx.MultiDiGraph, n: str) -> dict[str, Any]:
    d = g.nodes[n]
    return {
        "id": n,
        "type": d.get("type", "page"),
        "title": d.get("title", n),
        "path": d.get("path") or None,
    }


def graph_payload(
    g: nx.MultiDiGraph,
    focus: str | None = None,
    depth: int = 1,
    types: set[str] | None = None,
    limit: int = MAX_NODES,
) -> dict[str, Any]:
    """Nodes and edges for the Graph screen.

    ``focus`` keeps what is within ``depth`` of that node (it is always kept);
    ``types`` keeps only those node types. Past ``limit`` nodes, the best
    connected are kept and ``truncated`` says how many were left out."""
    all_types = Counter(str(d.get("type", "page")) for _, d in g.nodes(data=True))
    if focus is not None:
        dist = _ego(g, focus, depth)
        keep = set(dist)
    else:
        dist = {}
        keep = set(g.nodes)
    if types:
        keep = {
            n for n in keep if g.nodes[n].get("type", "page") in types or n == focus
        }
    degree = {n: g.degree(n) for n in keep}
    dropped = 0
    if len(keep) > limit:
        ranked = sorted(keep, key=lambda n: (n != focus, -degree[n], n))
        dropped = len(keep) - limit
        keep = set(ranked[:limit])
    nodes = [
        _node(g, n) | {"degree": degree[n]} | ({"distance": dist[n]} if dist else {})
        for n in sorted(keep)
    ]
    seen: set[tuple[str, str, str]] = set()
    edges = []
    for u, v, d in sorted(g.edges(data=True), key=lambda e: (e[0], e[1], e[2]["kind"])):
        if u in keep and v in keep and (u, v, d["kind"]) not in seen:
            seen.add((u, v, d["kind"]))
            edges.append(
                {"source": u, "target": v, "kind": d["kind"]}
                | ({"role": d["role"]} if d.get("role") else {})
            )
    return {
        "nodes": nodes,
        "edges": edges,
        "types": dict(sorted(all_types.items())),
        "truncated": dropped,
    }


def _str(value: Any) -> str:
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip() if isinstance(value, str | int | float) else ""


def _owned(items: list[Any], keys: set[str]) -> list[Any]:
    """Open action items whose owner is one of ``keys`` (folded stem, title)."""
    return [i for i in items if not i.done and i.owner and fold(i.owner) in keys]


def visible_graph(vault: Any) -> nx.MultiDiGraph:
    """``build_graph`` without the pages the web UI does not show: those in
    a dot-folder (``wiki/.trash/``) or reached through a symlink."""
    g = build_graph(vault)
    hidden = []
    for n, d in g.nodes(data=True):
        path = d.get("path")
        if not path:
            continue
        rel = Path(path)
        if (
            any(part.startswith(".") for part in rel.parts)
            or (vault.root / rel).is_symlink()
        ):
            hidden.append(n)
    g.remove_nodes_from(hidden)
    return g


def person_node(g: nx.MultiDiGraph, entry: dict[str, Any]) -> str | None:
    """The graph node of a person page, or None when another page holds the
    same (folded) name: ``build_graph`` keeps one node per name."""
    key = fold(entry["stem"])
    return key if key in g and g.nodes[key].get("path") == entry["path"] else None


def find_node(g: nx.MultiDiGraph, name: str) -> str | None:
    """A node by id, else by title (both folded)."""
    key = fold(name)
    if key in g:
        return key
    return next(
        (n for n, d in g.nodes(data=True) if fold(str(d.get("title", ""))) == key),
        None,
    )


def _org(
    g: nx.MultiDiGraph, node: str | None, fm: dict[str, Any]
) -> dict[str, Any] | None:
    """The person's organisation: the graph's ``org`` edge, else the field's text."""
    if node is not None:
        for _, v, d in g.out_edges(node, data=True):
            if d["kind"] == "org":
                return _node(g, v)
    value = fm.get("org")
    if isinstance(value, list):
        value = value[0] if value else None
    name = _target(value)
    return {"id": None, "type": "org", "title": name, "path": None} if name else None


def _contact_fields(
    g: nx.MultiDiGraph, node: str | None, fm: dict[str, Any]
) -> dict[str, Any]:
    emails = fm.get("email")
    emails = emails if isinstance(emails, list) else [emails] if emails else []
    aliases = fm.get("aliases")
    aliases = aliases if isinstance(aliases, list) else [aliases] if aliases else []
    return {
        "role": _str(fm.get("role")) or None,
        "org": _org(g, node, fm),
        "emails": [_str(e) for e in emails if _str(e)],
        "aliases": [_str(a) for a in aliases if _str(a)],
        "tags": [_str(t) for t in (fm.get("tags") or []) if _str(t)]
        if isinstance(fm.get("tags"), list)
        else [],
    }


def network_router(state: Any) -> APIRouter:
    """``/graph`` and ``/people`` (mounted under ``/api``)."""
    r = APIRouter()

    @r.get("/graph")
    def graph(
        focus: str | None = None, depth: int = 1, types: str | None = None
    ) -> dict[str, Any]:
        if not 1 <= depth <= MAX_DEPTH:
            raise HTTPException(400, f"depth must be between 1 and {MAX_DEPTH}")
        g = visible_graph(state.vault)
        key = None
        if focus:
            key = find_node(g, focus)
            if key is None:
                raise HTTPException(404, f"nothing named {focus} in the graph")
        wanted = {t.strip() for t in types.split(",") if t.strip()} if types else None
        # Every node, for "find": the drawn ones may be a neighbourhood only.
        index = sorted(
            (
                {"id": n, "title": d.get("title", n), "type": d.get("type", "page")}
                for n, d in g.nodes(data=True)
            ),
            key=lambda x: (-g.degree(x["id"]), x["id"]),
        )[:MAX_INDEX]
        return graph_payload(g, key, depth, wanted) | {"focus": key, "index": index}

    def me() -> list[str]:
        from fathom.core.config import load_config

        try:
            return list(load_config(state.home).me)
        except Exception:  # noqa: BLE001 - a broken config must not hide People
            return []

    @r.get("/one-on-ones")
    def one_on_ones() -> dict[str, Any]:
        """The people met often, most met first."""
        from fathom.core.one_on_one import DAYS, MIN_MEETINGS, frequent

        who = me()
        return {
            "people": frequent(state.vault, who, date.today()),
            "knows_me": bool(who),
            "days": DAYS,
            "min_meetings": MIN_MEETINGS,
        }

    @r.get("/people/{stem}/one-on-one")
    def one_on_one(stem: str) -> dict[str, Any]:
        from fathom.core.one_on_one import build, markdown

        try:
            view = build(state.vault, stem, me(), date.today())
        except ValueError as e:
            raise HTTPException(404, str(e)) from None
        return view.to_json() | {"markdown": markdown(view)}

    @r.get("/people")
    def people() -> dict[str, Any]:
        vault = state.vault
        data = dashboard_data(vault, date.today())
        g = visible_graph(vault)
        items = scan_actions(vault)
        out = []
        for p in data["people"]:
            fm, _ = split_page(
                (vault.root / p["path"]).read_text(encoding="utf-8", errors="replace")
            )
            key = person_node(g, p)
            meetings = (
                {
                    u
                    for u, _, d in g.in_edges(key, data=True)
                    if d["kind"] in _MEETING_KINDS
                    and g.nodes[u].get("type") == "meeting"
                }
                if key is not None
                else set()
            )
            out.append(
                p
                | _contact_fields(g, key, fm)
                | {
                    "id": key,
                    "open_task_count": len(
                        _owned(items, {fold(p["stem"]), fold(p["title"])})
                    ),
                    "meeting_count": len(meetings),
                    "links": g.degree(key) if key is not None else 0,
                }
            )
        return {"people": out}

    @r.get("/people/{stem}")
    def person(stem: str) -> dict[str, Any]:
        vault = state.vault
        data = dashboard_data(vault, date.today())
        entry = next((p for p in data["people"] if fold(p["stem"]) == fold(stem)), None)
        if entry is None:
            raise HTTPException(404, f"no person page named {stem}")
        page = vault.root / entry["path"]
        text = page.read_text(encoding="utf-8", errors="replace")
        fm, _ = split_page(text)
        g = visible_graph(vault)
        key = person_node(g, entry)

        meetings: list[dict[str, Any]] = []
        mentioned: dict[str, dict[str, Any]] = {}
        related: dict[tuple[str, str], dict[str, Any]] = {}
        if key is not None:
            for u, _, d in g.in_edges(key, data=True):
                info = _node(g, u)
                if info["type"] == "meeting" and d["kind"] in _MEETING_KINDS:
                    if not any(m["id"] == u for m in meetings):
                        mfm, _ = (
                            split_page(
                                (vault.root / info["path"]).read_text(
                                    encoding="utf-8", errors="replace"
                                )
                            )
                            if info["path"]
                            else ({}, "")
                        )
                        meetings.append(info | {"date": _str(mfm.get("date")) or None})
                elif info["type"] not in ("initiative", "platform", "community"):
                    mentioned.setdefault(u, info | {"kind": d["kind"]})
            for _, v, d in g.out_edges(key, data=True):
                info = _node(g, v)
                if info["type"] in ("person", "org"):
                    related.setdefault((v, d["kind"]), info | {"kind": d["kind"]})
            for u, _, d in g.in_edges(key, data=True):
                info = _node(g, u)
                if info["type"] == "person" and d["kind"] in (
                    "works_with",
                    "reports_to",
                ):
                    # They report to this person: a direct report, not a manager.
                    kind = "direct_report" if d["kind"] == "reports_to" else d["kind"]
                    related.setdefault((u, kind), info | {"kind": kind})
        meetings.sort(key=lambda m: (m["date"] or "", m["title"]), reverse=True)
        shown = {m["id"] for m in meetings} | {n for n, _ in related}
        mentioned = {n: v for n, v in mentioned.items() if n not in shown}

        keys = {fold(entry["stem"]), fold(entry["title"])}
        tasks = [
            {
                "id": i.id,
                "text": i.text,
                "done": i.done,
                "due": i.due.isoformat() if i.due else None,
                "path": i.path,
            }
            for i in _owned(scan_actions(vault), keys)
        ]
        tasks.sort(key=lambda t: (t["due"] is None, t["due"] or "", t["id"]))
        return (
            entry
            | _contact_fields(g, key, fm)
            | {
                "id": key,
                "meetings": meetings[:MAX_RELATED],
                "meeting_count": len(meetings),
                "tasks": tasks,
                "related": sorted(
                    related.values(), key=lambda n: (fold(n["title"]), n["kind"])
                ),
                "mentioned_in": sorted(
                    mentioned.values(), key=lambda n: fold(n["title"])
                )[:MAX_RELATED],
            }
        )

    return r

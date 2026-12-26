"""Network graph of the vault: graph.json, standalone network.html, diagrams."""

from __future__ import annotations

import json
from pathlib import Path

import networkx as nx

from fathom.core.blocks import block_error, replace_block, strip_blocks
from fathom.core.status_pages import KINDS, kind_pages
from fathom.core.text import fold, link_name, split_page, wikilinks
from fathom.core.vault import Vault

RELATION_FIELDS = (
    "org",
    "reports_to",
    "works_with",
    "met_at",
    "initiatives",
    "platforms",
    "communities",
    "connects_to",
    "functional_design",
    "people",
    "attendees",
    "sources",
)
_SKIP_SOURCES = {"index", "log", "actions", "attention"}
MAX_DEPTH = 3


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _values(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def build_graph(vault: Vault) -> nx.MultiDiGraph:
    g = nx.MultiDiGraph()
    wiki = vault.root / "wiki"
    raw = vault.root / "raw"
    pages = sorted(wiki.rglob("*.md")) if wiki.is_dir() else []
    raw_files = sorted(raw.rglob("*.md")) if raw.is_dir() else []

    parsed: dict[str, tuple[dict, str]] = {}
    by_title: dict[str, str] = {}
    for p in pages:
        key = fold(p.stem)
        if key in parsed:
            continue
        fm, body = split_page(_read(p))
        parsed[key] = (fm, body)
        title = str(fm.get("title") or p.stem)
        g.add_node(
            key,
            type=str(fm.get("type") or "page"),
            title=title,
            path=p.relative_to(vault.root).as_posix(),
        )
        by_title.setdefault(fold(title), key)
    raw_paths: dict[str, Path] = {}
    for p in raw_files:
        raw_paths.setdefault(fold(p.stem), p)

    def resolve(target: str) -> str | None:
        key = fold(target.strip())
        if key in parsed:
            return key
        if key in raw_paths:
            if key not in g:
                p = raw_paths[key]
                g.add_node(
                    key,
                    type="raw",
                    title=p.stem,
                    path=p.relative_to(vault.root).as_posix(),
                )
            return key
        return by_title.get(key)

    def add_edge(src: str, dst: str, kind: str, **attrs) -> None:
        if dst == src:
            return
        if any(d["kind"] == kind for d in (g.get_edge_data(src, dst) or {}).values()):
            return
        g.add_edge(src, dst, kind=kind, **attrs)

    def add(src: str, target: str, kind: str, **attrs) -> None:
        dst = resolve(target)
        if dst is not None:
            add_edge(src, dst, kind, **attrs)

    tech_pages: dict[str, str] = {}
    for key, (fm, _) in parsed.items():
        if str(fm.get("type") or "") in ("technology", "concept"):
            tech_pages.setdefault(key, key)
            tech_pages.setdefault(fold(str(fm.get("title") or key)), key)

    def add_virtual(src: str, node: str, ntype: str, title: str, kind: str) -> None:
        if node not in g:
            g.add_node(node, type=ntype, title=title)
        add_edge(src, node, kind)

    def structured(key: str, ptype: str, fm: dict) -> None:
        if ptype == "platform":
            for entry in _values(fm.get("team")):
                if isinstance(entry, dict):
                    person, role = entry.get("person"), entry.get("role")
                else:
                    person, role = entry, ""
                if isinstance(person, str | int | float) and str(person).strip():
                    add(key, link_name(person), "team", role=str(role or ""))
            for v in _values(fm.get("technologies")):
                if not isinstance(v, str | int | float) or not str(v).strip():
                    continue
                name = str(v).strip()
                if fold(name) in tech_pages:
                    add_edge(key, tech_pages[fold(name)], "uses")
                else:
                    add_virtual(key, f"tech:{fold(name)}", "technology", name, "uses")
            for v in _values(fm.get("repositories")):
                if isinstance(v, str | int | float) and str(v).strip():
                    name = str(v).strip()
                    add_virtual(key, f"repo:{fold(name)}", "repository", name, "repo")
        elif ptype == "community":
            people = [(h, "host") for h in _values(fm.get("host"))]
            for entry in _values(fm.get("members")):
                if isinstance(entry, dict):
                    people.append((entry.get("person"), entry.get("role")))  # pyright: ignore[reportArgumentType] (frontmatter values; empty ones skipped later)
                else:
                    people.append((entry, ""))
            for person, role in people:
                if isinstance(person, str | int | float) and str(person).strip():
                    add(key, link_name(person), "member", role=str(role or ""))
        elif ptype == "initiative":
            for entry in _values(fm.get("platforms")):
                if isinstance(entry, dict):
                    plat, contacts = entry.get("platform"), entry.get("contacts")
                else:
                    plat, contacts = entry, None
                if isinstance(plat, str | int | float) and str(plat).strip():
                    add(key, link_name(plat), "scope")
                for c in _values(contacts):
                    if isinstance(c, str | int | float) and str(c).strip():
                        add(key, link_name(c), "contact")

    for key, (fm, body) in parsed.items():
        if key in _SKIP_SOURCES:
            continue
        for target in wikilinks(strip_blocks(body)):
            add(key, target, "links")
        ptype = str(fm.get("type") or "")
        if ptype == "theme":  # a theme's pages are listed in its block (F-030)
            for target in wikilinks(body):
                add(key, target, "theme")
        structured(key, ptype, fm)
        for fld in RELATION_FIELDS:
            if fld == "platforms" and ptype == "initiative":
                continue
            for v in _values(fm.get(fld)):
                if isinstance(v, str | int | float) and str(v).strip():
                    add(key, link_name(v), fld)
    return g


def _payload(g: nx.MultiDiGraph) -> dict:
    nodes = sorted(
        (
            {
                "id": n,
                "type": d.get("type", "page"),
                "title": d.get("title", n),
                "path": d.get("path", ""),
            }
            for n, d in g.nodes(data=True)
        ),
        key=lambda x: x["id"],
    )
    edges = sorted(
        (
            {"source": u, "target": v, "kind": d["kind"]}
            | ({"role": d["role"]} if d.get("role") else {})
            for u, v, d in g.edges(data=True)
        ),
        key=lambda x: (x["source"], x["target"], x["kind"]),
    )
    return {"nodes": nodes, "edges": edges}


_HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Fathom network</title>
<style>
body{margin:0;font:13px system-ui,sans-serif;background:#fafafa}
#bar{padding:8px}svg{width:100vw;height:calc(100vh - 44px)}
line{stroke:#bbb}text{font-size:10px;fill:#333;pointer-events:none}
</style></head><body>
<div id="bar">Focus: <select id="proj"><option value="">(all)</option></select></div>
<svg id="svg"></svg>
<script>
const DATA = __DATA__;
const COLORS = {person:"#e4572e",initiative:"#2e86ab",platform:"#1b998b",community:"#8e5ea2",technology:"#c9a227",repository:"#555",meeting:"#76b041",decision:"#f2a541",raw:"#999",page:"#7b6cf6"};
const svg = document.getElementById("svg"), sel = document.getElementById("proj");
const NS = svg.namespaceURI;
DATA.nodes.filter(n => ["initiative", "platform", "community"].includes(n.type)).forEach(n => {
  const o = document.createElement("option"); o.value = n.id; o.textContent = n.title; sel.appendChild(o);
});
function mk(tag, attrs) {
  const e = document.createElementNS(NS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  return e;
}
function draw() {
  svg.textContent = "";
  const W = svg.clientWidth || 800, H = svg.clientHeight || 600;
  let keep = null;
  if (sel.value) {
    keep = new Set([sel.value]);
    DATA.edges.forEach(e => {
      if (e.source === sel.value) keep.add(e.target);
      if (e.target === sel.value) keep.add(e.source);
    });
  }
  const nodes = DATA.nodes.filter(n => !keep || keep.has(n.id)).map((n, i, a) => ({
    ...n, x: W / 2 + 150 * Math.cos(6.283 * i / a.length), y: H / 2 + 150 * Math.sin(6.283 * i / a.length), vx: 0, vy: 0
  }));
  const idx = new Map(nodes.map(n => [n.id, n]));
  const edges = DATA.edges.filter(e => idx.has(e.source) && idx.has(e.target));
  for (let t = 0; t < 300; t++) {
    for (const a of nodes) for (const b of nodes) if (a !== b) {
      const dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy + 0.01;
      a.vx += 800 * dx / d2; a.vy += 800 * dy / d2;
    }
    for (const e of edges) {
      const a = idx.get(e.source), b = idx.get(e.target);
      const dx = b.x - a.x, dy = b.y - a.y, k = 0.02;
      a.vx += dx * k; a.vy += dy * k; b.vx -= dx * k; b.vy -= dy * k;
    }
    for (const n of nodes) {
      n.vx += (W / 2 - n.x) * 0.002; n.vy += (H / 2 - n.y) * 0.002;
      n.x += n.vx * 0.5; n.y += n.vy * 0.5; n.vx *= 0.6; n.vy *= 0.6;
    }
  }
  for (const e of edges) {
    const a = idx.get(e.source), b = idx.get(e.target);
    svg.appendChild(mk("line", {x1: a.x, y1: a.y, x2: b.x, y2: b.y}));
  }
  for (const n of nodes) {
    const c = mk("circle", {cx: n.x, cy: n.y, r: 6, fill: COLORS[n.type] || COLORS.page});
    const tip = mk("title", {}); tip.textContent = n.title; c.appendChild(tip);
    svg.appendChild(c);
    const t = mk("text", {x: n.x + 8, y: n.y + 3}); t.textContent = n.title; svg.appendChild(t);
  }
}
sel.onchange = draw; draw();
</script></body></html>
"""


def _html(payload: dict) -> str:
    data = json.dumps(payload, indent=2, ensure_ascii=False)
    data = data.replace("</", "<\\/")
    return _HTML.replace("__DATA__", data)


def _write_if_changed(path: Path, text: str) -> bool:
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return True


def write_graph(vault: Vault, g: nx.MultiDiGraph) -> list[Path]:
    payload = _payload(g)
    out = vault.root / "graph"
    files = {
        out / "graph.json": json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        out / "network.html": _html(payload),
    }
    return [p for p, text in files.items() if _write_if_changed(p, text)]


def _ego(g: nx.MultiDiGraph, start: str, depth: int) -> dict[str, int]:
    """Undirected BFS distances from ``start`` (``{}`` when it is not a node)."""
    if start not in g:
        return {}
    depth = max(0, min(depth, MAX_DEPTH))
    dist = {start: 0}
    frontier = [start]
    for level in range(1, depth + 1):
        nxt = []
        for n in frontier:
            for m in [*g.successors(n), *g.predecessors(n)]:
                if m not in dist:
                    dist[m] = level
                    nxt.append(m)
        frontier = nxt
    return dist


def _label(text: str) -> str:
    return " ".join(text.split()).replace('"', "#quot;")


def status_mermaid(
    g: nx.MultiDiGraph, stem: str, depth: int = 1, limit: int = 25
) -> str:
    centre = fold(stem)
    dist = {
        n: d
        for n, d in _ego(g, centre, depth).items()
        if n == centre or g.nodes[n].get("type") != "repository"
    }
    more = 0
    if len(dist) > limit:
        rest = sorted((d, n) for n, d in dist.items() if n != centre)
        keep = {centre, *(n for _, n in rest[: max(0, limit - 1)])}
        more = len(dist) - len(keep)
        dist = {n: d for n, d in dist.items() if n in keep}
    ids = {n: f"n{i}" for i, n in enumerate(sorted(dist))}
    lines = ["```mermaid", "graph LR"]
    for n, nid in ids.items():
        lines.append(f'    {nid}["{_label(str(g.nodes[n].get("title", n)))}"]')
    if more:
        lines.append(f'    n{len(ids)}["+{more} more"]')
    seen = set()
    for u, v, d in sorted(
        g.edges(data=True),
        key=lambda e: (e[0], e[1], e[2]["kind"], e[2].get("role", "")),
    ):
        if u in ids and v in ids and (u, v, d["kind"]) not in seen:
            seen.add((u, v, d["kind"]))
            if d["kind"] == "links":
                arrow = "-->"
            elif d["kind"] in ("team", "member") and d.get("role"):
                label = f"{d['kind']}: " + d["role"].replace("|", "/")
                arrow = f"-->|{_label(label)}|"
            else:
                arrow = f"-->|{d['kind']}|"
            lines.append(f"    {ids[u]} {arrow} {ids[v]}")
    lines.append("```")
    return "\n".join(lines)


def update_status_diagrams(vault: Vault, g: nx.MultiDiGraph) -> list[Path]:
    """Regenerate the ``graph`` block of every initiative, platform and
    community page.

    A page with malformed markers on any of its blocks is left untouched (the
    refresh reports it).
    """
    changed: list[Path] = []
    for kind in KINDS.values():
        names = [n for n, _ in kind.blocks]
        for page in kind_pages(vault, kind):
            text = _read(page)
            if any(block_error(text, n) for n in names):
                continue
            new = replace_block(
                text,
                "graph",
                status_mermaid(g, page.stem),
                heading="## Network diagram",
            )
            if new != text:
                page.write_text(new, encoding="utf-8")
                changed.append(page)
    return changed


def neighbors(
    g: nx.MultiDiGraph, node: str, depth: int = 1
) -> list[tuple[str, str, str]]:
    """``(node id, type, kind)`` for everything within ``depth`` of ``node``."""
    start = fold(node)
    dist = _ego(g, start, depth)
    out = []
    for n in sorted(dist, key=lambda x: (dist[x], x)):
        if n == start:
            continue
        kind = ""
        for m in dist:
            if dist[m] == dist[n] - 1:
                for u, v in ((m, n), (n, m)):
                    data = g.get_edge_data(u, v)
                    if data and not kind:
                        best = min(
                            data.values(),
                            key=lambda d: (
                                not (d["kind"] in ("team", "member") and d.get("role")),
                                d["kind"],
                            ),
                        )
                        kind = best["kind"]
                        if kind in ("team", "member") and best.get("role"):
                            kind = f"{kind} ({best['role']})"
        out.append((n, str(g.nodes[n].get("type", "page")), kind))
    return out

"""Graph- and time-aware ranking of search results (F-031). No model is called.

Search (hybrid or keyword) finds pages that match the words. This step ranks
them again with two signals the words cannot see:

- **The graph** (HippoRAG): the hits seed a personalized PageRank over the
  wiki's page graph (``graph/graph.json``, or built from the pages when it is
  missing), with each hit weighted by its search score. A page that the other
  good hits link to rises; a page that matched one word in passing sinks.
  Pages that did not match but sit at the centre of the hits are added after
  them (at most ``EXPAND``, and never when a filter was given), so a question
  about a project also finds its platform page.
- **Time:** a page's last date (``updated``, ``status_date``, ``date`` and so on)
  gives a small bonus that halves every ``recency_half_life_days``. ``recent``
  makes that bonus strong, for "what is the latest on ...". ``until`` keeps only
  pages dated on or before a day (``since`` already keeps those on or after).

The score is ``(1 - graph_weight) * search + graph_weight * graph``, each scaled
to 0..1 over the candidates, times ``1 + recency_weight * freshness``.
``graph_weight: 0`` and ``recency_weight: 0`` in ``search:`` turn either off.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, replace
from datetime import date
from pathlib import PurePosixPath

import networkx as nx

from fathom.core.health import last_date
from fathom.core.search.keyword import PageHit, page_date
from fathom.core.text import fold, split_page
from fathom.core.vault import Vault

log = logging.getLogger(__name__)

EXPAND = 3  # graph pages added after the hits
ARCHIVED = 0.5  # an archived page (F-032) keeps half its score
FLOOR = 0.1  # the weakest match, still above pages added through links
SEEDS = 10  # hits that seed the walk
RECENT_WEIGHT = 1.0  # the recency weight when ``recent`` is asked for
ALPHA = 0.85
# Catalogue and view pages link to everything; they would carry every walk.
_HUBS = {"index", "log", "overview", "actions", "inbox", "attention"}


@dataclass(frozen=True)
class RankCfg:
    graph_weight: float = 0.3
    recency_weight: float = 0.1
    half_life_days: int = 90


DEFAULT = RankCfg()


def rank_cfg(cfg: object) -> RankCfg:
    """The ranking settings from ``search:`` in ``config.yaml``."""
    s = getattr(cfg, "search", None)
    if s is None:
        return DEFAULT
    return RankCfg(
        graph_weight=float(getattr(s, "graph_weight", DEFAULT.graph_weight)),
        recency_weight=float(getattr(s, "recency_weight", DEFAULT.recency_weight)),
        half_life_days=int(
            getattr(s, "recency_half_life_days", DEFAULT.half_life_days)
        ),
    )


# -- the graph -----------------------------------------------------------------


def _graph(vault: Vault) -> tuple[nx.Graph, dict[str, dict]]:
    """The page graph, undirected and weighted; and its nodes by id."""
    data: dict | None = None
    path = vault.root / "graph" / "graph.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict) or "nodes" not in data:
        from fathom.core.graph import _payload, build_graph

        data = _payload(build_graph(vault))
    nodes = {
        str(n["id"]): n
        for n in data.get("nodes", [])
        if isinstance(n, dict) and "id" in n and str(n["id"]) not in _HUBS
    }
    g = nx.Graph()
    g.add_nodes_from(sorted(nodes))
    for e in data.get("edges", []):
        a, b = str(e.get("source")), str(e.get("target"))
        if a in nodes and b in nodes and a != b:
            w = g[a][b]["weight"] + 1 if g.has_edge(a, b) else 1
            g.add_edge(a, b, weight=w)
    return g, nodes


def _pagerank(
    g: nx.Graph, seeds: dict[str, float], iters: int = 50, tol: float = 1e-8
) -> dict[str, float]:
    """Personalized PageRank by power iteration (pure Python: no numpy)."""
    total = sum(seeds.values())
    p = {n: w / total for n, w in seeds.items()}
    strength = {n: sum(d["weight"] for _, _, d in g.edges(n, data=True)) for n in g}
    r = dict(p)
    for _ in range(iters):
        nxt = {n: (1 - ALPHA) * p.get(n, 0.0) for n in g}
        dangling = 0.0
        for n, v in r.items():
            if not v:
                continue
            if strength[n] == 0:
                dangling += v
                continue
            for _, m, d in g.edges(n, data=True):
                nxt[m] += ALPHA * v * d["weight"] / strength[n]
        if dangling:
            for n, w in p.items():
                nxt[n] += ALPHA * dangling * w
        diff = sum(abs(nxt[n] - r.get(n, 0.0)) for n in g)
        r = nxt
        if diff < tol:
            break
    return r


def graph_scores(g: nx.Graph, seeds: dict[str, float]) -> dict[str, float]:
    """Personalized PageRank from ``seeds`` (node -> weight), scaled to 0..1."""
    seeds = {n: w for n, w in seeds.items() if n in g and w > 0}
    if not seeds or g.number_of_edges() == 0:
        return {}
    # only the part of the graph the seeds can reach
    reach: set[str] = set()
    for s in seeds:
        reach |= nx.node_connected_component(g, s)
    pr = _pagerank(g.subgraph(reach), seeds)
    if not pr:
        return {}
    top = max(pr.values()) or 1.0
    return {n: v / top for n, v in pr.items()}


# -- time ----------------------------------------------------------------------


def _meta(vault: Vault, rel: str) -> tuple[date | None, bool]:
    """A page's last date and whether it is archived (F-032)."""
    try:
        fm = split_page(
            (vault.root / rel).read_text(encoding="utf-8", errors="replace")
        )[0]
    except OSError:
        return None, False
    return _fm_day(fm), bool(fm.get("archived"))


def _fm_day(fm: dict) -> date | None:
    d = last_date(fm)
    if d is None:
        raw = page_date(fm)[:10]
        try:
            d = date.fromisoformat(raw) if raw else None
        except ValueError:
            d = None
    return d


def freshness(day: date | None, today: date, half_life: int) -> float:
    """1 for today, 0.5 after ``half_life`` days, 0 with no date."""
    if day is None or half_life <= 0:
        return 0.0
    age = max(0, (today - day).days)
    return 0.5 ** (age / half_life)


# -- ranking -------------------------------------------------------------------


def rerank(
    vault: Vault,
    hits: list[PageHit],
    limit: int,
    *,
    cfg: RankCfg = DEFAULT,
    until: str | None = None,
    recent: bool = False,
    expand: bool = True,
    today: date | None = None,
    graph: tuple[nx.Graph, dict[str, dict]] | None = None,
) -> list[PageHit]:
    """``hits`` (best first, any number) ranked again; the best ``limit``."""
    today = today or date.today()
    want_until = str(until)[:10] if until else None
    metas: dict[str, tuple[date | None, bool]] = {}

    def meta(rel: str) -> tuple[date | None, bool]:
        if rel not in metas:
            metas[rel] = _meta(vault, rel)
        return metas[rel]

    def day_of(rel: str) -> date | None:
        return meta(rel)[0]

    if want_until:
        hits = [
            h
            for h in hits
            if (d := day_of(h.path)) is not None and d.isoformat() <= want_until
        ]
    if not hits:
        return []
    rw = RECENT_WEIGHT if recent else max(0.0, cfg.recency_weight)
    gw = min(1.0, max(0.0, cfg.graph_weight))
    base = _spread(hits)
    by_key = {fold(PurePosixPath(h.path).stem): h for h in hits}
    near: dict[str, float] = {}
    nodes: dict[str, dict] = {}
    if gw > 0:
        try:
            g, nodes = graph if graph is not None else _graph(vault)
            seeds = {k: base[h.path] for k, h in list(by_key.items())[:SEEDS]}
            near = graph_scores(g, seeds)
        except Exception as e:  # noqa: BLE001 - ranking must never break search
            log.warning("graph ranking skipped: %s", e)
            near, gw = {}, 0.0
    candidates = list(hits)
    if gw > 0 and expand and near:
        added = 0
        for key, score in sorted(near.items(), key=lambda kv: (-kv[1], kv[0])):
            if added >= EXPAND or score <= 0:
                break
            if key in by_key:
                continue
            node = nodes.get(key) or {}
            rel = str(node.get("path") or "")
            if not (rel.startswith("wiki/") and rel.endswith(".md")):
                continue
            if not (vault.root / rel).is_file() or meta(rel)[1]:
                continue  # an archived page is never added through links
            if want_until and (
                (d := day_of(rel)) is None or d.isoformat() > want_until
            ):
                continue
            via = _via(g, key, by_key)
            candidates.append(
                PageHit(
                    path=rel,
                    stem=PurePosixPath(rel).stem,
                    type=str(node.get("type") or "page"),
                    title=str(node.get("title") or PurePosixPath(rel).stem),
                    snippet=f"linked to {via}" if via else "linked to the results",
                    score=0.0,
                )
            )
            base[rel] = 0.0
            added += 1
    out = []
    for h in candidates:
        key = fold(PurePosixPath(h.path).stem)
        score = (1 - gw) * base[h.path] + gw * near.get(key, 0.0)
        if rw > 0:
            score *= 1 + rw * freshness(day_of(h.path), today, cfg.half_life_days)
        if meta(h.path)[1]:
            score *= ARCHIVED
        out.append(replace(h, score=round(score, 6)))
    found = {h.path for h in hits}
    # Pages added through links come after every page that matched.
    out.sort(key=lambda h: (h.path not in found, -h.score, h.path))
    return out[:limit]


def _spread(hits: list[PageHit]) -> dict[str, float]:
    """Match scores on a 0.1..1 scale, best = 1. Fused (RRF) scores sit
    close together, so dividing by the best would make every hit look
    equal and let the graph decide alone; spreading them keeps the order
    of the match the main signal."""
    lo = min(h.score for h in hits)
    hi = max(h.score for h in hits)
    if hi <= lo:
        return {h.path: 1.0 for h in hits}
    return {h.path: FLOOR + (1 - FLOOR) * (h.score - lo) / (hi - lo) for h in hits}


def _via(g: nx.Graph, key: str, hits: dict[str, PageHit]) -> str:
    """The best hit next to ``key``, as ``[[stem]]``."""
    best = [n for n in g.neighbors(key) if n in hits][:1] if key in g else []
    return f"[[{hits[best[0]].stem}]]" if best else ""


def ranked_keyword_search(
    vault: Vault,
    query: str,
    limit: int,
    *,
    cfg: RankCfg = DEFAULT,
    until: str | None = None,
    recent: bool = False,
    **filters: str | None,
) -> list[PageHit]:
    """Keyword search (no index) ranked by the graph and by time, as
    ``Indexer.search`` does when it falls back to keywords."""
    from fathom.core.search.keyword import keyword_search

    found = keyword_search(vault, query, 50, **filters)
    limit = max(1, min(50, int(limit)))
    return rerank(
        vault,
        found,
        limit,
        cfg=cfg,
        until=until,
        recent=recent,
        expand=not any(filters.values()),
    )


__all__ = [
    "DEFAULT",
    "RankCfg",
    "freshness",
    "graph_scores",
    "rank_cfg",
    "ranked_keyword_search",
    "rerank",
]

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Themes } from "../components/Themes";
import { api, type GraphData, type GraphEdge, type GraphNode } from "../api";
import { lower, useNames, type Names } from "../naming";

// The vault's network: people, initiatives, platforms, communities, meetings, technologies
// and pages, and how they link. Built from the pages as they are now.

type Placed = GraphNode & { x: number; y: number };

const W = 1000;
const H = 680;

// What each node type is called on screen, in the chosen naming style.
function typeLabel(t: string, n: Names): string {
  const fixed: Record<string, string> = {
    person: n.people,
    initiative: n.initiatives,
    platform: n.platforms,
    community: n.communities,
    meeting: n.meetings,
    technology: "Technologies",
    repository: "Repositories",
    concept: "Concepts",
    org: "Organisations",
    decision: "Decisions",
    source: "Sources",
    raw: "Raw sources",
    theme: "Themes",
    page: "Other pages",
  };
  return fixed[t] ?? t.charAt(0).toUpperCase() + t.slice(1).replace(/-/g, " ");
}

const KNOWN = new Set([
  "person", "initiative", "platform", "community", "meeting", "technology", "repository", "concept", "org",
  "decision",
]);
const typeClass = (t: string) => (KNOWN.has(t) ? t : "other");

// A stable start position from the id, so the same vault lays out the same way.
function seed(id: string): [number, number] {
  let h = 2166136261;
  for (let i = 0; i < id.length; i++) h = Math.imul(h ^ id.charCodeAt(i), 16777619);
  const a = ((h >>> 0) % 3600) / 3600;
  const r = 0.25 + (((h >>> 12) % 1000) / 1000) * 0.2;
  return [W / 2 + Math.cos(a * 6.2832) * r * W, H / 2 + Math.sin(a * 6.2832) * r * H];
}

// A plain force layout: nodes push apart, links pull together, a weak pull to
// the middle keeps islands on screen. The focus, when there is one, is pinned.
function layout(nodes: GraphNode[], edges: GraphEdge[], focus: string | null): Placed[] {
  const pts = nodes.map((n) => {
    const [x, y] = n.id === focus ? [W / 2, H / 2] : seed(n.id);
    return { ...n, x, y, vx: 0, vy: 0 };
  });
  const idx = new Map(pts.map((p, i) => [p.id, i]));
  const links = edges
    .map((e) => [idx.get(e.source), idx.get(e.target)] as const)
    .filter((l): l is readonly [number, number] => l[0] !== undefined && l[1] !== undefined);
  const n = pts.length;
  const steps = n > 250 ? 140 : 260;
  const repel = n > 150 ? 1400 : 2400;
  for (let t = 0; t < steps; t++) {
    const cool = 1 - t / steps;
    for (let i = 0; i < n; i++) {
      const a = pts[i];
      for (let j = i + 1; j < n; j++) {
        const b = pts[j];
        let dx = a.x - b.x;
        let dy = a.y - b.y;
        let d2 = dx * dx + dy * dy;
        if (d2 < 0.01) {
          dx = 0.1;
          dy = 0.1;
          d2 = 0.02;
        }
        if (d2 > 160_000) continue;
        const f = repel / d2;
        a.vx += dx * f * 0.05;
        a.vy += dy * f * 0.05;
        b.vx -= dx * f * 0.05;
        b.vy -= dy * f * 0.05;
      }
    }
    for (const [i, j] of links) {
      const a = pts[i];
      const b = pts[j];
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const d = Math.sqrt(dx * dx + dy * dy) || 1;
      const f = ((d - 70) / d) * 0.04;
      a.vx += dx * f;
      a.vy += dy * f;
      b.vx -= dx * f;
      b.vy -= dy * f;
    }
    for (const p of pts) {
      p.vx += (W / 2 - p.x) * 0.004;
      p.vy += (H / 2 - p.y) * 0.004;
      const sp = Math.min(Math.hypot(p.vx, p.vy), 30 * cool + 2);
      const k = sp / (Math.hypot(p.vx, p.vy) || 1);
      if (p.id !== focus) {
        p.x += p.vx * k;
        p.y += p.vy * k;
      }
      p.vx *= 0.55;
      p.vy *= 0.55;
    }
  }
  // Fit the drawing to the frame (labels need room on the right), up to 2.5x.
  if (n > 1) {
    // Fit to where most nodes are (a far-flung straggler is pulled to the edge).
    const xs = pts.map((p) => p.x).sort((a, b) => a - b);
    const ys = pts.map((p) => p.y).sort((a, b) => a - b);
    const q = (a: number[], f: number) => a[Math.min(a.length - 1, Math.max(0, Math.round(f * (a.length - 1))))];
    const cut = n > 20 ? 0.03 : 0;
    const [x0, x1, y0, y1] = [q(xs, cut), q(xs, 1 - cut), q(ys, cut), q(ys, 1 - cut)];
    const k = Math.min(2.5, (W - 200) / (x1 - x0 || 1), (H - 80) / (y1 - y0 || 1));
    const cx = (x0 + x1) / 2;
    const cy = (y0 + y1) / 2;
    for (const p of pts) {
      p.x = Math.min(W - 150, Math.max(20, W / 2 - 50 + (p.x - cx) * k));
      p.y = Math.min(H - 20, Math.max(20, H / 2 + (p.y - cy) * k));
    }
  }
  return pts.map(({ vx: _vx, vy: _vy, ...p }) => p);
}

function radius(n: GraphNode): number {
  return 4 + Math.min(10, Math.sqrt(n.degree) * 1.6);
}

export function Graph({
  onOpenPage,
  initialFocus,
  visit,
}: {
  onOpenPage: (path: string) => void;
  initialFocus: string | null;
  visit: number;
}) {
  const names = useNames();
  const [focus, setFocus] = useState<string | null>(initialFocus);
  const [depth, setDepth] = useState(1);
  // theme pages link to every page of their theme: off until asked for (F-030)
  const [hidden, setHidden] = useState<Set<string>>(new Set(["theme"]));
  const [data, setData] = useState<GraphData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(initialFocus);
  const [hover, setHover] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [view, setView] = useState({ x: 0, y: 0, k: 1 });
  const drag = useRef<{ x: number; y: number; vx: number; vy: number } | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);

  useEffect(() => {
    setFocus(initialFocus);
    setSelected(initialFocus);
  }, [initialFocus, visit]);

  const latest = useRef(0); // only the newest request may set the data
  const load = useCallback(async () => {
    const qs = new URLSearchParams();
    if (focus) {
      qs.set("focus", focus);
      qs.set("depth", String(depth));
    }
    const ticket = ++latest.current;
    try {
      const d = await api<GraphData>(`/graph?${qs}`);
      if (ticket !== latest.current) return;
      setData(d);
      setError(null);
      setView({ x: 0, y: 0, k: 1 });
    } catch (e) {
      if (ticket === latest.current) setError((e as Error).message);
    }
  }, [focus, depth]);

  useEffect(() => {
    load();
  }, [load]);

  const shown = useMemo(() => {
    if (!data) return { nodes: [] as GraphNode[], edges: [] as GraphEdge[], unlinked: 0 };
    const typed = data.nodes.filter((n) => !hidden.has(n.type) || n.id === data.focus);
    const ids = new Set(typed.map((n) => n.id));
    const edges = data.edges.filter((e) => ids.has(e.source) && ids.has(e.target));
    // Pages with no link to anything shown would only float at the edges.
    const linked = new Set(edges.flatMap((e) => [e.source, e.target]));
    const nodes = typed.filter((n) => linked.has(n.id) || n.id === data.focus);
    return { nodes, edges, unlinked: typed.length - nodes.length };
  }, [data, hidden]);

  const placed = useMemo(
    () => layout(shown.nodes, shown.edges, data?.focus ?? null),
    [shown, data?.focus],
  );
  const byId = useMemo(() => new Map(placed.map((p) => [p.id, p])), [placed]);

  const near = useMemo(() => {
    const at = hover ?? selected;
    if (!at) return null;
    const s = new Set([at]);
    for (const e of shown.edges) {
      if (e.source === at) s.add(e.target);
      if (e.target === at) s.add(e.source);
    }
    return s;
  }, [hover, selected, shown.edges]);

  const labelled = useMemo(() => {
    if (placed.length <= 60) return new Set(placed.map((p) => p.id));
    const top = [...placed].sort((a, b) => b.degree - a.degree).slice(0, 25);
    return new Set(top.map((p) => p.id));
  }, [placed]);

  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q || !data) return [];
    return data.index.filter((n) => n.title.toLowerCase().includes(q)).slice(0, 8);
  }, [query, data]);

  const sel = selected ? byId.get(selected) ?? data?.nodes.find((n) => n.id === selected) : undefined;
  // One row per neighbour, with every way the two are linked.
  const selEdges = useMemo(() => {
    if (!selected) return [];
    const rows = new Map<string, { other: Placed; kinds: string[] }>();
    for (const e of shown.edges) {
      if (e.source !== selected && e.target !== selected) continue;
      const out = e.source === selected;
      const other = byId.get(out ? e.target : e.source);
      if (!other) continue;
      const kind = (e.kind === "links" ? "link" : e.kind.replace(/_/g, " ")) + (e.role ? `: ${e.role}` : "");
      const label = out ? kind : `${kind} (from it)`;
      const row = rows.get(other.id) ?? { other, kinds: [] };
      if (!row.kinds.includes(label)) row.kinds.push(label);
      rows.set(other.id, row);
    }
    return [...rows.values()].sort((a, b) => a.other.title.localeCompare(b.other.title));
  }, [selected, shown.edges, byId]);

  const toPoint = (ev: { clientX: number; clientY: number }) => {
    const r = svgRef.current!.getBoundingClientRect();
    return { x: ((ev.clientX - r.left) / r.width) * W, y: ((ev.clientY - r.top) / r.height) * H };
  };
  // Zoom on the wheel. A native listener, since React's wheel listeners are
  // passive and could not stop the pane from scrolling at the same time.
  const hasGraph = !!data && shown.nodes.length > 0;
  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const onWheel = (ev: WheelEvent) => {
      ev.preventDefault();
      const p = toPoint(ev);
      setView((v) => {
        const k = Math.min(4, Math.max(0.3, v.k * (ev.deltaY < 0 ? 1.15 : 1 / 1.15)));
        return { k, x: p.x - ((p.x - v.x) * k) / v.k, y: p.y - ((p.y - v.y) * k) / v.k };
      });
    };
    svg.addEventListener("wheel", onWheel, { passive: false });
    return () => svg.removeEventListener("wheel", onWheel);
  }, [hasGraph]);

  const types = data ? Object.keys(data.types).filter((t) => data.nodes.some((n) => n.type === t)) : [];
  const focusNode = data?.focus ? data.nodes.find((n) => n.id === data.focus) : undefined;

  return (
    <div className="graph-screen">
      <div className="graph-main">
        <div className="row toolbar graph-bar">
          <h2>{names.graph}</h2>
          <span className="muted small">
            {data ? `${shown.nodes.length} pages · ${shown.edges.length} links` : ""}
            {data && shown.unlinked > 0 && ` · ${shown.unlinked} with no links not shown`}
            {data && data.truncated > 0 && ` · ${data.truncated} less connected left out`}
          </span>
          <span className="spacer" />
          <div className="graph-find">
            <input
              className="filter"
              placeholder="Find and focus…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              aria-label="Find a page to focus on"
            />
            {matches.length > 0 && (
              <ul className="graph-matches">
                {matches.map((m) => (
                  <li key={m.id}>
                    <button
                      onClick={() => {
                        setFocus(m.id);
                        setSelected(m.id);
                        setQuery("");
                      }}
                    >
                      <i className={`gdot ${typeClass(m.type)}`} /> {m.title}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
        <div className="row graph-bar">
          <div className="chips">
            {types.map((t) => (
              <button
                key={t}
                className={hidden.has(t) ? "chip" : "chip on"}
                aria-pressed={!hidden.has(t)}
                onClick={() => {
                  const next = new Set(hidden);
                  if (next.has(t)) next.delete(t);
                  else next.add(t);
                  setHidden(next);
                }}
              >
                <i className={`gdot ${typeClass(t)}`} /> {typeLabel(t, names)}
              </button>
            ))}
          </div>
          <span className="spacer" />
          {focusNode && (
            <span className="graph-focus">
              Around <b>{focusNode.title}</b>
              <select value={depth} onChange={(e) => setDepth(Number(e.target.value))} aria-label="How far">
                <option value={1}>1 step</option>
                <option value={2}>2 steps</option>
                <option value={3}>3 steps</option>
              </select>
              <button onClick={() => setFocus(null)}>Show everything</button>
            </span>
          )}
        </div>
        {error && <div className="error">{error}</div>}
        {!data && !error && <div className="muted">Loading…</div>}
        {data && shown.nodes.length === 0 && <div className="empty">Nothing to show. Pages appear here once they link to each other.</div>}
        {data && shown.nodes.length > 0 && (
          <svg
            ref={svgRef}
            className="graph-canvas"
            viewBox={`0 0 ${W} ${H}`}
            onPointerDown={(ev) => {
              if ((ev.target as Element).closest(".gnode")) return;
              const p = toPoint(ev);
              drag.current = { x: p.x, y: p.y, vx: view.x, vy: view.y };
              (ev.currentTarget as Element).setPointerCapture(ev.pointerId);
            }}
            onPointerMove={(ev) => {
              if (!drag.current) return;
              const p = toPoint(ev);
              setView({ ...view, x: drag.current.vx + p.x - drag.current.x, y: drag.current.vy + p.y - drag.current.y });
            }}
            onPointerUp={() => (drag.current = null)}
            role="img"
            aria-label={`${names.graph}: ${shown.nodes.length} pages and ${shown.edges.length} links`}
          >
            <g transform={`translate(${view.x} ${view.y}) scale(${view.k})`}>
              {shown.edges.map((e, i) => {
                const a = byId.get(e.source)!;
                const b = byId.get(e.target)!;
                const on = near && near.has(e.source) && near.has(e.target) && (e.source === (hover ?? selected) || e.target === (hover ?? selected));
                return (
                  <line
                    key={i}
                    x1={a.x}
                    y1={a.y}
                    x2={b.x}
                    y2={b.y}
                    className={on ? "gedge on" : near ? "gedge dim" : "gedge"}
                  />
                );
              })}
              {placed.map((p) => {
                const dim = near && !near.has(p.id);
                const showLabel = labelled.has(p.id) || (near?.has(p.id) ?? false);
                return (
                  <g
                    key={p.id}
                    className={`gnode ${typeClass(p.type)}${dim ? " dim" : ""}${p.id === selected ? " sel" : ""}`}
                    transform={`translate(${p.x} ${p.y})`}
                    onPointerEnter={() => setHover(p.id)}
                    onPointerLeave={() => setHover(null)}
                    onClick={(ev) => {
                      if (ev.detail > 1) return; // the second click of a double-click
                      setSelected(p.id === selected ? null : p.id);
                    }}
                    onDoubleClick={() => {
                      setSelected(p.id);
                      setFocus(p.id);
                    }}
                  >
                    <circle r={radius(p)} />
                    {showLabel && (
                      <text x={radius(p) + 3} y={4}>
                        {p.title}
                      </text>
                    )}
                    <title>{`${p.title} (${p.type}, ${p.degree} links)`}</title>
                  </g>
                );
              })}
            </g>
          </svg>
        )}
        <p className="muted small">
          Click a dot to see its links, double-click to centre on it. Scroll to zoom, drag to move.
        </p>
      </div>
      <aside className="graph-side">
        {!sel && (
          <div className="muted small">
            Pick a dot, or find a page above. Lines are links between pages, the people on a team, the {lower(names.platforms)} in each {lower(names.initiative)}, the members of each {lower(names.community)}, who attended a meeting and the technologies each {lower(names.platform)} uses.
          </div>
        )}
        {!sel && (
          <Themes
            onOpenPage={onOpenPage}
            onShow={(slug) => {
              setFocus(slug);
              setSelected(slug);
            }}
          />
        )}
        {sel && (
          <>
            <div className="graph-side-head">
              <i className={`gdot ${typeClass(sel.type)}`} />
              <b>{sel.title}</b>
            </div>
            <div className="muted small">
              {typeLabel(sel.type, names)} · {sel.degree} links
            </div>
            <div className="row graph-side-actions">
              {sel.path && sel.path.endsWith(".md") && <button onClick={() => onOpenPage(sel.path!)}>Open page</button>}
              {data?.focus !== sel.id && <button onClick={() => setFocus(sel.id)}>Centre here</button>}
            </div>
            <ul className="graph-links">
              {selEdges.map(({ other, kinds }) => (
                <li key={other.id}>
                  <button className="linkish" onClick={() => setSelected(other.id)}>
                    <i className={`gdot ${typeClass(other.type)}`} /> {other.title}
                  </button>
                  <span className="muted small">{kinds.join(", ")}</span>
                </li>
              ))}
            </ul>
          </>
        )}
      </aside>
    </div>
  );
}

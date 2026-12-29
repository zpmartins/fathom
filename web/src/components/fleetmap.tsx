// One initiative as a map, for naming styles that have a picture: every
// platform is a vessel (a ship, a starship, a company on foot) on its own
// course from home in the west to one destination in the east. How far it has
// come is the share of its tasks done, so one with everything done has
// arrived. Courses run side by side and only converge on the final approach,
// so vessels don't crowd each other. What the map looks like and what it
// calls things is its scene (mapscenes.tsx).

import { useId, useState } from "react";
import { lower, type Names } from "../naming";
import { Tooltip, useWidth } from "./charts";
import { line, rng, seedOf, type Pt } from "./mapkit";
import { sceneOf } from "./mapscenes";

export type FleetShip = {
  key: string;
  title: string;
  sub: string; // e.g. the ship's state on this expedition
  done: number;
  open: number;
  overdue: number;
  dinghy?: boolean; // tasks with no platform: drawn as a small vessel
  onClick?: () => void;
};

// -- courses ---------------------------------------------------------------------

// A course from the anchorage to the port: mostly due east with a gentle
// meander, turning toward the port over the last stretch. Returns the path
// and a lookup from fraction of the way (by distance) to a point and heading.
function course(start: Pt, port: Pt, phase: number) {
  const n = 120;
  const pts: Pt[] = [];
  for (let i = 0; i <= n; i++) {
    const u = i / n;
    const x = start.x + (port.x - start.x) * u;
    const turn = u < 0.6 ? 0 : (u - 0.6) / 0.4;
    const ease = turn * turn * (3 - 2 * turn);
    const meander = 7 * Math.sin(u * Math.PI * 2.2 + phase) * Math.sin(Math.PI * Math.min(1, u / 0.85));
    pts.push({ x, y: start.y + (port.y - start.y) * ease + meander * (1 - ease) });
  }
  const acc = [0];
  for (let i = 1; i < pts.length; i++) acc.push(acc[i - 1] + Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y));
  const total = acc[acc.length - 1];
  const at = (f: number): Pt & { angle: number } => {
    const dist = Math.max(0, Math.min(1, f)) * total;
    let i = 1;
    while (i < acc.length - 1 && acc[i] < dist) i++;
    const a = pts[i - 1];
    const b = pts[i];
    const r = (dist - acc[i - 1]) / Math.max(1e-6, acc[i] - acc[i - 1]);
    return { x: a.x + (b.x - a.x) * r, y: a.y + (b.y - a.y) * r, angle: (Math.atan2(b.y - a.y, b.x - a.x) * 180) / Math.PI };
  };
  return { d: line(pts), pts, at, total };
}

// -- the map -------------------------------------------------------------------

export function FleetMap({
  ships,
  n,
  port,
  portSub,
  title,
  label,
}: {
  ships: FleetShip[];
  n: Names;
  port: string;
  portSub?: string;
  title: string;
  label: string;
}) {
  const scene = sceneOf(n.picture);
  const uid = useId().replace(/:/g, "");
  const [ref, w] = useWidth<HTMLDivElement>();
  const [tip, setTip] = useState<{ x: number; y: number; s: FleetShip } | null>(null);
  if (!ships.length) return <div ref={ref} className="muted">No {lower(n.platforms)} here yet.</div>;

  const rand = rng(seedOf(title));
  const m = 12; // graduated border
  const top = 110;
  const gap = 84;
  const lanesH = (ships.length - 1) * gap;
  const h = Math.max(320, top + lanesH + 132);
  const laneY = (i: number) => (ships.length === 1 ? top + 30 : top + i * gap);
  const py = ships.length === 1 ? laneY(0) : top + lanesH / 2;

  const { startX, portPt, dress } = scene.ground({ w, h, m, rand, py });
  const courses = ships.map((_, i) =>
    course({ x: startX, y: laneY(i) }, { x: portPt.x - 26, y: py + (i - (ships.length - 1) / 2) * 7 }, i * 1.7 + rand() * 2),
  );
  const frac = (s: FleetShip) => {
    const total = s.done + s.open + s.overdue;
    return total ? s.done / total : 0;
  };
  // Where each ship is drawn; a ship still at anchor sits just off its anchorage.
  const at = ships.map((s, i) => {
    const p = courses[i].at(frac(s));
    return frac(s) === 0 ? { ...p, x: p.x + 18 } : p;
  });
  const nearCourse = (p: Pt, r: number) =>
    courses.some((c) => c.pts.some((q) => Math.abs(q.x - p.x) < r && Math.abs(q.y - p.y) < r)) ||
    // the ship drawings and their labels
    at.some((q) => p.x > q.x - 60 - r && p.x < q.x + 45 + r && p.y > q.y - 60 - r && p.y < q.y + 14 + r) ||
    // the ship names under each anchorage
    courses.some((c) => p.x < c.pts[0].x + 280 + r && p.y > c.pts[0].y + 6 - r && p.y < c.pts[0].y + 34 + r);

  // Cartouche: top-left, inshore of the first course.
  const cart = { x: startX - 6, y: m + 12, w: Math.min(260, w * 0.32), h: 54 };

  const scenery = dress((p, r) => {
    const pad = Math.max(10, r - 20); // the cartouche needs less room than a vessel
    return nearCourse(p, r) || (p.x < cart.x + cart.w + pad && p.y < cart.y + cart.h + pad);
  });

  // Graduated border: alternating segments, like a chart's lat/long scale.
  const border = [];
  const seg = 36;
  for (let x = m, k = 0; x < w - m; x += seg, k++) {
    const x2 = Math.min(w - m, x + seg);
    border.push(<rect key={`t${k}`} className={k % 2 ? "grad" : "grad on"} x={x} y={m - 5} width={x2 - x} height={5} />);
    border.push(<rect key={`b${k}`} className={k % 2 ? "grad" : "grad on"} x={x} y={h - m} width={x2 - x} height={5} />);
  }
  for (let y = m, k = 0; y < h - m; y += seg, k++) {
    const y2 = Math.min(h - m, y + seg);
    border.push(<rect key={`l${k}`} className={k % 2 ? "grad" : "grad on"} x={m - 5} y={y} width={5} height={y2 - y} />);
    border.push(<rect key={`r${k}`} className={k % 2 ? "grad" : "grad on"} x={w - m} y={y} width={5} height={y2 - y} />);
  }

  const clip = `fleet-clip-${uid}`;
  const sea = `fleet-sea-${uid}`;
  const moored = ships.filter((s) => s.done > 0 && s.open + s.overdue === 0);

  return (
    <div className={`viz fleet ${n.picture}`} ref={ref}>
      <svg width={w} height={h} role="img" aria-label={label}>
        <defs>
          <clipPath id={clip}>
            <rect x={m} y={m} width={w - 2 * m} height={h - 2 * m} />
          </clipPath>
          <radialGradient id={sea} cx="50%" cy="50%" r="70%">
            <stop offset="0%" className="sea-deep" />
            <stop offset="100%" className="sea-edge" />
          </radialGradient>
        </defs>
        <rect className="paper" x={0} y={0} width={w} height={h} />
        <g clipPath={`url(#${clip})`}>
          <rect x={0} y={0} width={w} height={h} fill={`url(#${sea})`} />
          {scenery}
        </g>
        <rect className="frame" x={m} y={m} width={w - 2 * m} height={h - 2 * m} />
        <rect className="frame outer" x={m - 5} y={m - 5} width={w - 2 * m + 10} height={h - 2 * m + 10} />
        {border}

        {/* cartouche */}
        <g className="cartouche">
          <rect x={cart.x} y={cart.y} width={cart.w} height={cart.h} rx={3} />
          <rect className="inner" x={cart.x + 3} y={cart.y + 3} width={cart.w - 6} height={cart.h - 6} rx={2} />
          <text className="cart-title" x={cart.x + cart.w / 2} y={cart.y + 23} textAnchor="middle">
            {title}
          </text>
          <text className="cart-sub" x={cart.x + cart.w / 2} y={cart.y + 41} textAnchor="middle">
            {scene.sub}distance = {lower(n.tasks)} done
          </text>
        </g>

        {/* courses: sailed (solid track) and still to sail (dashed) */}
        {ships.map((s, i) => {
          const c = courses[i];
          const total = s.done + s.open + s.overdue;
          const f = total ? s.done / total : 0;
          return (
            <g key={`c${s.key}`}>
              <path className={s.dinghy ? "course dinghy" : "course"} d={c.d} />
              {f > 0 && <path className="track" d={c.d} strokeDasharray={`${f * c.total} ${c.total * 2}`} />}
              <scene.Start x={c.pts[0].x - 2} y={c.pts[0].y} />
            </g>
          );
        })}

        <scene.End x={portPt.x + 18} y={py - 10} />
        <g className="port" transform={`translate(${portPt.x},${portPt.y})`}>
          <circle r={9} className="port-ring" />
          <circle r={3} className="port-dot" />
        </g>
        <text className="port-label" x={w - m - 8} y={py + 36} textAnchor="end">
          {port}
        </text>
        {portSub && (
          <text className="port-sub" x={w - m - 8} y={py + 52} textAnchor="end">
            {portSub}
          </text>
        )}

        {ships.map((s, i) => {
          const c = courses[i];
          const total = s.done + s.open + s.overdue;
          const f = frac(s);
          const p = at[i];
          const done = total > 0 && s.done === total;
          const cls = s.overdue ? "late" : f === 0 ? "harbour" : "sailing";
          const pct = total ? `${Math.round(f * 100)}%` : "–";
          const y0 = c.pts[0].y;
          return (
            <g
              key={s.key}
              className={s.onClick ? "fleet-ship clickable" : "fleet-ship"}
              onClick={s.onClick}
              role={s.onClick ? "button" : undefined}
              tabIndex={s.onClick ? 0 : undefined}
              onKeyDown={(e) => {
                if (s.onClick && (e.key === "Enter" || e.key === " ")) {
                  e.preventDefault();
                  s.onClick();
                }
              }}
              onMouseMove={(e) => {
                const b = (e.currentTarget.ownerSVGElement as SVGSVGElement).getBoundingClientRect();
                setTip({ x: Math.min(e.clientX - b.left + 14, w - 170), y: e.clientY - b.top + 14, s });
              }}
              onMouseLeave={() => setTip(null)}
              aria-label={`${s.title}: ${s.done} of ${total} done, ${s.overdue} overdue`}
            >
              <text className="lane-name" x={startX + 10} y={y0 + 24}>
                {s.title}
                <tspan className="lane-sub" dx={8}>{s.sub}</tspan>
              </text>
              {!done && (
                <>
                  <g transform={`translate(${p.x},${p.y}) rotate(${p.angle * scene.turn})`}>
                    {s.dinghy ? <scene.Small cls={cls} /> : <scene.Vessel cls={cls} />}
                  </g>
                  <text className={`ship-pct ${cls}`} x={p.x} y={p.y - (s.dinghy ? scene.top[1] : scene.top[0])} textAnchor="middle">
                    {pct}
                    {s.overdue > 0 && <tspan className="ship-late"> · {s.overdue} overdue</tspan>}
                  </text>
                </>
              )}
            </g>
          );
        })}
      </svg>
      {moored.length > 0 && (
        <div className="moored-list small">
          <b>{scene.arrived}:</b> {moored.map((s) => s.title).join(", ")}
        </div>
      )}
      {tip && (
        <Tooltip x={tip.x} y={tip.y}>
          <div className="tip-head">{tip.s.title}</div>
          <div className="tip-row"><i className="key-dot done" /><span>Done</span><b>{tip.s.done}</b></div>
          <div className="tip-row"><i className="key-dot open" /><span>Open</span><b>{tip.s.open}</b></div>
          <div className="tip-row"><i className="key-dot overdue" /><span>Overdue</span><b>{tip.s.overdue}</b></div>
        </Tooltip>
      )}
    </div>
  );
}

export function FleetLegend({ n }: { n: Names }) {
  const { legend } = sceneOf(n.picture);
  return (
    <div className={`viz-legend ${n.picture}`}>
      <span><i className="key-sail sailing" />{legend.moving}</span>
      <span><i className="key-sail late" />Has overdue {lower(n.tasks)}</span>
      <span><i className="key-sail harbour" />{legend.waiting}</span>
      <span><i className="key-line track-key" />{legend.behind} ({lower(n.tasks)} done)</span>
      <span><i className="key-line course-key" />{legend.ahead}</span>
    </div>
  );
}

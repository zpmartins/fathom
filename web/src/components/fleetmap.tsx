// The expedition as a sea chart (for naming styles whose picture is the
// fleet map, like nautical): every ship of the
// expedition sails from its home anchorage on the west coast toward one
// destination port with a lighthouse on the east coast. How far a ship has
// sailed along its course is the share of its duties done, so a ship with
// everything done is moored in port. Courses run side by side and only
// converge on the final approach, so ships don't crowd each other.
//
// The chart dressing (coastlines, shallows, depth contours, soundings,
// islands, rhumb lines, compass rose, graduated border) is drawn from a seed
// so a given expedition always gets the same coastline.

import { useId, useState } from "react";
import { lower, type Names } from "../naming";
import { Tooltip, useWidth } from "./charts";

export type FleetShip = {
  key: string;
  title: string;
  sub: string; // e.g. the ship's state on this expedition
  done: number;
  open: number;
  overdue: number;
  dinghy?: boolean; // duties with no ship: drawn as a small boat
  onClick?: () => void;
};

type Pt = { x: number; y: number };

// -- seeded noise ----------------------------------------------------------------

function seedOf(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  return h >>> 0;
}

function rng(seed: number): () => number {
  let a = seed;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// A wiggly 1-D function: a few sines with random phases.
function wiggle(rand: () => number, scale = 1) {
  const waves = [
    [0.019, 11],
    [0.043, 6],
    [0.097, 3],
    [0.21, 1.4],
  ].map(([f, a]) => ({ f, a: a * scale, p: rand() * Math.PI * 2 }));
  return (t: number) => waves.reduce((s, w) => s + w.a * Math.sin(t * w.f + w.p), 0);
}

const line = (pts: Pt[]) => pts.map((p, i) => `${i ? "L" : "M"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join("");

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

// -- drawings --------------------------------------------------------------------

// A two-masted sailing ship in profile, bow to the right, waterline at y=0.
function Ship({ cls }: { cls: string }) {
  return (
    <g className={`ship ${cls}`}>
      <path className="ship-wake" d="M-20,3 Q-34,1 -52,-3 M-20,5 Q-34,8 -52,13" />
      <ellipse className="ship-foam" cx={2} cy={3} rx={24} ry={2.4} />
      <line className="ship-rig" x1={22} y1={-4} x2={33} y2={-10} />
      <line className="ship-rig" x1={-6} y1={0} x2={-6} y2={-36} />
      <line className="ship-rig" x1={9} y1={0} x2={9} y2={-29} />
      <path className="ship-rig thin" d="M-6,-36 L33,-10 M9,-29 L-20,-6" />
      <path className="ship-sail" d="M-15,-33 Q-6,-30 3,-33 L2,-21 Q-6,-18 -14,-21 Z" />
      <path className="ship-sail" d="M-16,-18 Q-6,-14 4,-18 L3,-5 Q-6,-2 -15,-5 Z" />
      <path className="ship-sail" d="M2,-27 Q9,-24 16,-27 L15,-17 Q9,-15 3,-17 Z" />
      <path className="ship-sail" d="M1,-14 Q9,-11 17,-14 L16,-4 Q9,-2 2,-4 Z" />
      <path className="ship-jib" d="M10,-27 L31,-9.5 L11,-6 Z" />
      <path className="ship-flag" d="M-6,-36 L4,-39 L-6,-41 Z" />
      <path className="ship-hull" d="M-22,-6 L24,-6 L21,-1 Q16,4 6,5 L-14,5 Q-20,3 -22,-6 Z" />
      <path className="ship-stripe" d="M-21,-3 L23,-3" />
    </g>
  );
}

function Boat({ cls }: { cls: string }) {
  return (
    <g className={`ship dinghy ${cls}`}>
      <path className="ship-wake" d="M-11,2 Q-20,0 -30,-2 M-11,3 Q-20,5 -30,8" />
      <line className="ship-rig" x1={0} y1={-2} x2={0} y2={-18} />
      <path className="ship-jib" d="M1,-17 L11,-4 L1,-4 Z" />
      <path className="ship-hull" d="M-12,-3 L13,-3 Q9,4 2,4 L-8,4 Q-11,2 -12,-3 Z" />
    </g>
  );
}

function Anchor({ x, y }: Pt) {
  return (
    <g className="anchor" transform={`translate(${x},${y})`} aria-hidden>
      <circle cx={0} cy={-6} r={2} />
      <path d="M0,-4 L0,6 M-3.5,-2 L3.5,-2 M-5,2 Q-4,6 0,6 Q4,6 5,2" />
    </g>
  );
}

function Lighthouse({ x, y }: Pt) {
  return (
    <g className="lighthouse" transform={`translate(${x},${y})`} aria-hidden>
      <path className="beam" d="M0,-26 L-70,-44 L-70,-14 Z" />
      <path className="beam" d="M0,-26 L40,-60 L54,-44 Z" />
      <path className="tower" d="M-5,0 L5,0 L3,-22 L-3,-22 Z" />
      <path className="band" d="M-4.4,-6 L4.4,-6 L4,-10 L-4,-10 Z M-3.6,-14 L3.6,-14 L3.3,-17 L-3.3,-17 Z" />
      <rect className="lamp" x={-3} y={-27} width={6} height={5} rx={1} />
      <path className="tower" d="M-4,-27 L4,-27 L0,-31 Z" />
    </g>
  );
}

// A 16-point compass rose with a degree ring.
function Compass({ x, y, r }: Pt & { r: number }) {
  const ticks = [];
  for (let i = 0; i < 72; i++) {
    const a = (i * 5 * Math.PI) / 180;
    const l = i % 18 === 0 ? 7 : i % 2 === 0 ? 4 : 2;
    ticks.push(
      <line key={i} x1={Math.sin(a) * r} y1={-Math.cos(a) * r} x2={Math.sin(a) * (r - l)} y2={-Math.cos(a) * (r - l)} />,
    );
  }
  const point = (deg: number, len: number, wid: number, cls: string) => {
    const a = (deg * Math.PI) / 180;
    const tip = { x: Math.sin(a) * len, y: -Math.cos(a) * len };
    const l = { x: Math.sin(a - Math.PI / 2) * wid, y: -Math.cos(a - Math.PI / 2) * wid };
    return (
      <g key={`${deg}-${cls}`}>
        <path className={`rose-${cls} dark`} d={`M0,0 L${tip.x},${tip.y} L${l.x},${l.y} Z`} />
        <path className={`rose-${cls} light`} d={`M0,0 L${tip.x},${tip.y} L${-l.x},${-l.y} Z`} />
      </g>
    );
  };
  return (
    <g className="compass" transform={`translate(${x},${y})`} aria-hidden>
      <circle r={r} className="ring" />
      <circle r={r - 9} className="ring thin" />
      <g className="ticks">{ticks}</g>
      {[22.5, 67.5, 112.5, 157.5, 202.5, 247.5, 292.5, 337.5].map((d) => point(d, r * 0.45, r * 0.07, "minor"))}
      {[45, 135, 225, 315].map((d) => point(d, r * 0.62, r * 0.1, "mid"))}
      {[0, 90, 180, 270].map((d) => point(d, r - 10, r * 0.13, "main"))}
      <circle r={2.2} className="hub" />
      <path className="fleur" d={`M0,${-r - 13} L3,${-r - 5} L0,${-r - 7} L-3,${-r - 5} Z`} />
      <text y={-r - 15} textAnchor="middle">N</text>
    </g>
  );
}

// -- the chart -------------------------------------------------------------------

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

  // West coast: wiggly, with shallows and two depth contours offshore.
  const westX = m + 34;
  const ww = wiggle(rand);
  const west: Pt[] = [];
  for (let y = m; y <= h - m + 0.1; y += 4) west.push({ x: westX + ww(y), y });
  const westOff = (d: number) => west.map((p) => ({ x: p.x + d, y: p.y }));

  // East coast: a headland reaching out to the port.
  const eastX = w - m - 58;
  const we = wiggle(rand, 0.9);
  const headland = (y: number) => 62 * Math.exp(-(((y - py) / 34) ** 2));
  const east: Pt[] = [];
  for (let y = m; y <= h - m + 0.1; y += 4) east.push({ x: eastX + we(y) - headland(y), y });
  const eastOff = (d: number) => east.map((p) => ({ x: p.x - d, y: p.y }));
  const portPt = { x: eastX + we(py) - headland(py) - 4, y: py };

  const westLand = `M0,0 L${west[0].x},0 ${line(west).replace(/^M/, "L")} L${west[west.length - 1].x},${h} L0,${h} Z`;
  const eastLand = `M${w},0 L${east[0].x},0 ${line(east).replace(/^M/, "L")} L${east[east.length - 1].x},${h} L${w},${h} Z`;
  const shallowW = `M0,0 ${line(westOff(26)).replace(/^M/, "L")} L0,${h} Z`;
  const shallowE = `M${w},0 ${line(eastOff(26)).replace(/^M/, "L")} L${w},${h} Z`;

  const startX = west.reduce((mx, p) => Math.max(mx, p.x), 0) + 16;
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

  // Compass rose: below the courses, in open water.
  const rose = { x: Math.round(startX + (eastX - startX) * 0.58), y: h - 52, r: 34 };
  // Cartouche: top-left, inshore of the first course.
  const cart = { x: startX - 6, y: m + 12, w: Math.min(260, w * 0.32), h: 54 };

  // Islands: small, in open water away from the courses and the rose.
  const islands: { c: Pt; d: string }[] = [];
  for (let k = 0; k < 40 && islands.length < 3; k++) {
    const c = { x: startX + 120 + rand() * Math.max(0, eastX - startX - 320), y: m + 20 + rand() * (h - 2 * m - 40) };
    const r = 7 + rand() * 9;
    if (nearCourse(c, r + 30)) continue;
    if (Math.hypot(c.x - rose.x, c.y - rose.y) < rose.r + r + 24) continue;
    if (c.x < cart.x + cart.w + r + 10 && c.y < cart.y + cart.h + r + 10) continue;
    if (islands.some((o) => Math.hypot(o.c.x - c.x, o.c.y - c.y) < 70)) continue;
    const wi = wiggle(rand, 0.18);
    const pts: Pt[] = [];
    for (let a = 0; a < 360; a += 15) {
      const rad = (a * Math.PI) / 180;
      const rr = r * (1 + wi(a * 3) / 12);
      pts.push({ x: c.x + Math.cos(rad) * rr * 1.4, y: c.y + Math.sin(rad) * rr });
    }
    islands.push({ c, d: line(pts) + "Z" });
  }

  // Soundings: depths in fathoms, deeper in mid-channel.
  const soundings: { x: number; y: number; v: number }[] = [];
  for (let k = 0; k < 160 && soundings.length < Math.round(w / 34); k++) {
    const p = { x: startX + 20 + rand() * Math.max(0, eastX - startX - 120), y: m + 16 + rand() * (h - 2 * m - 28) };
    if (nearCourse(p, 18)) continue;
    if (Math.hypot(p.x - rose.x, p.y - rose.y) < rose.r + 22) continue;
    if (p.x < cart.x + cart.w + 8 && p.y < cart.y + cart.h + 12) continue;
    if (islands.some((o) => Math.hypot(o.c.x - p.x, o.c.y - p.y) < 34)) continue;
    if (soundings.some((o) => Math.hypot(o.x - p.x, o.y - p.y) < 40)) continue;
    const mid = 1 - Math.abs((p.x - startX) / (eastX - startX) - 0.5) * 2;
    soundings.push({ ...p, v: Math.round(6 + mid * 40 + rand() * 14) });
  }

  // Rhumb lines from the rose, every 22.5 degrees.
  const rhumbs = Array.from({ length: 16 }, (_, i) => {
    const a = (i * 22.5 * Math.PI) / 180;
    const L = w + h;
    return `M${rose.x},${rose.y} L${rose.x + Math.sin(a) * L},${rose.y - Math.cos(a) * L}`;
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
    <div className="viz fleet" ref={ref}>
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
          {Array.from({ length: Math.floor(w / 140) }, (_, i) => (
            <line key={`m${i}`} className="chart-grid" x1={(i + 1) * 140} x2={(i + 1) * 140} y1={0} y2={h} />
          ))}
          {Array.from({ length: Math.floor(h / 100) }, (_, i) => (
            <line key={`p${i}`} className="chart-grid" x1={0} x2={w} y1={(i + 1) * 100} y2={(i + 1) * 100} />
          ))}
          {rhumbs.map((d, i) => (
            <path key={i} className={i % 4 === 0 ? "rhumb main" : "rhumb"} d={d} />
          ))}
          <path className="shallow" d={shallowW} />
          <path className="shallow" d={shallowE} />
          <path className="contour" d={line(westOff(26))} />
          <path className="contour far" d={line(westOff(48))} />
          <path className="contour" d={line(eastOff(26))} />
          <path className="contour far" d={line(eastOff(48))} />
          {islands.map((o, i) => (
            <g key={i}>
              <path className="contour" d={o.d} transform={`translate(${o.c.x},${o.c.y}) scale(1.6) translate(${-o.c.x},${-o.c.y})`} />
              <path className="land" d={o.d} />
            </g>
          ))}
          <path className="land" d={westLand} />
          <path className="land" d={eastLand} />
          <path className="shore-in" d={line(westOff(-5))} />
          <path className="shore-in" d={line(eastOff(-5))} />
          {soundings.map((s, i) => (
            <text key={i} className="sounding" x={s.x} y={s.y} textAnchor="middle">
              {s.v}
            </text>
          ))}
          <Compass {...rose} />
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
            Soundings in fathoms · distance = {lower(n.tasks)} done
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
              <Anchor x={c.pts[0].x - 2} y={c.pts[0].y} />
            </g>
          );
        })}

        <Lighthouse x={portPt.x + 18} y={py - 10} />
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
                  <g transform={`translate(${p.x},${p.y}) rotate(${p.angle * 0.5})`}>
                    {s.dinghy ? <Boat cls={cls} /> : <Ship cls={cls} />}
                  </g>
                  <text className={`ship-pct ${cls}`} x={p.x} y={p.y - (s.dinghy ? 24 : 46)} textAnchor="middle">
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
          <b>Moored in port:</b> {moored.map((s) => s.title).join(", ")}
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
  return (
    <div className="viz-legend">
      <span><i className="key-sail sailing" />Under sail</span>
      <span><i className="key-sail late" />Has overdue {lower(n.tasks)}</span>
      <span><i className="key-sail harbour" />Still at anchor</span>
      <span><i className="key-line track-key" />Course sailed ({lower(n.tasks)} done)</span>
      <span><i className="key-line course-key" />Course ahead</span>
    </div>
  );
}

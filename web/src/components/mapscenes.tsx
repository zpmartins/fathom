// The looks of the map on an initiative's page (fleetmap.tsx), one scene for
// each picture a naming style can choose: the fleet map (a sea chart), the
// star map, the quest map and the treasure map. A scene is its ground, its
// drawings and its words. All drawings are Fathom's own: generic starships,
// travellers and galleons, never a film's or a book's designs or logos.
//
// The ground (coastlines, stars, mountains ...) is drawn from a seed, so one
// initiative always gets the same map.

import type { JSX } from "react";
import type { Picture } from "../naming";
import { line, wiggle, type Pt } from "./mapkit";

type Geo = { w: number; h: number; m: number; rand: () => number; py: number };
type Busy = (p: Pt, r: number) => boolean; // is there a course, vessel or label within r?
type Ground = { startX: number; portPt: Pt; dress: (busy: Busy) => JSX.Element };

export type Scene = {
  heading: string;
  name: string; // in sentences, for screen readers
  chart: string; // "<chart> <initiative>"
  travels: string; // "Each ship <travels> the destination"
  loose: string; // where the tasks with no platform are
  sub: string; // in the cartouche, before the scale
  arrived: string;
  legend: { moving: string; waiting: string; behind: string; ahead: string };
  ground: (g: Geo) => Ground;
  Vessel: (p: { cls: string }) => JSX.Element;
  Small: (p: { cls: string }) => JSX.Element;
  Start: (p: Pt) => JSX.Element;
  End: (p: Pt) => JSX.Element;
  turn: number; // how much a vessel leans into its course
  top: [number, number]; // height of the label over a vessel and a small one
};

// -- drawings: the sea --------------------------------------------------------------------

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

// A three-masted galleon with a high stern and a black flag.
function Galleon({ cls }: { cls: string }) {
  return (
    <g className={`ship ${cls}`}>
      <path className="ship-wake" d="M-26,3 Q-38,1 -56,-3 M-26,5 Q-38,8 -56,13" />
      <ellipse className="ship-foam" cx={2} cy={4} rx={28} ry={2.4} />
      <line className="ship-rig" x1={26} y1={-5} x2={39} y2={-12} />
      <line className="ship-rig" x1={-17} y1={-6} x2={-17} y2={-30} />
      <line className="ship-rig" x1={-2} y1={0} x2={-2} y2={-42} />
      <line className="ship-rig" x1={14} y1={0} x2={14} y2={-32} />
      <path className="ship-rig thin" d="M-2,-41 L39,-12 M-17,-30 L-2,-41" />
      <path className="ship-sail" d="M-24,-28 Q-17,-25 -10,-28 L-11,-14 L-15,-16 L-18,-13 L-23,-15 Z" />
      <path className="ship-sail" d="M-10,-38 Q-2,-35 6,-38 L5,-26 Q-2,-23 -9,-26 Z" />
      <path className="ship-sail" d="M-11,-23 Q-2,-19 7,-23 L6,-8 L2,-11 L-3,-7 L-10,-9 Z" />
      <path className="ship-sail" d="M8,-29 Q14,-26 21,-29 L20,-19 Q14,-17 9,-19 Z" />
      <path className="ship-sail" d="M8,-16 Q14,-13 22,-16 L21,-6 L16,-8 L9,-5 Z" />
      <path className="ship-jib" d="M16,-29 L36,-11.5 L18,-7 Z" />
      <path className="black-flag" d="M-2,-42 L-15,-45 L-13,-49 L-15,-53 L-2,-52 Z" />
      <path className="flag-mark" d="M-11,-51 L-5,-46 M-11,-46 L-5,-51" />
      <path className="ship-hull" d="M-30,-15 L-20,-14 L-18,-7 L14,-6 L18,-9 L29,-9 L25,-1 Q20,5 8,6 L-16,6 Q-25,4 -30,-15 Z" />
      <path className="ship-stripe" d="M-26,-3 L26,-3" />
      <path className="gun-ports" d="M-14,1 h3 M-6,1 h3 M2,1 h3 M10,1 h3" />
    </g>
  );
}

// An X on the sand, a chest beside it and a palm over both.
function TreasureSpot({ x, y }: Pt) {
  return (
    <g className="treasure" transform={`translate(${x},${y})`} aria-hidden>
      <path className="trunk" d="M27,8 Q30,-12 22,-26" />
      <path className="leaves" d="M22,-26 Q8,-34 2,-22 Q12,-27 22,-26 Q12,-42 2,-38 Q14,-34 22,-26 Q26,-44 38,-40 Q28,-36 22,-26 Q36,-32 42,-20 Q32,-26 22,-26 Z" />
      <path className="x-mark" d="M-6,-20 L6,-8 M6,-20 L-6,-8" />
      <path className="chest" d="M-2,0 h18 v10 h-18 Z" />
      <path className="chest lid" d="M-2,0 Q-2,-7 7,-7 Q16,-7 16,0 Z" />
      <rect className="gold" x={5} y={-2} width={4} height={5} />
    </g>
  );
}

// -- drawings: space ---------------------------------------------------------------

// A long courier with swept fins, bow to the right.
function Starship({ cls }: { cls: string }) {
  return (
    <g className={`ship ${cls}`}>
      <path className="ship-wake" d="M-34,-4 L-60,-4 M-34,1 L-72,1 M-34,6 L-54,6" />
      <ellipse className="ship-foam" cx={-31} cy={0} rx={6} ry={4} />
      <path className="ship-sail" d="M-22,-6 L-33,-25 L-22,-25 L6,-7 Z" />
      <path className="ship-sail" d="M-18,5 L-28,19 L-18,19 L8,5 Z" />
      <path className="ship-hull" d="M-28,-6 L10,-8 Q28,-6 37,0 Q28,5 10,7 L-28,6 Z" />
      <path className="ship-jib" d="M11,-7.5 Q19,-12 27,-4.5 Z" />
      <path className="ship-stripe" d="M-26,0 L30,0" />
      <path className="ship-rig" d="M-28,-6 L-28,6 M-2,-7 L-2,7" />
    </g>
  );
}

function Shuttle({ cls }: { cls: string }) {
  return (
    <g className={`ship ${cls}`}>
      <path className="ship-wake" d="M-13,-1 L-28,-1 M-13,2 L-24,2" />
      <path className="ship-sail" d="M-8,-4 L-14,-14 L-7,-14 L4,-4 Z" />
      <path className="ship-hull" d="M-12,-4 L4,-5 Q13,-3 15,0 Q13,4 4,5 L-12,4 Z" />
      <path className="ship-jib" d="M4,-4.5 Q9,-7 12,-2 Z" />
    </g>
  );
}

// A landing pad: a ring with four lights.
function Pad({ x, y }: Pt) {
  return (
    <g className="pad" transform={`translate(${x},${y})`} aria-hidden>
      <circle r={6} />
      <circle className="dot" r={2} />
      <path d="M0,-9 V-6 M0,6 V9 M-9,0 H-6 M6,0 H9" />
    </g>
  );
}

// The planet they fly to, with a ring and a small moon.
function RingedPlanet({ x, y }: Pt) {
  return (
    <g className="planet goal" transform={`translate(${x + 20},${y + 2})`} aria-hidden>
      <circle className="glow" r={32} />
      <path className="ring" d="M-32,8 A33,9 -14 0 1 32,-8" />
      <circle className="globe" r={19} />
      <path className="band" d="M-18,-5 Q0,1 18,-6 M-18,4 Q0,10 18,3" />
      <path className="ring" d="M-32,8 A33,9 -14 0 0 32,-8" />
      <circle className="moon" cx={26} cy={-24} r={4} />
    </g>
  );
}

// -- drawings: the long road -------------------------------------------------------

function Walker({ x, s = 1, staff }: { x: number; s?: number; staff?: boolean }) {
  return (
    <g transform={`translate(${x},4) scale(${s})`}>
      {staff && <line className="ship-rig" x1={8} y1={1} x2={7} y2={-27} />}
      <path className="ship-sail" d="M-7,0 Q-6,-14 -1,-18 L2,-18 Q6,-13 7,0 Q0,2 -7,0 Z" />
      <path className="ship-hull" d="M-4,-17 Q-4,-25 1,-25 Q6,-24 5,-18 Q1,-14 -4,-17 Z" />
      <circle className="ship-jib" cx={2.4} cy={-19.5} r={1.9} />
    </g>
  );
}

// A company on foot: a tall one in front with a staff, two small and one more behind.
function Company({ cls }: { cls: string }) {
  return (
    <g className={`ship ${cls}`}>
      <path className="steps-behind" d="M-34,4 L-58,4 M-30,7 L-54,7" />
      <Walker x={-22} />
      <Walker x={-7} s={0.66} />
      <Walker x={5} s={0.66} />
      <Walker x={20} s={1.12} staff />
    </g>
  );
}

function LoneWalker({ cls }: { cls: string }) {
  return (
    <g className={`ship ${cls}`}>
      <path className="steps-behind" d="M-12,4 L-30,4" />
      <Walker x={0} s={0.8} staff />
    </g>
  );
}

// Home: a house in a green hill with a round door.
function HillHouse({ x, y }: Pt) {
  return (
    <g className="hill-house" transform={`translate(${x},${y + 6})`} aria-hidden>
      <path className="hill" d="M-24,0 Q-19,-19 -3,-20 Q13,-19 17,0 Z" />
      <path className="chimney" d="M-14,-16 v-7 h4 v5" />
      <circle className="door" cx={-3} cy={-6} r={5.5} />
      <circle className="knob" cx={-1} cy={-6} r={0.9} />
      <circle className="window" cx={8} cy={-6} r={2.4} />
    </g>
  );
}

// The end of the road: a lone mountain of fire.
function FireMountain({ x, y }: Pt) {
  return (
    <g className="fire-mountain" transform={`translate(${x + 16},${y + 20})`} aria-hidden>
      <path className="smoke" d="M0,-50 Q-10,-58 -2,-64 Q8,-70 -2,-78 M5,-51 Q12,-58 8,-66" />
      <circle className="glow" cy={-46} r={20} />
      <path className="rock" d="M-38,0 L-16,-28 L-7,-46 L8,-46 L16,-30 L38,0 Z" />
      <path className="shade" d="M8,-46 L16,-30 L38,0 L12,0 L6,-20 Z" />
      <path className="lava" d="M-7,-46 L8,-46 L4,-38 L6,-28 L1,-20 L0,-33 L-3,-39 Z" />
    </g>
  );
}

// -- grounds: what lies under the courses ----------------------------------------

// A sea chart: a coast on each side, islands, soundings and a compass rose.
function seaGround({ w, h, m, rand, py }: Geo): Ground {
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

  const dress = (busy: Busy) => {
    // Compass rose: below the courses, in open water.
    const rose = { x: Math.round(startX + (eastX - startX) * 0.58), y: h - 52, r: 34 };
    // Islands: small, in open water away from the courses and the rose.
    const islands: { c: Pt; d: string }[] = [];
    for (let k = 0; k < 40 && islands.length < 3; k++) {
      const c = { x: startX + 120 + rand() * Math.max(0, eastX - startX - 320), y: m + 20 + rand() * (h - 2 * m - 40) };
      const r = 7 + rand() * 9;
      if (busy(c, r + 30)) continue;
      if (Math.hypot(c.x - rose.x, c.y - rose.y) < rose.r + r + 24) continue;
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
      if (busy(p, 18)) continue;
      if (Math.hypot(p.x - rose.x, p.y - rose.y) < rose.r + 22) continue;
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

    return (
      <>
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
      </>
    );
  };
  return { startX, portPt, dress };
}

// Points in open ground: away from courses, vessels, labels and each other.
function scatter({ w, h, m, rand }: Geo, busy: Busy, n: number, room: number, apart: number, right: number): Pt[] {
  const out: Pt[] = [];
  for (let k = 0; k < n * 12 && out.length < n; k++) {
    const p = { x: m + 90 + rand() * Math.max(0, w - m - right - 90), y: m + room + rand() * (h - 2 * (m + room)) };
    if (busy(p, room) || out.some((o) => Math.hypot(o.x - p.x, o.y - p.y) < apart)) continue;
    out.push(p);
  }
  return out;
}

// Space: stars, a few clouds of dust, planets, and rings of distance around
// the destination. Home is the rim of a large planet.
function spaceGround(g: Geo): Ground {
  const { w, h, m, rand, py } = g;
  const startX = m + 78;
  const portPt = { x: w - m - 84, y: py };
  const dress = (busy: Busy) => {
    const R = h * 0.95;
    const stars = Array.from({ length: Math.min(420, Math.round((w * h) / 1500)) }, () => ({
      x: rand() * w, y: rand() * h, r: 0.4 + rand() ** 4 * 1.5, o: 0.35 + rand() * 0.65,
    }));
    const clouds = Array.from({ length: 4 }, (_, i) => ({
      x: w * (0.2 + 0.2 * i) + rand() * 60, y: rand() * h, rx: 120 + rand() * 120, ry: 40 + rand() * 50, a: rand() * 60 - 30,
    }));
    const planets = scatter(g, busy, 4, 26, 110, 170).map((p) => ({ ...p, r: 7 + rand() * 8, ring: rand() < 0.4 }));
    return (
      <>
        {clouds.map((c, i) => (
          <g key={`n${i}`} className={`dust d${i % 2}`} transform={`translate(${c.x},${c.y}) rotate(${c.a})`}>
            {[1, 0.75, 0.5, 0.28].map((k) => <ellipse key={k} rx={c.rx * k} ry={c.ry * k} />)}
          </g>
        ))}
        {stars.map((s, i) => <circle key={`s${i}`} className="star" cx={s.x} cy={s.y} r={s.r} opacity={s.o} />)}
        {Array.from({ length: Math.ceil(w / 130) }, (_, i) => (
          <circle key={`r${i}`} className={i % 3 === 2 ? "rhumb main" : "rhumb"} cx={portPt.x + 38} cy={py - 8} r={(i + 1) * 130} />
        ))}
        {Array.from({ length: 12 }, (_, i) => {
          const a = (i * Math.PI) / 6 + Math.PI / 12;
          return <line key={`l${i}`} className="chart-grid" x1={portPt.x + 38} y1={py - 8} x2={portPt.x + 38 + Math.cos(a) * w} y2={py - 8 + Math.sin(a) * w} />;
        })}
        <circle className="land" cx={m + 58 - R} cy={h / 2} r={R} />
        <circle className="shore-in" cx={m + 50 - R} cy={h / 2} r={R} />
        <circle className="air" cx={m + 62 - R} cy={h / 2} r={R} />
        {planets.map((p, i) => (
          <g key={`p${i}`} className="planet" transform={`translate(${p.x},${p.y})`}>
            <circle className={`globe g${i % 3}`} r={p.r} />
            <path className="shade" d={`M0,${-p.r} A${p.r},${p.r} 0 0 1 0,${p.r} A${p.r * 1.3},${p.r * 1.3} 0 0 0 0,${-p.r} Z`} />
            {p.ring && <ellipse className="ring" rx={p.r * 1.8} ry={p.r * 0.45} transform="rotate(-18)" />}
          </g>
        ))}
      </>
    );
  };
  return { startX, portPt, dress };
}

// Old lands: hills at home, a river, woods and mountains, and dark country
// around the end of the road.
function landGround(g: Geo): Ground {
  const { w, h, m, rand, py } = g;
  const startX = m + 70;
  const portPt = { x: w - m - 96, y: py };
  const dress = (busy: Busy) => {
    const wr = wiggle(rand, 1.6);
    const wd = wiggle(rand, 0.9);
    const river: Pt[] = [];
    for (let y = 0; y <= h; y += 5) river.push({ x: w * 0.47 + wr(y) + (y / h - 0.5) * 70, y });
    const dark: Pt[] = [];
    for (let y = 0; y <= h; y += 5) dark.push({ x: w - m - 150 + wd(y), y });
    const away = (p: Pt, r: number) => river.every((q) => Math.hypot(q.x - p.x, q.y - p.y) > r);
    const ranges = scatter(g, (p, r) => busy(p, r) || !away(p, 52), 7, 34, 96, 60).sort((a, b) => a.y - b.y);
    const woods = scatter(g, (p, r) => busy(p, r) || !away(p, 34) || ranges.some((q) => Math.hypot(q.x - p.x, q.y - p.y) < 74), 9, 22, 60, 170)
      .sort((a, b) => a.y - b.y);
    const peak = (x: number, y: number, s: number, k: number) => (
      <g key={k} transform={`translate(${x},${y}) scale(${s})`}>
        <path className="peak" d="M-14,8 L-4,-9 L0,-14 L5,-7 L15,8 Z" />
        <path className="shade" d="M0,-14 L5,-7 L15,8 L4,8 L2,-2 Z" />
      </g>
    );
    return (
      <>
        <path className="green" d={`M0,0 H${m + 74} Q${m + 100},${h * 0.3} ${m + 80},${h * 0.55} T${m + 72},${h} H0 Z`} />
        <path className="dark-land" d={`${line(dark)} L${w},${h} L${w},0 Z`} />
        <path className="river-bank" d={line(river)} />
        <path className="river" d={line(river)} />
        {woods.map((c, i) => (
          <g key={`w${i}`} className="wood">
            {[[-11, -2, 1], [9, -4, 0.9], [0, 0, 1.15], [-6, 6, 0.9], [13, 5, 1]].map(([dx, dy, s], k) => (
              <g key={k} transform={`translate(${c.x + dx},${c.y + dy}) scale(${s})`}>
                <line x1={0} y1={0} x2={0} y2={5} />
                <circle cy={-3} r={4.6} />
              </g>
            ))}
          </g>
        ))}
        {ranges.map((c, i) => (
          <g key={`m${i}`}>{[[-20, -5, 0.95], [18, -6, 1], [-1, 0, 1.35], [-27, 6, 0.7], [27, 6, 0.8]].map(([dx, dy, s], k) => peak(c.x + dx, c.y + dy, s, k))}</g>
        ))}
      </>
    );
  };
  return { startX, portPt, dress };
}

// -- the scenes ---------------------------------------------------------------------

const fleet: Scene = {
  heading: "Fleet map",
  name: "fleet map",
  chart: "Chart of",
  travels: "sails from its home anchorage toward the",
  loose: "in the dinghy",
  sub: "Soundings in fathoms · ",
  arrived: "Moored in port",
  legend: { moving: "Under sail", waiting: "Still at anchor", behind: "Course sailed", ahead: "Course ahead" },
  ground: seaGround,
  Vessel: Ship,
  Small: Boat,
  Start: Anchor,
  End: Lighthouse,
  turn: 0.5,
  top: [46, 24],
};

const SCENES: Record<Exclude<Picture, "none">, Scene> = {
  "fleet-map": fleet,
  "star-map": {
    heading: "Star map",
    name: "star map",
    chart: "Star map of",
    travels: "flies from its home planet toward the",
    loose: "in the shuttle",
    sub: "Not to scale · ",
    arrived: "Landed",
    legend: { moving: "In flight", waiting: "Still on the pad", behind: "Route flown", ahead: "Route ahead" },
    ground: spaceGround,
    Vessel: Starship,
    Small: Shuttle,
    Start: Pad,
    End: RingedPlanet,
    turn: 1,
    top: [33, 21],
  },
  "quest-map": {
    heading: "Quest map",
    name: "quest map",
    chart: "Map of",
    travels: "walks the long road from home toward the",
    loose: "walking alone",
    sub: "Here be deadlines · ",
    arrived: "Arrived",
    legend: { moving: "On the road", waiting: "Still at home", behind: "Road walked", ahead: "Road ahead" },
    ground: landGround,
    Vessel: Company,
    Small: LoneWalker,
    Start: HillHouse,
    End: FireMountain,
    turn: 0,
    top: [34, 26],
  },
  "treasure-map": {
    ...fleet,
    heading: "Treasure map",
    name: "treasure map",
    chart: "Treasure map of",
    travels: "sails from its hidden anchorage toward the",
    loose: "in the rowing boat",
    arrived: "At the treasure",
    Vessel: Galleon,
    End: TreasureSpot,
    top: [63, 24],
  },
};

// "none" never draws a map; a style with an unknown picture gets the fleet map.
export const sceneOf = (p: Picture): Scene => SCENES[p as keyof typeof SCENES] ?? fleet;

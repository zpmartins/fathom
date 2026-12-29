// Small hand-made SVG/HTML charts for the progress dashboards. No chart
// library: a burn-up line chart with a crosshair, stacked progress bars,
// weekly columns, a status strip and a milestone timeline. Colours come from
// CSS variables (--viz-*) so light and dark mode each get their own steps.

import { lower } from "../naming";
import { useEffect, useState, type ReactNode } from "react";

// A callback ref and the element's width; follows the ref to a new element.
export function useWidth<T extends HTMLElement>(): [(el: T | null) => void, number] {
  const [el, setEl] = useState<T | null>(null);
  const [w, setW] = useState(600);
  useEffect(() => {
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(200, Math.floor(e.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, [el]);
  return [setEl, w];
}

export function Tooltip({ x, y, children }: { x: number; y: number; children: ReactNode }) {
  return (
    <div className="viz-tip" style={{ left: x, top: y }} role="tooltip">
      {children}
    </div>
  );
}

const fmtDay = (iso: string) =>
  new Date(iso + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short" });

function niceMax(v: number): number {
  if (v <= 5) return 5;
  const step = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * step >= v) return m * step;
  return 10 * step;
}

// -- burn-up -------------------------------------------------------------------

export type LineSeries = { name: string; color: string; values: (number | null)[] };

export function LineChart({
  dates,
  series,
  height = 220,
  unit = "",
  label,
}: {
  dates: string[];
  series: LineSeries[];
  height?: number;
  unit?: string;
  label: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  // room on the right for the longest end label ("32 all bounties")
  const longest = Math.max(0, ...series.map((s) => s.name.length));
  const pad = { l: 36, r: Math.min(130, Math.max(64, 34 + longest * 6)), t: 12, b: 24 };
  const iw = width - pad.l - pad.r;
  const ih = height - pad.t - pad.b;
  const all = series.flatMap((s) => s.values.filter((v): v is number => v !== null));
  const max = niceMax(Math.max(1, ...all));
  const n = dates.length;
  const x = (i: number) => pad.l + (n <= 1 ? 0 : (i / (n - 1)) * iw);
  const y = (v: number) => pad.t + ih - (v / max) * ih;
  const ticks = [0, max / 2, max];
  const xTicks = n > 1 ? [0, Math.floor((n - 1) / 2), n - 1] : [0];

  const path = (vals: (number | null)[]) => {
    let d = "";
    let pen = false;
    vals.forEach((v, i) => {
      if (v === null) {
        pen = false;
        return;
      }
      d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
      pen = true;
    });
    return d;
  };
  const lastIdx = (vals: (number | null)[]) => {
    for (let i = vals.length - 1; i >= 0; i--) if (vals[i] !== null) return i;
    return -1;
  };
  // end labels: nudge apart if they would collide; otherwise legend carries it
  const ends = series
    .map((s) => ({ s, i: lastIdx(s.values) }))
    .filter((e) => e.i >= 0)
    .map((e) => ({ ...e, v: e.s.values[e.i] as number, ly: y(e.s.values[e.i] as number) }));
  const collide = ends.length === 2 && Math.abs(ends[0].ly - ends[1].ly) < 14;

  function onMove(e: React.MouseEvent<SVGRectElement>) {
    const box = (e.currentTarget as SVGRectElement).getBoundingClientRect();
    const px = e.clientX - box.left;
    const i = Math.round((px / box.width) * (n - 1));
    setHover(Math.max(0, Math.min(n - 1, i)));
  }

  return (
    <div className="viz" ref={ref}>
      {series.length > 1 && (
        <div className="viz-legend">
          {series.map((s) => (
            <span key={s.name}>
              <i className="key-line" style={{ background: s.color }} />
              {s.name}
            </span>
          ))}
        </div>
      )}
      <svg width={width} height={height} role="img" aria-label={label}>
        {ticks.map((t) => (
          <g key={t}>
            <line className="viz-grid" x1={pad.l} x2={pad.l + iw} y1={y(t)} y2={y(t)} />
            <text className="viz-tick" x={pad.l - 6} y={y(t) + 4} textAnchor="end">
              {Math.round(t)}
            </text>
          </g>
        ))}
        <line className="viz-axis" x1={pad.l} x2={pad.l + iw} y1={y(0)} y2={y(0)} />
        {xTicks.map((i) => (
          <text
            key={i}
            className="viz-tick"
            x={x(i)}
            y={height - 6}
            textAnchor={i === 0 ? "start" : i === n - 1 ? "end" : "middle"}
          >
            {dates[i] ? fmtDay(dates[i]) : ""}
          </text>
        ))}
        {series.map((s, k) => (
          <g key={s.name}>
            {k === series.length - 1 && (
              <path
                d={`${path(s.values)}L${x(lastIdx(s.values))},${y(0)}L${x(s.values.findIndex((v) => v !== null))},${y(0)}Z`}
                fill={s.color}
                opacity={0.1}
              />
            )}
            <path d={path(s.values)} fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          </g>
        ))}
        {ends.map((e, k) => (
          <g key={e.s.name}>
            <circle cx={x(e.i)} cy={e.ly} r={4} fill={e.s.color} className="viz-ring" />
            {!collide || k === 0 ? (
              <text className="viz-end" x={x(e.i) + 8} y={e.ly + 4}>
                {e.v}
                {unit}
                {!collide && <tspan className="viz-tick"> {lower(e.s.name)}</tspan>}
              </text>
            ) : null}
          </g>
        ))}
        {hover !== null && (
          <g pointerEvents="none">
            <line className="viz-cross" x1={x(hover)} x2={x(hover)} y1={pad.t} y2={pad.t + ih} />
            {series.map((s) =>
              s.values[hover] !== null ? (
                <circle key={s.name} cx={x(hover)} cy={y(s.values[hover] as number)} r={4} fill={s.color} className="viz-ring" />
              ) : null,
            )}
          </g>
        )}
        <rect
          x={pad.l}
          y={pad.t}
          width={Math.max(1, iw)}
          height={ih}
          fill="transparent"
          onMouseMove={onMove}
          onMouseLeave={() => setHover(null)}
        />
      </svg>
      {hover !== null && (
        <Tooltip x={Math.min(x(hover) + 12, width - 160)} y={pad.t}>
          <div className="tip-head">{fmtDay(dates[hover])}</div>
          {series.map((s) => (
            <div key={s.name} className="tip-row">
              <i className="key-dot" style={{ background: s.color }} />
              <span>{s.name}</span>
              <b>{s.values[hover] ?? "–"}</b>
            </div>
          ))}
        </Tooltip>
      )}
    </div>
  );
}

// -- progress bar (stacked: done | open | overdue) -----------------------------

export function ProgressBar({
  done,
  open,
  overdue,
  max,
  title,
}: {
  done: number;
  open: number;
  overdue: number;
  max: number;
  title: string;
}) {
  const [tip, setTip] = useState<{ x: number; y: number } | null>(null);
  const total = done + open + overdue;
  const pct = (v: number) => `${(v / Math.max(1, max)) * 100}%`;
  return (
    <div
      className="pbar"
      onMouseMove={(e) => {
        const b = e.currentTarget.getBoundingClientRect();
        setTip({ x: Math.min(e.clientX - b.left + 12, b.width - 150), y: 22 });
      }}
      onMouseLeave={() => setTip(null)}
      aria-label={`${title}: ${done} of ${total} done, ${overdue} overdue`}
    >
      <div className="pbar-track">
        {done > 0 && <span className="seg done" style={{ width: pct(done) }} />}
        {open > 0 && <span className="seg open" style={{ width: pct(open) }} />}
        {overdue > 0 && <span className="seg overdue" style={{ width: pct(overdue) }} />}
      </div>
      <span className="pbar-end">{total ? `${Math.round((done / total) * 100)}%` : "–"}</span>
      {tip && (
        <Tooltip x={tip.x} y={tip.y}>
          <div className="tip-head">{title}</div>
          <div className="tip-row"><i className="key-dot done" /><span>Done</span><b>{done}</b></div>
          <div className="tip-row"><i className="key-dot open" /><span>Open</span><b>{open}</b></div>
          <div className="tip-row"><i className="key-dot overdue" /><span>Overdue</span><b>{overdue}</b></div>
        </Tooltip>
      )}
    </div>
  );
}

export function BarLegend() {
  return (
    <div className="viz-legend">
      <span><i className="key-dot done" />Done</span>
      <span><i className="key-dot open" />Open</span>
      <span><i className="key-dot overdue" />Overdue</span>
    </div>
  );
}

// -- weekly columns ------------------------------------------------------------

export function Columns({
  bars,
  height = 160,
  label,
}: {
  bars: { label: string; value: number; current?: boolean }[];
  height?: number;
  label: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const pad = { l: 28, r: 8, t: 18, b: 22 };
  const iw = width - pad.l - pad.r;
  const ih = height - pad.t - pad.b;
  const max = niceMax(Math.max(1, ...bars.map((b) => b.value)));
  const band = iw / Math.max(1, bars.length);
  const bw = Math.min(24, band - 2);
  const y = (v: number) => pad.t + ih - (v / max) * ih;
  return (
    <div className="viz" ref={ref}>
      <svg width={width} height={height} role="img" aria-label={label}>
        {[0, max].map((t) => (
          <g key={t}>
            <line className="viz-grid" x1={pad.l} x2={pad.l + iw} y1={y(t)} y2={y(t)} />
            <text className="viz-tick" x={pad.l - 6} y={y(t) + 4} textAnchor="end">{t}</text>
          </g>
        ))}
        {bars.map((b, i) => {
          const cx = pad.l + band * i + band / 2;
          const h = (b.value / max) * ih;
          const top = pad.t + ih - h;
          const r = Math.min(4, h);
          return (
            <g key={i} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              <rect x={pad.l + band * i} y={pad.t} width={band} height={ih} fill="transparent" />
              {h > 0 && (
                <path
                  className={b.current ? "col current" : "col"}
                  d={`M${cx - bw / 2},${pad.t + ih}V${top + r}Q${cx - bw / 2},${top} ${cx - bw / 2 + r},${top}H${cx + bw / 2 - r}Q${cx + bw / 2},${top} ${cx + bw / 2},${top + r}V${pad.t + ih}Z`}
                />
              )}
              {(b.current || hover === i || i === bars.length - 1) && b.value > 0 && (
                <text className="viz-end" x={cx} y={top - 4} textAnchor="middle">{b.value}</text>
              )}
              {(i % Math.ceil(bars.length / 6) === 0 || i === bars.length - 1) && (
                <text className="viz-tick" x={cx} y={height - 6} textAnchor="middle">{b.label}</text>
              )}
            </g>
          );
        })}
        <line className="viz-axis" x1={pad.l} x2={pad.l + iw} y1={y(0)} y2={y(0)} />
      </svg>
      {hover !== null && (
        <Tooltip x={Math.min(pad.l + band * hover + band, width - 150)} y={pad.t}>
          <div className="tip-head">Week of {bars[hover].label}</div>
          <div className="tip-row"><i className="key-dot done" /><span>Done</span><b>{bars[hover].value}</b></div>
        </Tooltip>
      )}
    </div>
  );
}

// -- status strip --------------------------------------------------------------

export type Status = "green" | "amber" | "red";

export function StatusIcon({ status }: { status: Status | null }) {
  if (!status) return <span className="sicon none" aria-hidden>·</span>;
  const glyph = { green: "✓", amber: "!", red: "✕" }[status];
  return <span className={`sicon ${status}`} aria-hidden>{glyph}</span>;
}

export function StatusStrip({
  dates,
  rows,
  names,
}: {
  dates: string[];
  rows: { key: string; label: string; values: (Status | null)[]; onClick?: () => void }[];
  names: Record<Status, string>;
}) {
  const [tip, setTip] = useState<{ x: number; y: number; text: string; s: Status | null } | null>(null);
  return (
    <div className="viz strip">
      <div className="viz-legend">
        {(["green", "amber", "red"] as Status[]).map((s) => (
          <span key={s}><StatusIcon status={s} />{names[s]}</span>
        ))}
      </div>
      {rows.map((r) => (
        <div className="strip-row" key={r.key}>
          <button className="linkish strip-label" onClick={r.onClick} title={r.label}>{r.label}</button>
          <div
            className="strip-cells"
            onMouseLeave={() => setTip(null)}
            style={{ gridTemplateColumns: `repeat(${dates.length}, 1fr)` }}
          >
            {r.values.map((v, i) => (
              <span
                key={i}
                className={`cell ${v ?? "none"}`}
                onMouseEnter={(e) => {
                  const host = (e.currentTarget.parentElement?.parentElement?.parentElement as HTMLElement).getBoundingClientRect();
                  const b = e.currentTarget.getBoundingClientRect();
                  setTip({
                    x: Math.min(b.left - host.left + 10, host.width - 170),
                    y: b.bottom - host.top + 4,
                    text: `${r.label} · ${fmtDay(dates[i])}`,
                    s: v,
                  });
                }}
              />
            ))}
          </div>
        </div>
      ))}
      <div className="strip-row axis">
        <span />
        <div className="strip-axis">
          <span>{dates[0] && fmtDay(dates[0])}</span>
          <span>{dates.length && fmtDay(dates[dates.length - 1])}</span>
        </div>
      </div>
      {tip && (
        <Tooltip x={tip.x} y={tip.y}>
          <div className="tip-head">{tip.text}</div>
          <div className="tip-row"><StatusIcon status={tip.s} /><span>{tip.s ? names[tip.s] : "No page yet"}</span></div>
        </Tooltip>
      )}
    </div>
  );
}

// -- milestones ----------------------------------------------------------------

export function Milestones({
  items,
  today,
}: {
  items: { name: string; date: string }[];
  today: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  if (!items.length) return <div ref={ref} className="muted">None set.</div>;
  const t = (iso: string) => new Date(iso + "T00:00:00").getTime();
  const days = [...items.map((m) => t(m.date)), t(today)];
  const lo = Math.min(...days) - 7 * 864e5;
  const hi = Math.max(...days) + 7 * 864e5;
  const pad = 16;
  const x = (iso: string) => pad + ((t(iso) - lo) / (hi - lo)) * (width - 2 * pad);
  const h = 32 + items.length * 22;
  return (
    <div className="viz" ref={ref}>
      <svg width={width} height={h} role="img" aria-label="Milestones">
        <line className="viz-axis" x1={pad} x2={width - pad} y1={20} y2={20} />
        <line className="viz-today" x1={x(today)} x2={x(today)} y1={8} y2={h - 4} />
        <text className="viz-tick" x={x(today)} y={10} textAnchor="middle">today</text>
        {items.map((m, i) => {
          const past = m.date < today;
          const cx = x(m.date);
          const ty = 40 + i * 22;
          const right = cx < width * 0.6;
          return (
            <g key={m.name + m.date}>
              <line className="viz-grid" x1={cx} x2={cx} y1={20} y2={ty - 4} />
              <circle cx={cx} cy={20} r={5} className={past ? "ms past viz-ring" : "ms viz-ring"} />
              <text className="viz-label" x={right ? cx + 6 : cx - 6} y={ty} textAnchor={right ? "start" : "end"}>
                {m.name} <tspan className="viz-tick">{fmtDay(m.date)}</tspan>
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export function Tile({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) {
  return (
    <div className="tile">
      <div className="tile-label">{label}</div>
      <div className={typeof value === "string" && value.length > 8 ? "tile-value text" : "tile-value"} title={typeof value === "string" ? value : undefined}>
        {value}
      </div>
      {sub && <div className="tile-sub">{sub}</div>}
    </div>
  );
}

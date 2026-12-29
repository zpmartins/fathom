// Progress dashboards (F-006): every initiative at once, one initiative, or
// one platform. Progress is tasks done out of tasks tagged
// (#initiative/<slug>, #platform/<slug>); the history comes from the vault's
// git log, so it needs no extra bookkeeping. Communities (F-023: communities
// of practice, guilds, recurring forums) have no progress or status: their
// view shows who takes part, how often they meet, their meetings and open
// tasks (#community/<slug>).

import { PublishCard } from "../components/PublishCard";
import { useEffect, useMemo, useState } from "react";
import { api, type WorklogFilter } from "../api";
import { CodeCard } from "../components/codeCard";
import {
  BarLegend,
  Columns,
  LineChart,
  Milestones,
  ProgressBar,
  StatusIcon,
  StatusStrip,
  Tile,
  type Status,
} from "../components/charts";
import { Files } from "../components/Files";
import { WorklogCard } from "../components/worklog";
import { FleetLegend, FleetMap } from "../components/fleetmap";
import { sceneOf } from "../components/mapscenes";
import { lower, useNames, type Names } from "../naming";

type Task = {
  id: string;
  text: string;
  done: boolean;
  owner: string | null;
  due: string | null;
  path: string;
  initiatives: string[];
  platforms: string[];
  communities?: string[];
};
type TaskSplit = { done: Task[]; open: Task[] };
type ScopeRow = {
  platform: string;
  title: string;
  listed: boolean;
  state: "not-started" | "in-progress" | "closed";
  explicit: boolean;
  done: number;
  total: number;
  contacts: string[];
  tasks: TaskSplit;
};
type Base = {
  stem: string;
  title: string;
  path: string;
  status: Status | null;
  status_reason: string | null;
  status_date: string | null;
  trend: "up" | "flat" | "down" | null;
  goal: string | null;
  top_risk: string | null;
  decisions?: Decision[];
};
type Decision = { date: string | null; text: string; page: string; origin: "meeting" | "log" };
type Initiative = Base & {
  phase: "planned" | "active" | "closed";
  next_milestone: string | null;
  milestones: { name: string; date: string }[];
  scope: ScopeRow[];
  no_platform: TaskSplit;
};
type Platform = Base & {
  team: { person: string; role: string | null }[];
  technologies: string[];
  initiatives: { stem: string; title: string; phase: string; status: Status | null; state: ScopeRow["state"]; done: number; total: number }[];
  open_tasks: number;
  tasks: TaskSplit;
};
type Community = {
  stem: string;
  title: string;
  path: string;
  purpose: string | null;
  phase: "planned" | "active" | "closed";
  format: string | null;
  cadence: string | null;
  members: { person: string; role: string | null; host?: boolean }[];
  topics: string[];
  channels: string[];
  last_met: string | null;
  meetings: { stem: string; date: string | null; title?: string }[];
  open_tasks: number;
  tasks: TaskSplit;
  decisions?: Decision[];
};
type Series = { counts: ([number, number] | null)[]; status: (Status | null)[] };
type Dash = {
  today: string;
  initiatives: Initiative[];
  platforms: Platform[];
  communities?: Community[];
  history: {
    dates: string[];
    overall: ([number, number] | null)[];
    initiatives: Record<string, Series>;
    platforms: Record<string, Series>;
  };
};

type View =
  | { kind: "all" }
  | { kind: "initiative"; stem: string }
  | { kind: "platform"; stem: string }
  | { kind: "community"; stem: string };

const RANGES = [
  { days: 30, label: "30 days" },
  { days: 90, label: "90 days" },
  { days: 180, label: "6 months" },
];

// -- helpers ---------------------------------------------------------------------

function tasksOf(i: Initiative): Task[] {
  const seen = new Map<string, Task>();
  for (const r of i.scope) for (const t of [...r.tasks.done, ...r.tasks.open]) seen.set(t.id, t);
  for (const t of [...i.no_platform.done, ...i.no_platform.open]) seen.set(t.id, t);
  return [...seen.values()];
}

function split(tasks: Task[], today: string) {
  const done = tasks.filter((t) => t.done).length;
  const overdue = tasks.filter((t) => !t.done && t.due && t.due < today).length;
  return { done, overdue, open: tasks.length - done - overdue, total: tasks.length };
}

// Done at index i; before the first commit, the first known count (so tasks
// already done when the history starts don't look like this week's work).
function doneAt(counts: ([number, number] | null)[], i: number): number {
  const first = counts.find((c) => c !== null);
  return (counts[Math.max(0, i)] ?? first)?.[0] ?? 0;
}

function doneIn(counts: ([number, number] | null)[], from: number, to: number): number {
  const end = counts.length - 1;
  return Math.max(0, doneAt(counts, end - from) - doneAt(counts, end - to));
}

function weekly(dates: string[], counts: ([number, number] | null)[]) {
  // weeks ending today, oldest first
  const out: { label: string; value: number; current?: boolean }[] = [];
  for (let end = dates.length - 1; end - 7 >= 0; end -= 7) {
    const a = doneAt(counts, end);
    const b = doneAt(counts, end - 7);
    const d = new Date(dates[end - 6] + "T00:00:00");
    out.unshift({
      label: d.toLocaleDateString(undefined, { day: "numeric", month: "short" }),
      value: Math.max(0, a - b),
    });
  }
  if (out.length) out[out.length - 1].current = true;
  return out;
}

function burnSeries(counts: ([number, number] | null)[], n: Names) {
  return [
    { name: `All ${lower(n.tasks)}`, color: "var(--viz-scope)", values: counts.map((c) => (c ? c[1] : null)) },
    { name: "Done", color: "var(--viz-done)", values: counts.map((c) => (c ? c[0] : null)) },
  ];
}

const TREND = { up: "↗ improving", flat: "→ steady", down: "↘ worsening" };

// Decisions from tagged meetings and the decision log, newest first.
function Decisions({ items, n, onOpenPage }: { items?: Decision[]; n: Names; onOpenPage: (p: string) => void }) {
  const [all, setAll] = useState(false);
  const list = items ?? [];
  const shown = all ? list : list.slice(0, 8);
  return (
    <section className="card decisions-card">
      <h3>
        {n.decisions} <span className="muted small">{list.length || ""}</span>
      </h3>
      {list.length === 0 ? (
        <div className="muted">
          None yet. Decisions in its meeting notes show here, and so do the ones you capture as <code>decision: …</code>.
        </div>
      ) : (
        <ul className="plain decision-list">
          {shown.map((d, i) => (
            <li key={i}>
              <span className="muted small">{d.date ? fmtDue(d.date) : "undated"}</span> {d.text}{" "}
              <button
                className="linkish small"
                onClick={() => onOpenPage(d.origin === "meeting" ? `wiki/meetings/${d.page}.md` : "wiki/decisions.md")}
              >
                {d.origin === "meeting" ? lower(n.meeting) : "log"}
              </button>
            </li>
          ))}
        </ul>
      )}
      {list.length > 8 && (
        <button className="linkish small" onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${list.length}`}
        </button>
      )}
    </section>
  );
}

function StatusBadge({ status, names }: { status: Status | null; names: Names }) {
  if (!status) return <span className="sbadge muted">no status</span>;
  return (
    <span className="sbadge">
      <StatusIcon status={status} />
      {names.status[status]}
    </span>
  );
}

function fmtDue(due: string | null) {
  if (!due) return "";
  return new Date(due + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

function TaskTable({ tasks, today, names, showWhere }: { tasks: Task[]; today: string; names: Names; showWhere?: (t: Task) => string }) {
  if (!tasks.length) return <div className="muted">Nothing open.</div>;
  const sorted = [...tasks].sort((a, b) => (a.due ?? "9999").localeCompare(b.due ?? "9999"));
  return (
    <table className="dtable">
      <thead>
        <tr>
          <th>{names.task}</th>
          <th>{names.owner}</th>
          {showWhere && <th>Where</th>}
          <th>Due</th>
        </tr>
      </thead>
      <tbody>
        {sorted.map((t) => {
          const late = !!t.due && t.due < today;
          return (
            <tr key={t.id}>
              <td>{t.text}</td>
              <td className="muted">{t.owner ?? "–"}</td>
              {showWhere && <td className="muted">{showWhere(t)}</td>}
              <td className={late ? "late" : t.due === today ? "due-today" : ""}>
                {late && <span className="sicon red" aria-hidden>!</span>}
                {fmtDue(t.due)}
                {late ? " · overdue" : t.due === today ? " · today" : ""}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

// -- screen -----------------------------------------------------------------------

export function Dashboard({ onOpenPage, onOpenWorklog }: { onOpenPage: (path: string) => void; onOpenWorklog?: (f: WorklogFilter) => void }) {
  const n = useNames();
  const [days, setDays] = useState(90);
  const [data, setData] = useState<Dash | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<View>({ kind: "all" });

  useEffect(() => {
    let live = true;
    api<Dash>(`/dashboard?days=${days}`)
      .then((d) => live && (setData(d), setError(null)))
      .catch((e) => live && setError((e as Error).message));
    return () => {
      live = false;
    };
  }, [days]);

  const value = view.kind === "all" ? "all" : `${view.kind}:${view.stem}`;

  return (
    <div className="page dash">
      <div className="dash-bar">
        <h2>{n.dashboard}</h2>
        <select
          aria-label="What to show"
          value={value}
          onChange={(e) => {
            const v = e.target.value;
            if (v === "all") setView({ kind: "all" });
            else {
              const at = v.indexOf(":");
              setView({ kind: v.slice(0, at) as "initiative" | "platform" | "community", stem: v.slice(at + 1) });
            }
          }}
        >
          <option value="all">{n.overview}</option>
          <optgroup label={n.initiatives}>
            {data?.initiatives.map((i) => (
              <option key={i.stem} value={`initiative:${i.stem}`}>{i.title}</option>
            ))}
          </optgroup>
          <optgroup label={n.platforms}>
            {data?.platforms.map((p) => (
              <option key={p.stem} value={`platform:${p.stem}`}>{p.title}</option>
            ))}
          </optgroup>
          {(data?.communities?.length ?? 0) > 0 && (
            <optgroup label={n.communities}>
              {data?.communities?.map((c) => (
                <option key={c.stem} value={`community:${c.stem}`}>{c.title}</option>
              ))}
            </optgroup>
          )}
        </select>
        <div className="seg-control" role="group" aria-label="Time range">
          {RANGES.map((r) => (
            <button key={r.days} className={days === r.days ? "on" : ""} onClick={() => setDays(r.days)}>
              {r.label}
            </button>
          ))}
        </div>
      </div>
      {error && <div className="error">{error}</div>}
      {!data && !error && <div className="empty">Loading…</div>}
      {data && view.kind === "all" && <Overview d={data} n={n} setView={setView} />}
      {data && view.kind === "initiative" && (
        <InitiativeView d={data} n={n} stem={view.stem} setView={setView} onOpenPage={onOpenPage} onOpenWorklog={onOpenWorklog} />
      )}
      {data && view.kind === "platform" && (
        <PlatformView d={data} n={n} stem={view.stem} setView={setView} onOpenPage={onOpenPage} onOpenWorklog={onOpenWorklog} />
      )}
      {data && view.kind === "community" && (
        <CommunityView d={data} n={n} stem={view.stem} setView={setView} onOpenPage={onOpenPage} onOpenWorklog={onOpenWorklog} />
      )}
    </div>
  );
}

type Props = { d: Dash; n: Names; setView: (v: View) => void };

function Overview({ d, n, setView }: Props) {
  const today = d.today;
  const active = d.initiatives.filter((i) => i.phase !== "closed");
  const rows = useMemo(
    () => d.initiatives.map((i) => ({ i, s: split(tasksOf(i), today) })),
    [d, today],
  );
  // each task once, even when it is tagged with two initiatives
  const all = split([...new Map(d.initiatives.flatMap(tasksOf).map((t) => [t.id, t])).values()], today);
  const mix = { green: 0, amber: 0, red: 0 };
  active.forEach((i) => i.status && mix[i.status]++);
  const counts = d.history.overall;
  const last7 = doneIn(counts, 0, 7);
  const prev7 = doneIn(counts, 7, 14);
  const max = Math.max(1, ...rows.map((r) => r.s.total));
  const platMax = Math.max(1, ...d.platforms.map((p) => d.history.platforms[p.stem]?.counts.at(-1)?.[1] ?? 0));

  if (!d.initiatives.length)
    return (
      <>
        <div className="empty">
          No {lower(n.initiatives)} yet. Ask in {n.chat} to start one, or run <code>fathom demo</code> to see
          an example.
        </div>
        <CommunitiesCard d={d} n={n} setView={setView} />
      </>
    );

  return (
    <>
      <div className="tiles">
        <Tile
          label={`Active ${lower(n.initiatives)}`}
          value={active.length}
          sub={
            <span className="mix">
              {(["green", "amber", "red"] as Status[]).map((s) => (
                <span key={s} title={n.status[s]}>
                  <StatusIcon status={s} />
                  {mix[s]} {lower(n.status[s])}
                </span>
              ))}
            </span>
          }
        />
        <Tile
          label={`${n.tasks} done`}
          value={all.total ? `${Math.round((all.done / all.total) * 100)}%` : "–"}
          sub={`${all.done} of ${all.total}`}
        />
        <Tile
          label="Done in the last 7 days"
          value={last7}
          sub={
            <span className={last7 >= prev7 ? "delta up" : "delta down"}>
              {last7 >= prev7 ? "▲" : "▼"} {Math.abs(last7 - prev7)} vs the week before ({prev7})
            </span>
          }
        />
        <Tile label="Overdue" value={all.overdue} sub={all.overdue ? `open ${lower(n.tasks)} past their date` : "nothing late"} />
      </div>

      <section className="card">
        <h3>Progress by {lower(n.initiative)}</h3>
        <BarLegend />
        <div className="bars">
          {rows.map(({ i, s }) => (
            <div className="bar-row" key={i.stem}>
              <button className="linkish bar-name" onClick={() => setView({ kind: "initiative", stem: i.stem })}>
                {i.title}
                <span className="bar-meta">
                  <StatusBadge status={i.status} names={n} />
                  {i.phase !== "active" && <span className="phase">{n.phase[i.phase]}</span>}
                </span>
              </button>
              <ProgressBar done={s.done} open={s.open} overdue={s.overdue} max={max} title={i.title} />
            </div>
          ))}
        </div>
        <details className="as-table">
          <summary>Show as a table</summary>
          <table className="dtable">
            <thead>
              <tr><th>{n.initiative}</th><th>Status</th><th>Done</th><th>Open</th><th>Overdue</th><th>Total</th></tr>
            </thead>
            <tbody>
              {rows.map(({ i, s }) => (
                <tr key={i.stem}>
                  <td>{i.title}</td><td>{i.status ? n.status[i.status] : "–"}</td>
                  <td>{s.done}</td><td>{s.open}</td><td>{s.overdue}</td><td>{s.total}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      </section>

      <div className="grid-2">
        <section className="card">
          <h3>{n.tasks} over time</h3>
          <p className="muted small">All {lower(n.tasks)} across the {lower(n.initiatives)}, and how many are done. The gap is the work left.</p>
          <LineChart dates={d.history.dates} series={burnSeries(counts, n)} label={`${n.tasks} over time`} />
        </section>
        <section className="card">
          <h3>Done per week</h3>
          <p className="muted small">{n.tasks} ticked off each week, the latest week on the right.</p>
          <Columns bars={weekly(d.history.dates, counts)} label="Done per week" />
        </section>
      </div>

      <section className="card">
        <h3>Status over time</h3>
        <StatusStrip
          dates={d.history.dates}
          names={n.status}
          rows={d.initiatives.map((i) => ({
            key: i.stem,
            label: i.title,
            values: d.history.initiatives[i.stem]?.status ?? [],
            onClick: () => setView({ kind: "initiative", stem: i.stem }),
          }))}
        />
      </section>

      <section className="card">
        <h3>Progress by {lower(n.platform)}</h3>
        <p className="muted small">{n.tasks} tagged to each {lower(n.platform)}, across all {lower(n.initiatives)}.</p>
        <div className="bars">
          {d.platforms.map((p) => {
            const c = d.history.platforms[p.stem]?.counts.at(-1) ?? [0, 0];
            return (
              <div className="bar-row" key={p.stem}>
                <button className="linkish bar-name" onClick={() => setView({ kind: "platform", stem: p.stem })}>
                  {p.title}
                  <span className="bar-meta"><StatusBadge status={p.status} names={n} /></span>
                </button>
                <ProgressBar done={c[0]} open={c[1] - c[0]} overdue={0} max={platMax} title={p.title} />
              </div>
            );
          })}
        </div>
      </section>

      <CommunitiesCard d={d} n={n} setView={setView} />
    </>
  );
}

function ago(day: string | null, today: string): string {
  if (!day) return "no meeting notes yet";
  const days = Math.round((Date.parse(today + "T00:00:00") - Date.parse(day + "T00:00:00")) / 86_400_000);
  const when = days <= 0 ? "today" : days === 1 ? "yesterday" : days < 14 ? `${days} days ago` : `${Math.round(days / 7)} weeks ago`;
  return `${fmtDue(day)} · ${when}`;
}

// The communities (communities of practice, guilds, recurring forums), on the
// overview: how often each meets, when it last did, who and what is open.
function CommunitiesCard({ d, n, setView }: Props) {
  const list = (d.communities ?? []).filter((c) => c.phase !== "closed");
  return (
    <section className="card communities-card">
      <h3>{n.communities}</h3>
      <p className="muted small">{n.communities_hint}. No progress or status here: who takes part, how often they meet and what is still open.</p>
      {list.length === 0 ? (
        <div className="muted">
          None yet. Ask in {n.chat} to start a page for one (“set up a page for the architecture
          community of practice”), or add one under <code>wiki/communities/</code>.
        </div>
      ) : (
        <div className="community-grid">
          {list.map((c) => {
            const late = c.tasks.open.filter((t) => t.due && t.due < d.today).length;
            return (
              <button key={c.stem} className="community-tile" onClick={() => setView({ kind: "community", stem: c.stem })}>
                <span className="community-name">{c.title}</span>
                {c.cadence && <span className="muted small">{n.cadence}: {c.cadence}</span>}
                <span className="muted small">{n.last_met}: {ago(c.last_met, d.today)}</span>
                <span className="community-facts small">
                  <span>{c.members.length} {lower(n.members)}</span>
                  <span>{c.open_tasks} open {lower(n.tasks)}</span>
                  {late > 0 && <span className="late">{late} overdue</span>}
                  {c.phase === "planned" && <span className="phase">{n.phase.planned}</span>}
                </span>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}

function CommunityView({ d, n, stem, onOpenPage, onOpenWorklog }: Props & { stem: string; onOpenPage: (p: string) => void; onOpenWorklog?: (f: WorklogFilter) => void }) {
  const c = (d.communities ?? []).find((x) => x.stem === stem);
  if (!c) return <div className="empty">Not found.</div>;
  const today = d.today;
  const open = c.tasks.open;
  const overdue = open.filter((t) => t.due && t.due < today).length;
  const meetingPath = (m: { stem: string }) => `wiki/meetings/${m.stem}.md`;
  const host = c.members.find((m) => m.host);
  return (
    <>
      <section className="card dash-head">
        <div className="card-title">
          <span className="kind">{n.community}</span>
          <h2>{c.title}</h2>
          {c.format && <span className="muted">{c.format}</span>}
          {c.phase !== "active" && <span className="phase">{n.phase[c.phase]}</span>}
          <span className="spacer" />
          <button onClick={() => onOpenPage(c.path)}>Open page</button>
        </div>
        {c.purpose && <p>{c.purpose}</p>}
        <p className="muted">
          {c.cadence && <>{n.cadence}: {c.cadence}</>}
          {c.cadence && host && " · "}
          {host && <>{n.host}: {host.person}</>}
        </p>
      </section>
      <div className="tiles">
        <Tile label={n.members} value={c.members.length} sub={c.members.slice(0, 3).map((m) => m.person.split(/\s+/)[0]).join(", ")} />
        <Tile label={n.last_met} value={c.last_met ? fmtDue(c.last_met) : "–"} sub={c.last_met ? ago(c.last_met, today).split(" · ")[1] : "no meeting notes yet"} />
        <Tile label={n.meetings} value={c.meetings.length} sub="with notes" />
        <Tile label={`Open ${lower(n.tasks)}`} value={open.length} sub={overdue ? <span className="late">{overdue} overdue</span> : "nothing late"} />
      </div>
      <div className="grid-2">
        <section className="card">
          <h3>{n.members}</h3>
          {c.members.length === 0 && <div className="muted">No one listed yet.</div>}
          <div className="crew">
            {c.members.map((m) => (
              <div key={m.person} className="crew-member">
                <span className="avatar" aria-hidden>{m.person.split(/\s+/).map((w) => w[0]).slice(0, 2).join("")}</span>
                <div>
                  <div>{m.person}</div>
                  <div className="muted small">{m.host ? [n.host, ...(m.role ?? "").split(", ").filter((r) => r && r !== "host")].join(", ") : m.role ?? ""}</div>
                </div>
              </div>
            ))}
          </div>
          {c.topics.length > 0 && (
            <>
              <h4>Topics</h4>
              <div className="chips">
                {c.topics.map((t) => <span key={t} className="pill comm">{t}</span>)}
              </div>
            </>
          )}
          {c.channels.length > 0 && (
            <>
              <h4>Where it talks</h4>
              <ul className="plain small">{c.channels.map((ch) => <li key={ch}>{ch}</li>)}</ul>
            </>
          )}
        </section>
        <section className="card">
          <h3>{n.meetings}</h3>
          {c.meetings.length === 0 && (
            <div className="muted">
              No meeting notes yet. A meeting page that names it (<code>communities: ["[[{c.stem}]]"]</code>) shows here.
            </div>
          )}
          <ul className="plain meeting-list">
            {c.meetings.slice(0, 10).map((m) => (
              <li key={m.stem}>
                <span className="muted small">{m.date ? fmtDue(m.date) : "undated"}</span>{" "}
                <button className="linkish" onClick={() => onOpenPage(meetingPath(m))}>{m.title ?? m.stem}</button>
              </li>
            ))}
          </ul>
          {c.meetings.length > 10 && <div className="muted small">and {c.meetings.length - 10} earlier</div>}
        </section>
      </div>
      <section className="card">
        <h3>Open {lower(n.tasks)}</h3>
        <TaskTable tasks={open} today={today} names={n} />
        {c.tasks.done.length > 0 && (
          <details className="as-table">
            <summary>Done ({c.tasks.done.length})</summary>
            <ul className="done-list">
              {c.tasks.done.map((t) => (
                <li key={t.id}>✓ {t.text} <span className="muted">· {t.owner ?? ""}</span></li>
              ))}
            </ul>
          </details>
        )}
      </section>
      <Decisions items={c.decisions} n={n} onOpenPage={onOpenPage} />
      <PublishCard page={`wiki/communities/${stem}.md`} />
      <Files kind="community" stem={c.stem} title={c.title} n={n} onOpenPage={onOpenPage} />
      <WorklogCard filter={{ community: c.stem }} title={c.title} n={n} onOpenPage={onOpenPage} onOpenWorklog={onOpenWorklog} />
    </>
  );
}

function Header({ b, n, kind, onOpenPage, extra }: { b: Base; n: Names; kind: string; onOpenPage: (p: string) => void; extra?: React.ReactNode }) {
  return (
    <section className="card dash-head">
      <div className="card-title">
        <span className="kind">{kind}</span>
        <h2>{b.title}</h2>
        <StatusBadge status={b.status} names={n} />
        {b.trend && <span className="muted">{TREND[b.trend]}</span>}
        {extra}
        <span className="spacer" />
        <button onClick={() => onOpenPage(b.path)}>Open page</button>
      </div>
      {b.goal && <p><b>{n.goal}:</b> {b.goal}</p>}
      {b.status_reason && (
        <p className="muted">
          {b.status_reason}
          {b.status_date && <> · {fmtDue(b.status_date)}</>}
        </p>
      )}
      {b.top_risk && <p className="risk"><span className="sicon amber" aria-hidden>!</span> {b.top_risk}</p>}
    </section>
  );
}

function InitiativeView({ d, n, stem, setView, onOpenPage, onOpenWorklog }: Props & { stem: string; onOpenPage: (p: string) => void; onOpenWorklog?: (f: WorklogFilter) => void }) {
  const map = n.picture !== "none";
  const scene = sceneOf(n.picture);
  const i = d.initiatives.find((x) => x.stem === stem);
  if (!i) return <div className="empty">Not found.</div>;
  const today = d.today;
  const tasks = tasksOf(i);
  const s = split(tasks, today);
  const counts = d.history.initiatives[stem]?.counts ?? [];
  const last7 = doneIn(counts, 0, 7);
  const max = Math.max(1, ...i.scope.map((r) => r.total), i.no_platform.done.length + i.no_platform.open.length);
  const title = (slug: string) => d.platforms.find((p) => p.stem === slug)?.title ?? slug;
  // a scope row can name a platform that has no page yet: nothing to open then
  const hasPage = (slug: string) => d.platforms.some((p) => p.stem === slug);
  const next = i.milestones.find((m) => m.date >= today);

  const byPlatform = (
    <section className="card">
      <h3>By {lower(n.platform)}</h3>
      <BarLegend />
      <div className="bars">
        {i.scope.map((r) => {
          const rs = split([...r.tasks.done, ...r.tasks.open], today);
          return (
            <div className="bar-row" key={r.platform}>
              {hasPage(r.platform) ? (
                <button className="linkish bar-name" onClick={() => setView({ kind: "platform", stem: r.platform })}>
                  {r.title}
                  <span className="bar-meta"><span className={`state ${r.state}`}>{n.state[r.state]}</span>{r.explicit && <span className="muted small"> (set)</span>}</span>
                </button>
              ) : (
                <span className="bar-name">
                  <b>{r.title}</b>
                  <span className="bar-meta"><span className={`state ${r.state}`}>{n.state[r.state]}</span>{r.explicit && <span className="muted small"> (set)</span>}</span>
                </span>
              )}
              <ProgressBar done={rs.done} open={rs.open} overdue={rs.overdue} max={max} title={r.title} />
            </div>
          );
        })}
        {i.no_platform.done.length + i.no_platform.open.length > 0 && (() => {
          const rs = split([...i.no_platform.done, ...i.no_platform.open], today);
          return (
            <div className="bar-row">
              <span className="bar-name muted">No {lower(n.platform)}</span>
              <ProgressBar done={rs.done} open={rs.open} overdue={rs.overdue} max={max} title={`No ${lower(n.platform)}`} />
            </div>
          );
        })()}
      </div>
    </section>
  );
  const last = i.milestones.at(-1);
  const fleet = (
    <section className="card">
      <h3>{scene.heading}</h3>
      <p className="muted small">
        Each {lower(n.platform)} {scene.travels} {lower(n.goal)}. How far it has come is the share of
        its {lower(n.tasks)} done.
      </p>
      <FleetLegend n={n} />
      <FleetMap
        n={n}
        title={`${scene.chart} ${i.title}`}
        label={`${i.title}: ${scene.name}`}
        port={last?.name ?? n.goal}
        portSub={last ? `${n.goal} · ${fmtDue(last.date)}` : undefined}
        ships={[
          ...i.scope.map((r) => {
            const rs = split([...r.tasks.done, ...r.tasks.open], today);
            return {
              key: r.platform,
              title: r.title,
              sub: n.state[r.state],
              done: rs.done,
              open: rs.open,
              overdue: rs.overdue,
              onClick: hasPage(r.platform) ? () => setView({ kind: "platform", stem: r.platform }) : undefined,
            };
          }),
          ...(i.no_platform.done.length + i.no_platform.open.length > 0
            ? [(() => {
                const rs = split([...i.no_platform.done, ...i.no_platform.open], today);
                return { key: "_none", title: `No ${lower(n.platform)}`, sub: scene.loose, dinghy: true, done: rs.done, open: rs.open, overdue: rs.overdue };
              })()]
            : []),
        ]}
      />
    </section>
  );

  return (
    <>
      <Header
        b={i}
        n={n}
        kind={n.initiative}
        onOpenPage={onOpenPage}
        extra={<span className="phase">{n.phase[i.phase]}</span>}
      />
      <div className="tiles">
        <Tile label="Complete" value={s.total ? `${Math.round((s.done / s.total) * 100)}%` : "–"} sub={`${s.done} of ${s.total} ${lower(n.tasks)}`} />
        <Tile label="Done in the last 7 days" value={last7} />
        <Tile label="Overdue" value={s.overdue} />
        <Tile label={n.next_milestone} value={next?.name ?? "–"} sub={next && fmtDue(next.date)} />
      </div>
      {map && fleet}
      <div className="grid-2">
        <section className="card">
          <h3>{n.tasks} over time</h3>
          <LineChart dates={d.history.dates} series={burnSeries(counts, n)} label={`${i.title}: ${n.tasks} over time`} />
        </section>
        {map ? (
          <section className="card">
            <h3>{n.milestones}</h3>
            <Milestones items={i.milestones} today={today} />
          </section>
        ) : (
          byPlatform
        )}
      </div>
      {!map && (
        <section className="card">
          <h3>{n.milestones}</h3>
          <Milestones items={i.milestones} today={today} />
        </section>
      )}
      <section className="card">
        <h3>Open {lower(n.tasks)}</h3>
        <TaskTable
          tasks={tasks.filter((t) => !t.done)}
          today={today}
          names={n}
          showWhere={(t) => t.platforms.map(title).join(", ") || "–"}
        />
        {s.done > 0 && (
          <details className="as-table">
            <summary>Done ({s.done})</summary>
            <ul className="done-list">
              {tasks.filter((t) => t.done).map((t) => (
                <li key={t.id}>✓ {t.text} <span className="muted">· {t.owner ?? ""}</span></li>
              ))}
            </ul>
          </details>
        )}
      </section>
      <Decisions items={i.decisions} n={n} onOpenPage={onOpenPage} />
      <PublishCard page={`wiki/initiatives/${stem}.md`} />
      <Files kind="initiative" stem={i.stem} title={i.title} n={n} onOpenPage={onOpenPage} />
      <WorklogCard filter={{ initiative: i.stem }} title={i.title} n={n} onOpenPage={onOpenPage} onOpenWorklog={onOpenWorklog} />
    </>
  );
}

function PlatformView({ d, n, stem, setView, onOpenPage, onOpenWorklog }: Props & { stem: string; onOpenPage: (p: string) => void; onOpenWorklog?: (f: WorklogFilter) => void }) {
  const p = d.platforms.find((x) => x.stem === stem);
  if (!p) return <div className="empty">Not found.</div>;
  const today = d.today;
  const counts = d.history.platforms[stem]?.counts ?? [];
  const now = counts.at(-1) ?? [0, 0];
  const tasks = [...p.tasks.done, ...p.tasks.open];
  const overdue = tasks.filter((t) => !t.done && t.due && t.due < today).length;
  const max = Math.max(1, ...p.initiatives.map((i) => i.total));
  const initTitle = (slug: string) => d.initiatives.find((i) => i.stem === slug)?.title ?? slug;

  return (
    <>
      <Header b={p} n={n} kind={n.platform} onOpenPage={onOpenPage} />
      <div className="tiles">
        <Tile label="Complete" value={now[1] ? `${Math.round((now[0] / now[1]) * 100)}%` : "–"} sub={`${now[0]} of ${now[1]} ${lower(n.tasks)}`} />
        <Tile label="Done in the last 7 days" value={doneIn(counts, 0, 7)} />
        <Tile label="Overdue" value={overdue} />
        <Tile label={n.initiatives} value={p.initiatives.length} />
      </div>
      <div className="grid-2">
        <section className="card">
          <h3>{n.tasks} over time</h3>
          <LineChart dates={d.history.dates} series={burnSeries(counts, n)} label={`${p.title}: ${n.tasks} over time`} />
        </section>
        <section className="card">
          <h3>{n.initiatives} on this {lower(n.platform)}</h3>
          {p.initiatives.length === 0 && <div className="muted">None.</div>}
          <div className="bars">
            {p.initiatives.map((i) => (
              <div className="bar-row" key={i.stem}>
                <button className="linkish bar-name" onClick={() => setView({ kind: "initiative", stem: i.stem })}>
                  {i.title}
                  <span className="bar-meta"><StatusBadge status={i.status} names={n} /><span className={`state ${i.state}`}>{n.state[i.state]}</span></span>
                </button>
                <ProgressBar done={i.done} open={i.total - i.done} overdue={0} max={max} title={i.title} />
              </div>
            ))}
          </div>
        </section>
      </div>
      {p.team.length > 0 && (
        <section className="card">
          <h3>{n.team}</h3>
          <div className="crew">
            {p.team.map((m) => (
              <div key={m.person} className="crew-member">
                <span className="avatar" aria-hidden>{m.person.split(/\s+/).map((w) => w[0]).slice(0, 2).join("")}</span>
                <div>
                  <div>{m.person}</div>
                  <div className="muted small">{m.role ?? `no ${lower(n.role)} set`}</div>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}
      <section className="card">
        <h3>Open {lower(n.tasks)}</h3>
        <TaskTable
          tasks={tasks.filter((t) => !t.done)}
          today={today}
          names={n}
          showWhere={(t) => t.initiatives.map(initTitle).join(", ") || "–"}
        />
      </section>
      <Decisions items={p.decisions} n={n} onOpenPage={onOpenPage} />
      <PublishCard page={`wiki/platforms/${stem}.md`} />
      <CodeCard platform={p.stem} n={n} onOpenPage={onOpenPage} />
      <Files kind="platform" stem={p.stem} title={p.title} n={n} onOpenPage={onOpenPage} />
      <WorklogCard filter={{ platform: p.stem }} title={p.title} n={n} onOpenPage={onOpenPage} onOpenWorklog={onOpenWorklog} />
    </>
  );
}

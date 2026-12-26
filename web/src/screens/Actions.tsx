import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type ActionItem, type Actions as ActionsData } from "../api";
import { WaitingOn } from "../components/WaitingOn";
import { useNames } from "../naming";

type View = "open" | "attention" | "done" | "snoozed" | "waiting";

const PRIORITY_SIGN = { high: "⏫", medium: "🔼", low: "🔽" } as const;
const REPEATS = ["every day", "every weekday", "every week", "every 2 weeks", "every month", "every year"];

function addDays(iso: string, n: number): string {
  const d = new Date(`${iso}T12:00:00`);
  d.setDate(d.getDate() + n);
  return d.toISOString().slice(0, 10);
}

// The snooze choices, from the server's today: tomorrow, next Monday, in a week, in a month.
function snoozeChoices(today: string): [string, string][] {
  const d = new Date(`${today}T12:00:00`);
  const toMonday = ((8 - d.getDay()) % 7) || 7;
  return [
    ["Tomorrow", addDays(today, 1)],
    ["Next week (Monday)", addDays(today, toMonday)],
    ["In a week", addDays(today, 7)],
    ["In a month", addDays(today, 30)],
  ];
}
type Bucket = "overdue" | "today" | "week" | "later" | "undated";

const DAY = 86_400_000;

function bucket(due: string | null, today: string): Bucket {
  if (!due) return "undated";
  if (due < today) return "overdue";
  if (due === today) return "today";
  const days = (Date.parse(due) - Date.parse(today)) / DAY;
  return days <= 7 ? "week" : "later";
}

function stem(path: string): string {
  return path.split("/").pop()!.replace(/\.md$/, "");
}

export function Actions({
  onOpenPage,
  initialView = "open",
}: {
  onOpenPage: (path: string) => void;
  initialView?: View;
}) {
  const names = useNames();
  const [data, setData] = useState<ActionsData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<View>(initialView);
  const [owner, setOwner] = useState("");
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await api<ActionsData>("/actions"));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const toggle = async (item: ActionItem) => {
    setBusy(item.id);
    setNotice(null);
    try {
      const r = await api<{ warnings: string[] }>(`/actions/${item.id}`, {
        method: "POST",
        body: { done: !item.done },
      });
      if (r.warnings.length) setNotice(r.warnings.join(" "));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const change = async (item: ActionItem, body: Record<string, string | null>) => {
    setBusy(item.id);
    setNotice(null);
    try {
      const r = await api<{ warnings: string[] }>(`/actions/${item.id}`, { method: "PATCH", body });
      if (r.warnings.length) setNotice(r.warnings.join(" "));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const owners = useMemo(
    () => [...new Set((data?.items ?? []).map((i) => i.owner).filter((o): o is string => !!o))].sort(),
    [data],
  );

  if (error && !data) return <div className="page error">{error}</div>;
  if (!data) return <div className="page muted">Loading…</div>;

  const q = query.trim().toLowerCase();
  const shown = data.items.filter(
    (i) =>
      (view === "done" ? i.done : !i.done) &&
      (view === "snoozed" ? i.snoozed : view === "done" || !i.snoozed) &&
      (view !== "attention" || i.flags.length > 0) &&
      (!owner || i.owner === owner) &&
      (!q || `${i.text} ${i.owner ?? ""} ${i.initiatives.join(" ")} ${i.platforms.join(" ")} ${(i.communities ?? []).join(" ")}`.toLowerCase().includes(q)),
  );
  const open = data.items.filter((i) => !i.done && !i.snoozed);
  const counts = {
    open: open.length,
    attention: open.filter((i) => i.flags.length).length,
    done: data.items.filter((i) => i.done).length,
    snoozed: data.items.filter((i) => !i.done && i.snoozed).length,
  };
  const overdue = open.filter((i) => bucket(i.due, data.today) === "overdue").length;
  const dueToday = open.filter((i) => bucket(i.due, data.today) === "today").length;

  const BUCKETS: [Bucket, string][] = [
    ["overdue", "Overdue"],
    ["today", "Due today"],
    ["week", "Next 7 days"],
    ["later", "Later"],
    ["undated", "No due date"],
  ];
  const groups =
    view === "waiting"
      ? []
      : view === "done" || view === "snoozed"
      ? [["all", view === "done" ? "Done" : "Snoozed"] as const].map(([k, label]) => ({ key: k, label, items: shown }))
      : BUCKETS.map(([k, label]) => ({
          key: k,
          label,
          items: shown.filter((i) => bucket(i.due, data.today) === k),
        })).filter((g) => g.items.length);

  return (
    <div className="page actions">
      <div className="section-head">
        <h2>{names.tasks}</h2>
        <span className="muted">
          {counts.open} open
          {overdue > 0 && <> · <span className="danger">{overdue} overdue</span></>}
          {dueToday > 0 && <> · {dueToday} due today</>}
        </span>
      </div>
      {data.hand_edited && (
        <div className="warning">
          The generated actions page was edited by hand. Edit the source lines instead; it will be regenerated.
        </div>
      )}
      {error && <div className="error">{error}</div>}
      {notice && <div className="warning">{notice}</div>}
      <div className="row toolbar">
        <div className="chips">
          {(["open", "attention", "done"] as const).map((v) => (
            <button key={v} className={view === v ? "chip on" : "chip"} onClick={() => setView(v)}>
              {v === "open" ? "Open" : v === "attention" ? "Needs attention" : "Done"} ({counts[v]})
            </button>
          ))}
          {(counts.snoozed > 0 || view === "snoozed") && (
            <button className={view === "snoozed" ? "chip on" : "chip"} onClick={() => setView("snoozed")}>
              Snoozed ({counts.snoozed})
            </button>
          )}
          <button className={view === "waiting" ? "chip on" : "chip"} onClick={() => setView("waiting")}>
            Waiting on others
          </button>
        </div>
        <span className="spacer" />
        {view !== "waiting" && (
        <select value={owner} onChange={(e) => setOwner(e.target.value)} aria-label={names.owner}>
          <option value="">Everyone</option>
          {owners.map((o) => (
            <option key={o} value={o}>
              {o}
            </option>
          ))}
        </select>
        )}
        <input
          className="filter"
          placeholder="Filter"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          aria-label="Filter"
        />
      </div>
      {view === "waiting" && <WaitingOn onOpenPage={onOpenPage} filter={q} />}
      {view !== "waiting" && groups.length === 0 && (
        <div className="empty">{view === "done" ? "Nothing ticked off yet." : "Nothing here. Well done."}</div>
      )}
      {groups.map((g) => (
        <section key={g.key} className={`bucket ${g.key}`}>
          <h4>
            {g.label} <span className="muted">{g.items.length}</span>
          </h4>
          <ul className="todo">
            {g.items.map((i) => (
              <li key={`${i.path}:${i.line}`} className={i.done ? "done" : ""}>
                <input
                  type="checkbox"
                  checked={i.done}
                  disabled={busy !== null || i.duplicate}
                  title={i.duplicate ? "This id appears on more than one line; fix the duplicate first." : undefined}
                  onChange={() => toggle(i)}
                  aria-label={i.done ? `Reopen: ${i.text}` : `Done: ${i.text}`}
                />
                <div className="todo-body">
                  <div className="todo-text">
                    {i.priority && (
                      <span className={`prio ${i.priority}`} title={`${i.priority} priority`}>
                        {PRIORITY_SIGN[i.priority]}{" "}
                      </span>
                    )}
                    {i.text}
                  </div>
                  <div className="todo-meta">
                    {i.owner && <span>👤 {i.owner}</span>}
                    {i.recur && <span title="Ticking it adds the next one">🔁 {i.recur}</span>}
                    {i.snoozed && <span title="Hidden from the open list until then">⏳ until {i.snooze}</span>}
                    {i.due && <span className={bucket(i.due, data.today) === "overdue" && !i.done ? "danger" : ""}>📅 {i.due}</span>}
                    {i.initiatives.map((s) => (
                      <span key={`i-${s}`} className="pill" title={names.initiative}>
                        {s}
                      </span>
                    ))}
                    {i.platforms.map((s) => (
                      <span key={`p-${s}`} className="pill plat" title={names.platform}>
                        {s}
                      </span>
                    ))}
                    {(i.communities ?? []).map((s) => (
                      <span key={`c-${s}`} className="pill comm" title={names.community}>
                        {s}
                      </span>
                    ))}
                    {i.flags
                      .filter((f) => f !== "overdue")
                      .map((f) => (
                        <span key={f} className="pill waiting">
                          {f}
                        </span>
                      ))}
                    <button className="srclink" onClick={() => onOpenPage(i.path)} title={i.path}>
                      from {stem(i.path)}
                    </button>
                    {!i.done && !i.duplicate && (
                      <button
                        className="srclink"
                        aria-expanded={editing === i.id}
                        onClick={() => setEditing(editing === i.id ? null : i.id)}
                      >
                        {editing === i.id ? "Close" : "Snooze, priority, repeat"}
                      </button>
                    )}
                  </div>
                  {editing === i.id && (
                    <div className="todo-edit row">
                      <label>
                        Snooze{" "}
                        <select
                          aria-label="Snooze"
                          disabled={busy !== null}
                          value=""
                          onChange={(e) => e.target.value && change(i, { snooze: e.target.value === "wake" ? null : e.target.value })}
                        >
                          <option value="">{i.snoozed ? `until ${i.snooze}` : "choose…"}</option>
                          {snoozeChoices(data.today).map(([label, d]) => (
                            <option key={label} value={d}>
                              {label} ({d})
                            </option>
                          ))}
                          {i.snooze && <option value="wake">Wake it now</option>}
                        </select>
                      </label>
                      <label>
                        Priority{" "}
                        <select
                          aria-label="Priority"
                          disabled={busy !== null}
                          value={i.priority ?? ""}
                          onChange={(e) => change(i, { priority: e.target.value || null })}
                        >
                          <option value="">none</option>
                          <option value="high">⏫ high</option>
                          <option value="medium">🔼 medium</option>
                          <option value="low">🔽 low</option>
                        </select>
                      </label>
                      <label>
                        Repeat{" "}
                        <select
                          aria-label="Repeat"
                          disabled={busy !== null}
                          value={i.recur ?? ""}
                          onChange={(e) => change(i, { recur: e.target.value || null })}
                        >
                          <option value="">never</option>
                          {[...new Set([...REPEATS, ...(i.recur ? [i.recur] : [])])].map((r) => (
                            <option key={r} value={r}>
                              {r}
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

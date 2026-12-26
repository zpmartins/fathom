// Two-way issue to-dos (F-048): a to-do that names an issue (🎫 ABC-123) is
// ticked when the issue is done in the tracker; ticking it here offers to move the
// issue to done, in Waiting for you. No model reads the tracker.
import { api } from "../../api";
import { useNames } from "../../naming";
import { Switch, useAction, useLoad } from "./common";

type IssueTodosState = {
  dummy: boolean;
  enabled: boolean;
  schedule: string;
  source: string | null;
  linked: number;
  waiting: number;
  next_run: string | null;
  last_check: string | null;
  results: string[];
  rescheduled?: boolean;
};
type Checked = { ticked: number; offered: number; failed: number };

const when = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleString(undefined, { weekday: "short", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "never";

export function IssueTodosCard() {
  const names = useNames();
  const { data, error, reload } = useLoad<IssueTodosState>("/settings/issue-todos");
  const { busy, run, status, setMsg } = useAction();
  // Not loaded, or not this endpoint's answer (an older server): leave it out.
  if (!data || typeof data.enabled !== "boolean") return error ? <div className="error">{error}</div> : null;

  async function save(body: Record<string, unknown>) {
    const ok = await run(() => api<IssueTodosState>("/settings/issue-todos", { method: "PUT", body }));
    if (ok) {
      setMsg(ok.rescheduled === false ? "Saved. Restart fathom serve for the schedule to change." : "Saved.");
      reload();
    }
  }

  async function checkNow() {
    const ok = await run(() => api<Checked>("/issue-todos/check", { method: "POST" }));
    if (ok) setMsg(`Checked: ${ok.ticked} ticked, ${ok.offered} to move, ${ok.failed} not read.`);
    reload();
  }

  return (
    <section className={`card plugin issue-todos ${data.enabled ? "on" : ""}`}>
      <div className="card-title">
        <Switch checked={data.enabled} disabled={busy || !data.source} onChange={(enabled) => save({ enabled })} />
        <span>Issue to-dos</span>
        {data.enabled && <span className="pill done">on</span>}
        {data.dummy && <span className="pill waiting">dummy tracker</span>}
        {!data.source && <span className="pill waiting">needs an issue tracker</span>}
        <span className="spacer" />
        <span className="muted small">last check {when(data.last_check)}</span>
      </div>
      <p className="muted small">
        Put <code>issue ABC-123</code> in a to-do (it shows as <code>🎫 ABC-123</code>) to link it to that issue. When the issue is done
        in your tracker, Fathom ticks the to-do. When you tick it here first, Fathom asks in {names.waiting} whether to move the issue to done;
        nothing is changed there until you press <b>Move to done</b>. No model reads the tracker.
      </p>
      <div className="row">
        <span className="muted small">
          {data.source ? `Reads issues through ${data.source}.` : "No issue tracker yet: connect one under Connections."}{" "}
          {data.linked} linked to-do{data.linked === 1 ? "" : "s"}
          {data.waiting ? `, ${data.waiting} waiting for you` : ""}.
          {data.enabled && data.next_run ? ` Next check ${when(data.next_run)}.` : ""}
        </span>
        <span className="spacer" />
        <button className="primary" disabled={busy || !data.source} onClick={checkNow}>
          {busy ? "Checking…" : "Check now"}
        </button>
      </div>
      {status}
      {(data.results ?? []).length > 0 && (
        <ul className="small issue-results">
          {(data.results ?? []).map((r, i) => (
            <li key={i}>{r}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

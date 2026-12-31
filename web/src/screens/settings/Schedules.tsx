import { useEffect, useState } from "react";
import { api } from "../../api";
import { useNames } from "../../naming";
import { BackupCard } from "./Backup";
import type { WfSchedule } from "./WorkflowSchedules";
import { del, Field, SourcePill, Switch, useAction, useLoad } from "./common";

type Routine = {
  name: string;
  description: string;
  prompt: string;
  prompt_editable: boolean;
  schedule: string | null;
  enabled: boolean;
  source: "builtin" | "override" | "custom";
  next_run: string | null;
  last_run: { at?: string; outcome?: string; thread?: string } | null;
};

export const PRESETS: [string, string][] = [
  ["Weekdays 7:00", "0 7 * * 1-5"],
  ["Every day 8:00", "0 8 * * *"],
  ["Hourly, working hours", "0 9-18 * * 1-5"],
  ["Every 30 min", "*/30 * * * *"],
  ["Fridays 16:00", "0 16 * * 5"],
  ["Mondays 9:00", "0 9 * * 1"],
];

const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

// A short plain-English reading of the common cron shapes; null when unsure.
export function describeCron(expr: string): string | null {
  const f = expr.trim().split(/\s+/);
  if (f.length !== 5) return null;
  const [min, hour, dom, mon, dow] = f;
  if (dom !== "*" || mon !== "*") return null;
  const days =
    dow === "*"
      ? "every day"
      : dow === "1-5"
        ? "on weekdays"
        : dow === "0,6" || dow === "6,0"
          ? "at weekends"
          : /^[0-7]$/.test(dow)
            ? `on ${DAYS[Number(dow) % 7]}s`
            : null;
  if (!days) return null;
  if (/^\*\/\d+$/.test(min) && hour === "*") return `every ${min.slice(2)} minutes, ${days}`;
  if (/^\d+$/.test(min) && /^\d+$/.test(hour))
    return `at ${hour.padStart(2, "0")}:${min.padStart(2, "0")} ${days}`;
  if (/^\d+$/.test(min) && /^\d+-\d+$/.test(hour)) {
    const [a, b] = hour.split("-");
    return `hourly from ${a}:${min.padStart(2, "0")} to ${b}:${min.padStart(2, "0")}, ${days}`;
  }
  return null;
}

// Shown when fathom serve saved a change but its scheduler could not take it up.
const NOT_TAKEN = "Saved. The scheduler did not take the change; restart fathom serve (see its log).";
type Taken = { rescheduled?: boolean };

export const when = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";

function RoutineEditor({ r, onSaved }: { r: Routine; onSaved: (note?: string) => void }) {
  const [schedule, setSchedule] = useState(r.schedule ?? "");
  const [description, setDescription] = useState(r.description);
  const [prompt, setPrompt] = useState(r.prompt);
  const { busy, run, status, setMsg } = useAction();
  useEffect(() => {
    setSchedule(r.schedule ?? "");
    setDescription(r.description);
    setPrompt(r.prompt);
  }, [r]);
  const dirty =
    schedule !== (r.schedule ?? "") || description !== r.description || prompt !== r.prompt;
  const reading = schedule.trim() ? describeCron(schedule) : "not scheduled: runs only when started by hand";

  async function save() {
    const body: Record<string, unknown> = { schedule: schedule.trim() || null };
    if (r.prompt_editable && (prompt !== r.prompt || description !== r.description)) {
      body.prompt = prompt;
      body.description = description;
    }
    const ok = await run(() => api<Taken>(`/settings/routines/${r.name}`, { method: "PUT", body }));
    if (ok) {
      setMsg(ok.rescheduled ? "Saved. The scheduler picked it up." : NOT_TAKEN);
      onSaved();
    }
  }

  async function remove() {
    const what =
      r.source === "override"
        ? `Reset ${r.name} to the built-in prompt?`
        : `Delete the routine ${r.name} and its schedule?`;
    if (!window.confirm(what)) return;
    const ok = await run(() => del<Taken>(`/settings/routines/${r.name}`));
    if (ok) onSaved(ok.rescheduled ? undefined : NOT_TAKEN);
  }

  return (
    <div className="item-body">
      <div className="grid3">
        <Field label="Schedule (cron)" hint={reading ?? "Custom cron expression."}>
          <input className="mono" value={schedule} onChange={(e) => setSchedule(e.target.value)} placeholder="0 7 * * 1-5" />
        </Field>
        <Field label="Next run">
          <div>{r.enabled ? when(r.next_run) : "off"}</div>
        </Field>
        <Field label="Last run">
          <div>
            {r.last_run ? (
              <>
                {when(r.last_run.at)}{" "}
                <span className={`pill ${r.last_run.outcome}`}>{r.last_run.outcome}</span>
              </>
            ) : (
              "never"
            )}
          </div>
        </Field>
      </div>
      <div className="presets">
        {PRESETS.map(([label, cron]) => (
          <button type="button" key={cron} onClick={() => setSchedule(cron)} className={schedule === cron ? "chip on" : "chip"}>
            {label}
          </button>
        ))}
        <button type="button" className="chip" onClick={() => setSchedule("")}>
          Manual only
        </button>
      </div>
      <Field label="Description">
        <input value={description} readOnly={!r.prompt_editable} onChange={(e) => setDescription(e.target.value)} />
      </Field>
      <Field
        label="Prompt"
        hint={
          r.prompt_editable
            ? r.source === "builtin"
              ? "Editing a built-in routine saves your own copy in <Fathom home>/routines."
              : undefined
            : "This prompt holds a secret value, shown masked. Edit the routine file instead."
        }
      >
        <textarea className="prompt" value={prompt} readOnly={!r.prompt_editable} onChange={(e) => setPrompt(e.target.value)} />
      </Field>
      <div className="row">
        <span className="spacer" />
        {r.source !== "builtin" && (
          <button className="danger" onClick={remove} disabled={busy}>
            {r.source === "override" ? "Reset to built-in" : "Delete"}
          </button>
        )}
        <button onClick={() => { setSchedule(r.schedule ?? ""); setDescription(r.description); setPrompt(r.prompt); }} disabled={!dirty || busy}>
          Discard
        </button>
        <button className="primary" onClick={save} disabled={!dirty || busy}>
          Save
        </button>
      </div>
      {status}
    </div>
  );
}

function NewRoutine({
  onCreated,
  onCancel,
}: {
  onCreated: (n: string, taken: boolean) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [schedule, setSchedule] = useState("0 9 * * 1-5");
  const [prompt, setPrompt] = useState("");
  const { busy, run, status } = useAction();
  return (
    <form
      className="newform"
      onSubmit={async (e) => {
        e.preventDefault();
        const ok = await run(() =>
          api<Taken>("/settings/routines", {
            method: "POST",
            body: { name: name.trim(), description, prompt, schedule: schedule.trim() || null },
          }),
        );
        if (ok) onCreated(name.trim(), ok.rescheduled !== false);
      }}
    >
      <h3>New routine</h3>
      <div className="grid3">
        <Field label="Name">
          <input className="mono" value={name} onChange={(e) => setName(e.target.value)} placeholder="friday-wins" />
        </Field>
        <Field label="Schedule (cron)" hint={describeCron(schedule) ?? undefined}>
          <input className="mono" value={schedule} onChange={(e) => setSchedule(e.target.value)} />
        </Field>
        <Field label="Description">
          <input value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
      </div>
      <Field label="Prompt" hint="What Fathom should do each run. It runs on its own thread, like a chat message.">
        <textarea className="prompt" value={prompt} onChange={(e) => setPrompt(e.target.value)} />
      </Field>
      <div className="row">
        <span className="spacer" />
        <button type="button" onClick={onCancel}>Cancel</button>
        <button className="primary" disabled={busy || !name.trim() || !prompt.trim()}>Create</button>
      </div>
      {status}
    </form>
  );
}

export function Schedules() {
  const { data, error, reload } = useLoad<{ routines: Routine[]; missing: string[] }>("/settings/routines");
  const flows = useLoad<{ schedules: WfSchedule[] }>("/workflow-schedules").data?.schedules ?? [];
  const names = useNames();
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const { run, status, setMsg } = useAction();
  return (
    <div className="page">
      <div className="section-head">
        <h2>Schedules</h2>
        <button className="primary" onClick={() => setAdding(true)} disabled={adding}>
          New routine
        </button>
      </div>
      <p className="muted">
        Routines run on their schedule while <code>fathom serve</code> is running. Times are the
        server's local time; changes take effect at once.
      </p>
      {error && <div className="error">{error}</div>}
      {status}
      {adding && (
        <NewRoutine
          onCancel={() => setAdding(false)}
          onCreated={(n, taken) => {
            if (!taken) setMsg(NOT_TAKEN);
            setAdding(false);
            setOpen(n);
            reload();
          }}
        />
      )}
      {data?.missing.map((m) => (
        <div className="warning" key={m}>
          config.yaml schedules <b>{m}</b>, but there is no routine file for it.
        </div>
      ))}
      <div className="list">
        {data?.routines.map((r) => (
          <div key={r.name} className={`item ${open === r.name ? "open" : ""} ${r.enabled ? "" : "off"}`}>
            <div className="item-head" onClick={() => setOpen(open === r.name ? null : r.name)}>
              <Switch
                checked={r.enabled}
                onChange={async (enabled) => {
                  const ok = await run(() => api<Taken>(`/settings/routines/${r.name}`, { method: "PUT", body: { enabled } }));
                  if (ok && ok.rescheduled === false) setMsg(NOT_TAKEN);
                  if (ok) reload();
                }}
              />
              <span className="name mono">{r.name}</span>
              <SourcePill source={r.source} />
              <span className="sub">{r.description}</span>
              <span className="pill">{r.schedule ? describeCron(r.schedule) ?? r.schedule : "manual"}</span>
              {r.enabled && r.next_run && <span className="muted">next {when(r.next_run)}</span>}
            </div>
            {open === r.name && (
              <RoutineEditor
                r={r}
                onSaved={(note) => {
                  if (note) setMsg(note);
                  reload();
                }}
              />
            )}
          </div>
        ))}
      </div>
      {flows.length > 0 && (
        <>
          <h3 className="subhead">{names.workflows}</h3>
          <p className="muted small">Change these on the workflow's card, in Settings → Workflows.</p>
          <div className="list">
            {flows.map((s) => (
              <div key={s.id} className={`item ${s.enabled ? "" : "off"}`}>
                <div className="item-head">
                  <span className="name mono">{s.workflow}</span>
                  <span className="sub">{s.problem ? `Can't run: ${s.problem}` : s.input}</span>
                  <span className="pill">{describeCron(s.schedule) ?? s.schedule}</span>
                  <span className="muted">{s.enabled ? `next ${when(s.next_run)}` : "off"}</span>
                </div>
              </div>
            ))}
          </div>
        </>
      )}
      <h3 className="subhead">Backup</h3>
      <BackupCard describe={describeCron} />
    </div>
  );
}

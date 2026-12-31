// A workflow's schedules (F-043): when it runs by itself, and with which input.
import { useState } from "react";
import { api } from "../../api";
import { del, Field, Switch, useAction } from "./common";
import { describeCron, PRESETS, when } from "./Schedules";

export type WfSchedule = {
  id: string;
  workflow: string;
  schedule: string;
  input: string;
  enabled: boolean;
  next_run: string | null;
  last_run: { run_id: string; status: string; started: string } | null;
  problem: string | null;
};
type Taken = { rescheduled?: boolean };
const NOT_TAKEN = "Saved. The scheduler did not take the change; restart fathom serve (see its log).";
const PILL: Record<string, string> = { done: "done", waiting: "waiting", failed: "error" };

export function WorkflowSchedules({
  name,
  inputLabel,
  schedules,
  onChanged,
}: {
  name: string;
  inputLabel: string;
  schedules: WfSchedule[];
  onChanged: () => void;
}) {
  const [open, setOpen] = useState<string | null>(null); // a schedule's id, or "new"
  const { busy, run, status, setMsg } = useAction();

  async function act(fn: () => Promise<Taken>) {
    const ok = await run(fn);
    if (!ok) return;
    setMsg(ok.rescheduled === false ? NOT_TAKEN : null);
    setOpen(null);
    onChanged();
  }
  const path = (s: WfSchedule) => `/workflow-schedules/${encodeURIComponent(s.id)}`;

  return (
    <div className="wf-schedules">
      {schedules.map((s) =>
        open === s.id ? (
          <ScheduleForm
            key={s.id}
            initial={s}
            inputLabel={inputLabel}
            busy={busy}
            onCancel={() => setOpen(null)}
            onSave={(schedule, input) =>
              act(() =>
                api<Taken>(path(s), {
                  method: "PUT",
                  body: { ...(schedule !== s.schedule && { schedule }), ...(input !== s.input && { input }) },
                }),
              )
            }
          />
        ) : (
          <div key={s.id} className="row small wf-schedule">
            <Switch
              checked={s.enabled}
              disabled={busy}
              label={`Runs ${describeCron(s.schedule) ?? s.schedule}`}
              onChange={(enabled) => act(() => api<Taken>(path(s), { method: "PUT", body: { enabled } }))}
            />
            {s.input && <span>“{s.input}”</span>}
            <span className="muted">{s.enabled ? `next ${when(s.next_run)}` : "off"}</span>
            {s.last_run && (
              <span className="muted">
                last {when(s.last_run.started)} <span className={`pill ${PILL[s.last_run.status] ?? ""}`}>{s.last_run.status}</span>
              </span>
            )}
            <span className="spacer" />
            <button disabled={busy} onClick={() => setOpen(s.id)}>
              Change
            </button>
            <button disabled={busy} onClick={() => act(() => del<Taken>(path(s)))}>
              Remove
            </button>
            {s.problem && <div className="warning">It can't run: {s.problem}</div>}
          </div>
        ),
      )}
      {open === "new" ? (
        <ScheduleForm
          inputLabel={inputLabel}
          busy={busy}
          onCancel={() => setOpen(null)}
          onSave={(schedule, input) =>
            act(() => api<Taken>(`/workflows/${encodeURIComponent(name)}/schedules`, { method: "POST", body: { schedule, input } }))
          }
        />
      ) : (
        <button className="wf-add-schedule" disabled={busy} onClick={() => setOpen("new")}>
          Add a schedule
        </button>
      )}
      {status}
    </div>
  );
}

function ScheduleForm({
  initial,
  inputLabel,
  busy,
  onSave,
  onCancel,
}: {
  initial?: WfSchedule;
  inputLabel: string;
  busy: boolean;
  onSave: (schedule: string, input: string) => void;
  onCancel: () => void;
}) {
  const [schedule, setSchedule] = useState(initial?.schedule ?? "0 16 * * 5");
  const [input, setInput] = useState(initial?.input ?? "");
  return (
    <div className="wf-schedule-form" role="group" aria-label="Schedule">
      <div className="presets">
        {PRESETS.map(([label, cron]) => (
          <button type="button" key={cron} onClick={() => setSchedule(cron)} className={schedule === cron ? "chip on" : "chip"}>
            {label}
          </button>
        ))}
      </div>
      <Field label="When (cron)" hint={describeCron(schedule) ?? "Minute, hour, day, month, weekday."}>
        <input className="mono" value={schedule} onChange={(e) => setSchedule(e.target.value)} />
      </Field>
      <Field label={inputLabel || "Input"} hint={inputLabel && !input.trim() ? "Empty: each run starts without an input." : "Each run starts with this."}>
        <input value={input} onChange={(e) => setInput(e.target.value)} />
      </Field>
      <p className="muted small">
        It runs while Fathom is running, in this computer's time. Each run costs tokens, and stops at your checks like any other run; while one
        waits for you, no new one starts.
      </p>
      <div className="row">
        <span className="spacer" />
        <button disabled={busy} onClick={onCancel}>
          Cancel
        </button>
        <button className="primary" disabled={busy || !schedule.trim()} onClick={() => onSave(schedule.trim(), input.trim())}>
          Save schedule
        </button>
      </div>
    </div>
  );
}

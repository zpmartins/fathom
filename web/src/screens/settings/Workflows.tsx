// Agent workflows (F-043): chains of agents the owner draws. An agent step's
// reply feeds the steps after it; a stop waits for the owner; a branch picks
// the next step from what the step before said. Each agent step is a model
// turn, so running one costs tokens; a dry run goes out nowhere.
import { useEffect, useState } from "react";
import { api } from "../../api";
import { Diagram } from "../../components/Diagram";
import { DryRunSteps, type DryReport } from "../../components/DryRun";
import { lower, useNames } from "../../naming";
import { useAction, useLoad } from "./common";
import { describeCron } from "./Schedules";
import { WorkflowChat, type Proposal } from "./WorkflowChat";
import { WorkflowSchedules, type WfSchedule } from "./WorkflowSchedules";
import { WorkflowVersions } from "./WorkflowVersions";

type Rule = { contains: string; go: string };
export type WfStep = {
  id: string;
  kind: "agent" | "remote" | "approval" | "branch";
  agent?: string | null;
  prompt?: string;
  text?: string;
  rules?: Rule[];
  otherwise?: string | null;
  next?: string | null;
};
export type Workflow = { name: string; description: string; input_label: string; steps: WfStep[]; diagram?: string; version?: number };
type RunRow = { run_id: string; workflow: string; status: string; started: string; input: string; error: string | null; version?: number | null; schedule?: string | null };
type Result = { step: string; kind: string; agent: string | null; output: string; thread: string | null; report: DryReport | null };
export type Run = {
  run_id: string;
  workflow: string;
  status: "done" | "waiting" | "stopped" | "failed" | "running";
  started: string;
  input: string;
  results: Result[];
  waiting: { kind: "approval" | "tool" | "remote"; step: string; text?: string; last?: string; thread?: string; agent?: string } | null;
  error: string | null;
  dry: boolean;
  diagram: string;
  version?: number | null;
  schedule?: string | null;
};
type Listing = {
  workflows: Workflow[];
  errors: { name: string; error: string }[];
  agents: string[];
  remotes?: string[];
  runs: RunRow[];
  waiting: number;
  schedules?: WfSchedule[];
};

const STATUS_PILL: Record<string, string> = { done: "done", waiting: "waiting", stopped: "", failed: "error", running: "" };

const blankStep = (kind: WfStep["kind"], n: number, remote?: string): WfStep =>
  kind === "agent"
    ? { id: `step${n}`, kind, agent: null, prompt: "" }
    : kind === "remote"
      ? { id: `remote${n}`, kind, agent: remote ?? "", prompt: "" }
      : kind === "approval"
      ? { id: `check${n}`, kind, text: "" }
      : { id: `branch${n}`, kind, rules: [{ contains: "", go: "end" }], otherwise: null };

const STARTER: Workflow = {
  name: "",
  description: "",
  input_label: "",
  steps: [
    { id: "draft", kind: "agent", agent: null, prompt: "Draft a short status note about {{input}}." },
    { id: "check", kind: "approval", text: "Read the draft before it is filed." },
    { id: "file", kind: "agent", agent: null, prompt: "File the note on the right page." },
  ],
};

export function Workflows() {
  const names = useNames();
  const { data, error, reload } = useLoad<Listing>("/workflows");
  const [editing, setEditing] = useState<Workflow | null>(null);
  const [isNew, setIsNew] = useState(false);
  const [run, setRun] = useState<Run | null>(null);

  if (!data) return error ? <div className="error">{error}</div> : <div className="muted">Loading…</div>;

  if (editing)
    return (
      <WorkflowEditor
        initial={editing}
        isNew={isNew}
        agents={data.agents}
        remotes={data.remotes ?? []}
        onDone={() => {
          setEditing(null);
          reload();
        }}
      />
    );

  return (
    <div className="workflows">
      <section className="card">
        <div className="card-title">
          <span>{names.workflows}</span>
          {data.waiting > 0 && <span className="pill waiting">{data.waiting} waiting for you</span>}
          <span className="spacer" />
          <button
            className="primary"
            onClick={() => {
              setIsNew(true);
              setEditing(STARTER);
            }}
          >
            New workflow
          </button>
        </div>
        <p className="muted small">
          A chain of agents: each agent step's reply feeds the next. A <b>{lower(names.approval_stop)}</b> waits until you say go on; a{" "}
          <b>branch</b> picks the next step from what the step before said. Every tool still follows your Run, Ask me or Block settings, and
          a tool that asks shows in {names.waiting}. Every save is kept as a version, and a workflow can run on a schedule. Each agent step is a model turn (it costs tokens); a <b>dry run</b> sends nothing out.
        </p>
      </section>
      {run && (
        <RunPanel
          run={run}
          onChange={(r) => {
            setRun(r);
            reload();
          }}
          onClose={() => setRun(null)}
        />
      )}
      {data.errors.map((e) => (
        <div key={e.name} className="error">
          {e.name}.yaml doesn't load: {e.error}
        </div>
      ))}
      {data.workflows.length === 0 && <p className="muted">No workflows yet. Press New workflow to describe or draw one.</p>}
      {data.workflows.map((w) => (
        <WorkflowCard
          key={w.name}
          wf={w}
          schedules={(data.schedules ?? []).filter((s) => s.workflow === w.name)}
          onChanged={reload}
          onEdit={() => {
            setIsNew(false);
            setEditing(w);
          }}
          onRun={(r) => {
            setRun(r);
            reload();
          }}
          onDeleted={reload}
        />
      ))}
      {data.runs.length > 0 && (
        <section className="card">
          <div className="card-title">
            <span>Latest runs</span>
          </div>
          <table className="wf-runs small">
            <tbody>
              {data.runs.slice(0, 10).map((r) => (
                <tr key={r.run_id}>
                  <td>{new Date(r.started).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}</td>
                  <td>
                    <span className="mono">{r.workflow}</span>
                    {r.version && <span className="muted"> v{r.version}</span>}
                    {r.schedule && <span className="muted"> · on schedule</span>}
                  </td>
                  <td>
                    <span className={`pill ${STATUS_PILL[r.status] ?? ""}`}>{r.status}</span>
                  </td>
                  <td>
                    <button className="link" onClick={() => api<Run>(`/workflow-runs/${encodeURIComponent(r.run_id)}`).then(setRun)}>
                      Open
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}

function WorkflowCard({
  wf,
  schedules,
  onEdit,
  onRun,
  onDeleted,
  onChanged,
}: {
  wf: Workflow;
  schedules: WfSchedule[];
  onEdit: () => void;
  onRun: (r: Run) => void;
  onDeleted: () => void;
  onChanged: () => void;
}) {
  const [input, setInput] = useState("");
  const [history, setHistory] = useState(false);
  const { busy, run, status } = useAction();

  async function start(dry: boolean) {
    const r = await run(() => api<Run>(`/workflows/${encodeURIComponent(wf.name)}/run`, { method: "POST", body: { input, dry } }));
    if (r) onRun(r);
  }

  async function remove() {
    if (!window.confirm(`Delete the workflow ${wf.name}${schedules.length ? " and its schedules" : ""}? Its past runs and versions stay.`)) return;
    const ok = await run(() => api(`/workflows/${encodeURIComponent(wf.name)}`, { method: "DELETE" }));
    if (ok) onDeleted();
  }

  return (
    <section className="card wf-card">
      <div className="card-title">
        <span className="mono">{wf.name}</span>
        <span className="muted small">
          {wf.steps.length} steps{wf.version ? ` · version ${wf.version}` : ""}
        </span>
        <span className="spacer" />
        <button aria-expanded={history} onClick={() => setHistory(!history)}>
          Versions
        </button>
        <button onClick={onEdit} disabled={busy}>
          Edit
        </button>
        <button onClick={remove} disabled={busy}>
          Delete
        </button>
      </div>
      {wf.description && <p className="small">{wf.description}</p>}
      {wf.diagram && <Diagram source={wf.diagram} />}
      <div className="row">
        <input
          aria-label="Input"
          placeholder={wf.input_label || "Input for the first step (optional)"}
          value={input}
          onChange={(e) => setInput(e.target.value)}
        />
        <button className="primary" disabled={busy} onClick={() => start(false)}>
          {busy ? "Running…" : "Run"}
        </button>
        <button disabled={busy} onClick={() => start(true)}>
          Dry run
        </button>
      </div>
      {status}
      <WorkflowSchedules name={wf.name} inputLabel={wf.input_label} schedules={schedules} onChanged={onChanged} />
      {history && <WorkflowVersions name={wf.name} current={wf.version ?? 0} onRestored={onChanged} />}
    </section>
  );
}

export function RunPanel({ run, onChange, onClose }: { run: Run; onChange: (r: Run) => void; onClose: () => void }) {
  const names = useNames();
  const { busy, run: act, status } = useAction();

  async function decide(decision: "continue" | "stop") {
    const r = await act(() => api<Run>(`/workflow-runs/${encodeURIComponent(run.run_id)}`, { method: "POST", body: { decision } }));
    if (r) onChange(r);
  }

  const w = run.waiting;
  return (
    <section className="card wf-run" data-testid="wf-run">
      <div className="card-title">
        <span>{run.dry ? "Dry run of" : "Run of"}</span>
        <span className="mono">{run.workflow}</span>
        {run.version && <span className="muted small">version {run.version}</span>}
        {run.schedule && <span className="muted small">started on schedule</span>}
        <span className={`pill ${STATUS_PILL[run.status] ?? ""}`}>{run.status}</span>
        <span className="spacer" />
        <button className="link" onClick={onClose}>
          Close
        </button>
      </div>
      {run.dry && <p className="muted small">Nothing was written or sent; {lower(names.approval_stop)}s did not wait.</p>}
      <ol className="wf-results">
        {run.results.map((r) => (
          <li key={r.step} className={`wf-result ${r.kind}`}>
            <div className="small">
              <b className="mono">{r.step}</b>{" "}
              <span className="muted">
                {r.kind === "agent"
                  ? (r.agent ?? "Fathom")
                  : r.kind === "remote"
                    ? `remote agent ${r.agent}`
                    : r.kind === "approval"
                      ? names.approval_stop
                      : "branch"}
              </span>
            </div>
            {r.output && <div className={r.kind === "agent" || r.kind === "remote" ? "wf-output" : "small muted"}>{r.output}</div>}
            {r.report && <DryRunSteps report={r.report} />}
          </li>
        ))}
      </ol>
      {w?.kind === "approval" && (
        <div className="wf-waiting">
          <div>
            <b>{names.approval_stop}</b> at <span className="mono">{w.step}</span>: {w.text}
          </div>
          <div className="row">
            <button className="primary" disabled={busy} onClick={() => decide("continue")}>
              {busy ? "Going on…" : "Go on"}
            </button>
            <button disabled={busy} onClick={() => decide("stop")}>
              Stop here
            </button>
          </div>
        </div>
      )}
      {w?.kind === "remote" && (
        <div className="wf-waiting">
          <div>
            <b>Remote agent</b> at <span className="mono">{w.step}</span>: {w.text}
          </div>
          {w.last && <pre className="wf-message">{w.last}</pre>}
          <div className="row">
            <button className="primary" disabled={busy} onClick={() => decide("continue")}>
              {busy ? "Sending…" : "Send"}
            </button>
            <button disabled={busy} onClick={() => decide("stop")}>
              Stop here
            </button>
          </div>
        </div>
      )}
      {w?.kind === "tool" && (
        <div className="wf-waiting">
          <div>
            A tool in <span className="mono">{w.step}</span> is waiting for you. Answer it in {names.waiting}, then press Continue.
          </div>
          <div className="row">
            <button className="primary" disabled={busy} onClick={() => decide("continue")}>
              Continue
            </button>
            <button disabled={busy} onClick={() => decide("stop")}>
              Stop here
            </button>
          </div>
        </div>
      )}
      {run.status === "failed" && (
        <div className="wf-waiting">
          <div className="error">This step failed: {run.error}</div>
          <div className="row">
            <button className="primary" disabled={busy} onClick={() => decide("continue")}>
              Try again
            </button>
            <button disabled={busy} onClick={() => decide("stop")}>
              Stop here
            </button>
          </div>
        </div>
      )}
      {status}
    </section>
  );
}

export function WorkflowEditor({
  initial,
  isNew,
  agents,
  remotes = [],
  onDone,
}: {
  initial: Workflow;
  isNew: boolean;
  agents: string[];
  remotes?: string[];
  onDone: () => void;
}) {
  const names = useNames();
  const [wf, setWf] = useState<Workflow>(() => structuredClone(initial));
  const [check, setCheck] = useState<{ ok: boolean; error: string | null; diagram?: string } | null>(null);
  // What the chat brought in: how to go back, and a schedule to add on Save.
  const [before, setBefore] = useState<{ wf: Workflow; timed: Proposal["schedule"]; fromChat: boolean; key: string } | null>(null);
  const [fromChat, setFromChat] = useState(false);
  const [timed, setTimed] = useState<Proposal["schedule"]>(null);
  const { busy, run, status } = useAction();
  const definition = (w: Omit<Workflow, "name">) => ({ description: w.description, input_label: w.input_label, steps: w.steps });
  const body = definition(wf);
  const key = JSON.stringify(body);

  useEffect(() => {
    let live = true;
    const t = setTimeout(() => {
      api<{ ok: boolean; error: string | null; diagram?: string }>("/workflows/preview", { method: "POST", body: { data: JSON.parse(key) } })
        .then((r) => live && setCheck(r))
        .catch((e) => live && setCheck({ ok: false, error: (e as Error).message }));
    }, 300);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [key]);

  const setStep = (i: number, patch: Partial<WfStep>) =>
    setWf((w) => ({ ...w, steps: w.steps.map((s, j) => (j === i ? { ...s, ...patch } : s)) }));
  const move = (i: number, d: number) =>
    setWf((w) => {
      const steps = [...w.steps];
      const [s] = steps.splice(i, 1);
      steps.splice(i + d, 0, s);
      return { ...w, steps };
    });
  const remove = (i: number) => setWf((w) => ({ ...w, steps: w.steps.filter((_, j) => j !== i) }));
  const add = (kind: WfStep["kind"]) => setWf((w) => ({ ...w, steps: [...w.steps, blankStep(kind, w.steps.length + 1, remotes[0])] }));
  // A step can only go to a step below it.
  const later = (i: number) => wf.steps.slice(i + 1).map((s) => s.id);

  function replace(p: Proposal) {
    if (!p.workflow) return;
    setBefore({ wf, timed, fromChat, key: JSON.stringify(definition(p.workflow)) });
    setWf({ ...p.workflow, name: wf.name.trim() || (isNew ? (p.name ?? "") : "") });
    setTimed(p.schedule ?? timed); // a later answer says nothing about an earlier one
    setFromChat(true);
  }

  async function save() {
    const ok = await run(() =>
      api(`/workflows/${encodeURIComponent(wf.name.trim())}`, {
        method: "PUT",
        body: { data: body, new: isNew, source: fromChat ? "chat" : "screen", schedule: timed },
      }),
    );
    if (ok) onDone();
  }

  return (
    <div className="wf-editor" data-testid="wf-editor">
      <section className="card">
        <div className="card-title">
          <span>{isNew ? "New workflow" : `Edit ${wf.name}`}</span>
          <span className="spacer" />
          <button onClick={onDone} disabled={busy}>
            Cancel
          </button>
          <button className="primary" onClick={save} disabled={busy || !check?.ok || !wf.name.trim()}>
            Save
          </button>
        </div>
        <div className="wf-meta">
          {isNew && (
            <label className="field">
              <span>Name</span>
              <input value={wf.name} placeholder="weekly-status" onChange={(e) => setWf({ ...wf, name: e.target.value })} />
              <small>small letters, digits and dashes</small>
            </label>
          )}
          <label className="field">
            <span>What it does</span>
            <input value={wf.description} onChange={(e) => setWf({ ...wf, description: e.target.value })} />
          </label>
          <label className="field">
            <span>Input asks for</span>
            <input value={wf.input_label} placeholder="Which meeting?" onChange={(e) => setWf({ ...wf, input_label: e.target.value })} />
            <small>
              Use <code>{"{{input}}"}</code> or <code>{"{{step}}"}</code> in a prompt; with none, a step gets the reply of the step before.
            </small>
          </label>
        </div>
        {timed && (
          <div className="row small wf-timed">
            Saving also adds a schedule: runs {describeCron(timed.schedule) ?? timed.schedule}
            {timed.input && ` with “${timed.input}”`}
            <button onClick={() => setTimed(null)}>Leave it out</button>
          </div>
        )}
      </section>
      <WorkflowChat
        current={body}
        name={isNew ? null : wf.name}
        onReplace={replace}
        canUndo={before?.key === key} // edited since: undoing would lose that
        onUndo={() => {
          if (!before) return;
          setWf(before.wf);
          setTimed(before.timed);
          setFromChat(before.fromChat);
          setBefore(null);
        }}
      />
      <div className="wf-editor-body">
        <ol className="wf-steps">
          {wf.steps.map((s, i) => (
            <li key={i} className={`card wf-step ${s.kind}`}>
              <div className="card-title">
                <span className="pill">
                  {s.kind === "agent" ? "Agent step" : s.kind === "remote" ? "Remote agent" : s.kind === "approval" ? names.approval_stop : "Branch"}
                </span>
                <input aria-label="Step name" className="mono wf-id" value={s.id} onChange={(e) => setStep(i, { id: e.target.value })} />
                <span className="spacer" />
                <button title="Up" aria-label="Move up" disabled={i === 0} onClick={() => move(i, -1)}>
                  ↑
                </button>
                <button title="Down" aria-label="Move down" disabled={i === wf.steps.length - 1} onClick={() => move(i, 1)}>
                  ↓
                </button>
                <button title="Remove" aria-label="Remove step" onClick={() => remove(i)}>
                  ✕
                </button>
              </div>
              {s.kind === "agent" && (
                <>
                  <label className="field">
                    <span>Agent</span>
                    <select value={s.agent ?? ""} onChange={(e) => setStep(i, { agent: e.target.value || null })}>
                      <option value="">Fathom itself</option>
                      {agents.map((a) => (
                        <option key={a} value={a}>
                          {a}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="field">
                    <span>Prompt</span>
                    <textarea rows={3} value={s.prompt ?? ""} onChange={(e) => setStep(i, { prompt: e.target.value })} />
                  </label>
                </>
              )}
              {s.kind === "remote" && (
                <>
                  <label className="field">
                    <span>Remote agent</span>
                    <select value={s.agent ?? ""} onChange={(e) => setStep(i, { agent: e.target.value })}>
                      {!remotes.includes(s.agent ?? "") && <option value={s.agent ?? ""}>{s.agent || "choose one"}</option>}
                      {remotes.map((a) => (
                        <option key={a} value={a}>
                          {a}
                        </option>
                      ))}
                    </select>
                    <small>It follows its own Run, Ask me or Block setting; not set, the run asks you before sending.</small>
                  </label>
                  <label className="field">
                    <span>Message</span>
                    <textarea rows={3} value={s.prompt ?? ""} onChange={(e) => setStep(i, { prompt: e.target.value })} />
                  </label>
                </>
              )}
              {s.kind === "approval" && (
                <label className="field">
                  <span>What you check</span>
                  <input value={s.text ?? ""} onChange={(e) => setStep(i, { text: e.target.value })} />
                </label>
              )}
              {s.kind === "branch" && (
                <div className="wf-rules">
                  {(s.rules ?? []).map((r, k) => (
                    <div key={k} className="row small">
                      If the reply says
                      <input
                        aria-label="Words"
                        value={r.contains}
                        onChange={(e) => setStep(i, { rules: (s.rules ?? []).map((x, m) => (m === k ? { ...x, contains: e.target.value } : x)) })}
                      />
                      go to
                      <Target
                        value={r.go}
                        options={later(i)}
                        onChange={(go) => setStep(i, { rules: (s.rules ?? []).map((x, m) => (m === k ? { ...x, go: go ?? "end" } : x)) })}
                        below={false}
                      />
                      <button aria-label="Remove rule" onClick={() => setStep(i, { rules: (s.rules ?? []).filter((_, m) => m !== k) })}>
                        ✕
                      </button>
                    </div>
                  ))}
                  <div className="row small">
                    <button onClick={() => setStep(i, { rules: [...(s.rules ?? []), { contains: "", go: "end" }] })}>Add a rule</button>
                    Otherwise go to
                    <Target value={s.otherwise ?? null} options={later(i)} onChange={(v) => setStep(i, { otherwise: v })} below />
                  </div>
                </div>
              )}
              {s.kind !== "branch" && (
                <div className="row small">
                  Then
                  <Target value={s.next ?? null} options={later(i)} onChange={(v) => setStep(i, { next: v })} below />
                </div>
              )}
            </li>
          ))}
        </ol>
        <aside className="wf-preview">
          {check?.ok && check.diagram ? <Diagram source={check.diagram} /> : null}
          {check && !check.ok && <div className="warning">{check.error}</div>}
        </aside>
      </div>
      <div className="row">
        <button onClick={() => add("agent")}>Add agent step</button>
        {remotes.length > 0 && <button onClick={() => add("remote")}>Add remote agent step</button>}
        <button onClick={() => add("approval")}>Add {lower(names.approval_stop)}</button>
        <button onClick={() => add("branch")}>Add branch</button>
      </div>
      {status}
    </div>
  );
}

function Target({
  value,
  options,
  onChange,
  below,
}: {
  value: string | null;
  options: string[];
  onChange: (v: string | null) => void;
  below: boolean;
}) {
  return (
    <select aria-label="Go to" value={value ?? ""} onChange={(e) => onChange(e.target.value || null)}>
      {below && <option value="">the step below</option>}
      {options.map((o) => (
        <option key={o} value={o}>
          {o}
        </option>
      ))}
      <option value="end">the end</option>
    </select>
  );
}

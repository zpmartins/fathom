import { useEffect, useRef, useState } from "react";
import { api, upload } from "../../api";
import { del, Field, Switch, useAction, useLoad } from "./common";
import { TOOL_HELP, ToolPicker } from "./agentTools";

// A drafted agent, as /api/settings/agent-kit returns it (core/agent_kit.py).
export type AgentDraft = {
  id?: string;
  name: string;
  description: string;
  tools: string[];
  model: string | null;
  prompt: string;
  schedule: string | null;
  schedule_text?: string;
  task: string;
  approvals: Rule[];
  notes: string[];
  template: string;
  origin: string;
  request: string;
  created?: string;
};
type Rule = { tool: string; source?: string; agent?: string; when?: string; decision: string; why?: string };
type Template = { id: string; label: string; hint: string; tools: string[]; schedule: string | null };
type Model = { name: string; kind: string; provider: string; model: string };
type ImportInfo = {
  name: string;
  description: string;
  tools: string[];
  files: string[];
  has_code: boolean;
  approvals: Rule[];
  conflict: string | null;
  conflict_plugin: string | null;
  warnings: string[];
};
type Kit = { tools: string[]; mcp_servers: string[]; default_model: string; names: string[] };

const KIT = "/settings/agent-kit";
const EXAMPLES = [
  "Every Friday at 4pm, write release notes from merged tickets",
  "Each morning, list my overdue to-dos and who I'm waiting on",
  "Answer questions about our platforms and their risks, read-only",
];

function rename(d: AgentDraft, name: string): AgentDraft {
  const esc = d.name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const re = new RegExp(`\\bthe ${esc} agent\\b`, "g");
  return {
    ...d,
    name,
    prompt: d.name ? d.prompt.replace(re, `the ${name} agent`) : d.prompt,
    task: d.name ? d.task.replace(re, `the ${name} agent`) : d.task,
  };
}

// The one review step every way of starting an agent ends in.
export function DraftReview({
  draft,
  kit,
  models,
  onCreated,
  onBack,
}: {
  draft: AgentDraft;
  kit: Kit;
  models: Model[];
  onCreated: (name: string) => void;
  onBack: () => void;
}) {
  const [d, setD] = useState(draft);
  const [keep, setKeep] = useState<boolean[]>(draft.approvals.map(() => true));
  const [scheduled, setScheduled] = useState(!!draft.schedule);
  const [showPrompt, setShowPrompt] = useState(false);
  const { busy, run, status } = useAction();
  useEffect(() => {
    setD(draft);
    setKeep(draft.approvals.map(() => true));
    setScheduled(!!draft.schedule);
  }, [draft]);
  const name = d.name.trim();
  const taken = kit.names.includes(name);
  const nameOk = /^[a-z][a-z0-9-]{0,63}$/.test(name) && !taken;
  const set = (patch: Partial<AgentDraft>) => setD({ ...d, ...patch });

  async function create() {
    const body = {
      ...d,
      name,
      schedule: scheduled ? d.schedule : null,
      task: scheduled ? d.task : "",
      approvals: d.approvals.filter((_, i) => keep[i]),
    };
    delete (body as Partial<AgentDraft>).id;
    delete (body as Partial<AgentDraft>).created;
    delete (body as Partial<AgentDraft>).schedule_text;
    delete (body as Partial<AgentDraft>).notes;
    const out = await run(() =>
      api<{ agent: { name: string } }>(`${KIT}/create`, {
        method: "POST",
        body: { draft: body, draft_id: d.id ?? null },
      }),
    );
    if (out) onCreated(out.agent.name);
  }

  return (
    <div className="newform agent-review">
      <div className="card-title">
        <span>Review the new agent</span>
        <span className="pill">{d.origin === "ai" ? "drafted by AI" : d.origin === "chat" ? "drafted in chat" : d.origin === "template" ? "from a template" : "drafted from your words"}</span>
      </div>
      {d.notes.length > 0 && (
        <ul className="draft-notes">
          {d.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
      <div className="grid2">
        <Field label="Name" hint={taken ? "An agent with this name exists." : "Lowercase letters, digits, hyphens."}>
          <input className="mono" value={d.name} onChange={(e) => setD(rename(d, e.target.value))} />
        </Field>
        <Field label="Model" hint="Empty uses the default. Add models in Keys & models.">
          <select value={d.model ?? ""} onChange={(e) => set({ model: e.target.value || null })}>
            <option value="">default ({kit.default_model})</option>
            {models
              .filter((m) => m.kind === "chat")
              .map((m) => (
                <option key={m.name} value={m.name}>
                  {m.name} ({m.provider} {m.model})
                </option>
              ))}
          </select>
        </Field>
      </div>
      <Field label="What it is for" hint="The orchestrator reads this to decide when to hand work to it.">
        <textarea rows={2} value={d.description} onChange={(e) => set({ description: e.target.value })} />
      </Field>
      <ToolPicker tools={d.tools} all={kit.tools.filter((t) => t !== "tools.py")} servers={kit.mcp_servers} onChange={(tools) => set({ tools })} />
      <p className="muted small">
        {d.tools.length === 0
          ? "With no tools it can only answer from what it is told."
          : d.tools.map((t) => (TOOL_HELP[t] ? `${t}: ${TOOL_HELP[t]}` : t)).join(" · ")}
        . Every tool call still follows your approval rules.
      </p>
      <div className="field">
        <Switch checked={scheduled} onChange={setScheduled} label="Run it on a schedule" />
        {scheduled && (
          <div className="grid2">
            <Field label="When (cron)" hint={d.schedule_text && d.schedule === draft.schedule ? d.schedule_text : "minute hour day month weekday, e.g. 0 16 * * 5"}>
              <input className="mono" value={d.schedule ?? ""} placeholder="0 9 * * 1-5" onChange={(e) => set({ schedule: e.target.value })} />
            </Field>
            <Field label="What each run asks" hint="Becomes a routine (Settings → Schedules).">
              <input value={d.task} placeholder={`Use the ${name || "new"} agent: ...`} onChange={(e) => set({ task: e.target.value })} />
            </Field>
          </div>
        )}
      </div>
      {d.approvals.length > 0 && (
        <div className="field">
          <span>Approval rules for this agent</span>
          {d.approvals.map((r, i) => (
            <label key={i} className="rule-pick">
              <input type="checkbox" checked={keep[i]} onChange={(e) => setKeep(keep.map((k, j) => (j === i ? e.target.checked : k)))} />
              <span className={`pill ${r.decision === "allow" ? "done" : r.decision === "deny" ? "error" : "waiting"}`}>{r.decision}</span>
              <code>{r.tool}</code>
              <span className="muted">from {r.source ?? "any source"}</span>
              {r.why && <small className="muted">{r.why}</small>}
            </label>
          ))}
        </div>
      )}
      <div className="field">
        <button type="button" className="linkish" onClick={() => setShowPrompt(!showPrompt)}>
          {showPrompt ? "Hide" : "Show"} the instructions (prompt.md)
        </button>
        {showPrompt && (
          <textarea className="prompt" value={d.prompt} onChange={(e) => set({ prompt: e.target.value })} aria-label="Instructions" />
        )}
      </div>
      <div className="row">
        <span className="muted small">
          {name || "?"} · {d.tools.length} tools · {d.model || "default model"}
          {scheduled && d.schedule ? ` · runs ${d.schedule === draft.schedule && d.schedule_text ? d.schedule_text : d.schedule}` : ""}
        </span>
        <span className="spacer" />
        <button type="button" onClick={onBack} disabled={busy}>
          Back
        </button>
        <button className="primary" type="button" onClick={create} disabled={busy || !nameOk || !d.description.trim()}>
          Create agent
        </button>
      </div>
      {status}
    </div>
  );
}

function ImportPanel({ kit, onDone }: { kit: Kit; onDone: (names: string[]) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [infos, setInfos] = useState<ImportInfo[] | null>(null);
  const [name, setName] = useState("");
  const [replace, setReplace] = useState(false);
  const [allowCode, setAllowCode] = useState(false);
  const [withRules, setWithRules] = useState(false);
  const { busy, run, status, setError } = useAction();
  const input = useRef<HTMLInputElement>(null);

  function query(dry: boolean) {
    const q = new URLSearchParams({ filename: file?.name ?? "" });
    if (dry) q.set("dry_run", "true");
    if (name.trim() && infos?.length === 1 && name.trim() !== infos[0].name) q.set("name", name.trim());
    if (replace) q.set("replace", "true");
    if (allowCode) q.set("allow_code", "true");
    if (withRules) q.set("with_approvals", "true");
    return `${KIT}/import?${q}`;
  }

  async function pick(f: File | null) {
    setFile(f);
    setInfos(null);
    setError(null);
    if (!f) return;
    const q = new URLSearchParams({ filename: f.name, dry_run: "true" });
    const out = await run(() => upload<{ agents: ImportInfo[] }>(`${KIT}/import?${q}`, f));
    if (out) {
      setInfos(out.agents);
      setName(out.agents.length === 1 ? out.agents[0].name : "");
    }
  }

  async function install() {
    if (!file) return;
    const out = await run(() => upload<{ agents: { name: string }[] }>(query(false), file));
    if (out) onDone(out.agents.map((a) => a.name));
  }

  const code = infos?.some((i) => i.has_code) ?? false;
  const rules = infos?.some((i) => i.approvals.length > 0) ?? false;
  const single = infos?.length === 1 ? infos[0] : null;
  const renamed = single && name.trim() && name.trim() !== single.name;
  const conflicts = (infos ?? []).filter((i) => i.conflict && !renamed);
  const pluginClash = conflicts.some((i) => i.conflict === "plugin");
  const nameTaken = renamed ? kit.names.includes(name.trim()) : false;
  return (
    <div className="import-agent">
      <div className="row">
        <input
          ref={input}
          type="file"
          accept=".yaml,.yml,.zip"
          aria-label="Agent file"
          onChange={(e) => pick(e.target.files?.[0] ?? null)}
        />
      </div>
      <p className="muted small">
        A <code>.agent.yaml</code> file (one agent) or a <code>.zip</code> of an agent folder, or of several.
      </p>
      {infos?.map((i) => (
        <div key={i.name} className="card import-preview">
          <div className="card-title">
            <span className="mono">{i.name}</span>
            <span className="sub">{i.description}</span>
          </div>
          <div className="muted small">
            tools: {i.tools.join(", ") || "none"} · files: {i.files.join(", ")}
          </div>
          {i.has_code && <div className="error">Includes Python code (tools.py) that runs inside Fathom.</div>}
          {i.conflict && !renamed && (
            <div className="warn">
              {i.conflict === "plugin"
                ? `An agent named ${i.name} comes from the ${i.conflict_plugin} plugin: give this one another name.`
                : `You already have ${i.conflict === "builtin" ? "a built-in" : "an"} agent named ${i.name}.`}
            </div>
          )}
          {i.warnings.map((w) => (
            <div key={w} className="muted small">
              Note: {w}
            </div>
          ))}
          {i.approvals.map((r, k) => (
            <div key={k} className="muted small">
              Rule in the file: {r.decision} <code>{r.tool}</code> from {r.source ?? "any source"}
            </div>
          ))}
        </div>
      ))}
      {infos && (
        <>
          {single && (
            <Field label="Import as" hint={nameTaken ? "An agent with this name exists." : "Change the name to keep both."}>
              <input className="mono" value={name} onChange={(e) => setName(e.target.value)} />
            </Field>
          )}
          <div className="row wrap">
            {conflicts.length > 0 && !pluginClash && (
              <Switch checked={replace} onChange={setReplace} label="Replace the one I have" />
            )}
            {code && <Switch checked={allowCode} onChange={setAllowCode} label="I trust this code" />}
            {rules && <Switch checked={withRules} onChange={setWithRules} label="Add its approval rules" />}
            <span className="spacer" />
            <button
              className="primary"
              onClick={install}
              disabled={busy || pluginClash || nameTaken || (code && !allowCode) || (conflicts.length > 0 && !replace)}
            >
              Import
            </button>
          </div>
        </>
      )}
      {status}
    </div>
  );
}

// "New agent": describe it, pick a template, import a file, or review a
// draft from chat. Every path ends in DraftReview.
export function AgentStart({
  kit,
  models,
  onCreated,
  onCancel,
  initial,
}: {
  kit: Kit;
  models: Model[];
  onCreated: (name: string) => void;
  onCancel: () => void;
  initial?: AgentDraft | null;
}) {
  const [text, setText] = useState("");
  const [draft, setDraft] = useState<AgentDraft | null>(initial ?? null);
  const [mode, setMode] = useState<"describe" | "import">("describe");
  const templates = useLoad<{ templates: Template[] }>(`${KIT}/templates`).data?.templates ?? [];
  const chat = useLoad<{ drafts: AgentDraft[] }>(`${KIT}/drafts`);
  const { busy, run, status } = useAction();
  useEffect(() => {
    if (initial) setDraft(initial);
  }, [initial]);

  async function make(ai: boolean) {
    const out = await run(() => api<AgentDraft>(`${KIT}/draft`, { method: "POST", body: { text, ai } }));
    if (out) setDraft(out);
  }
  async function fromTemplate(id: string) {
    const out = await run(() =>
      api<AgentDraft>(`${KIT}/draft`, { method: "POST", body: { template: id, about: text.trim() } }),
    );
    if (out) setDraft(out);
  }
  async function discard(id: string) {
    const ok = await run(() => del(`${KIT}/drafts/${id}`));
    if (ok) chat.reload();
  }

  if (draft) {
    return (
      <DraftReview
        draft={draft}
        kit={kit}
        models={models}
        onBack={() => setDraft(null)}
        onCreated={(n) => {
          chat.reload();
          onCreated(n);
        }}
      />
    );
  }
  const drafts = chat.data?.drafts ?? [];
  return (
    <div className="newform agent-start">
      <div className="row">
        <div className="seg-control" role="tablist">
          <button role="tab" aria-selected={mode === "describe"} className={mode === "describe" ? "on" : ""} onClick={() => setMode("describe")}>
            Describe it
          </button>
          <button role="tab" aria-selected={mode === "import"} className={mode === "import" ? "on" : ""} onClick={() => setMode("import")}>
            Import a file
          </button>
        </div>
        <span className="spacer" />
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
      {mode === "describe" ? (
        <>
          <Field label="What should the agent do?" hint="Say what it works on, which tools or services it uses, and when it should run. You review everything before it is made.">
            <textarea
              rows={3}
              value={text}
              autoFocus
              placeholder={EXAMPLES[0]}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && text.trim()) make(false);
              }}
            />
          </Field>
          <div className="row wrap">
            {!text &&
              EXAMPLES.slice(1).map((x) => (
                <button key={x} type="button" className="chip" onClick={() => setText(x)}>
                  {x}
                </button>
              ))}
            <span className="spacer" />
            <button type="button" onClick={() => make(true)} disabled={busy || !text.trim()} title="One call to your default model">
              Draft with AI
            </button>
            <button className="primary" type="button" onClick={() => make(false)} disabled={busy || !text.trim()}>
              Draft it
            </button>
          </div>
          <div className="field">
            <span>Or start from a template</span>
            <div className="choices">
              {templates.map((t) => (
                <button key={t.id} type="button" className="choice" onClick={() => fromTemplate(t.id)} disabled={busy}>
                  <b>{t.label}</b>
                  <small>{t.hint}</small>
                </button>
              ))}
            </div>
          </div>
          {drafts.length > 0 && (
            <div className="field">
              <span>Drafted in chat</span>
              {drafts.map((x) => (
                <div key={x.id} className="row chat-draft">
                  <span className="mono">{x.name}</span>
                  <span className="sub muted">{x.description}</span>
                  <span className="spacer" />
                  <button onClick={() => discard(x.id!)} disabled={busy}>
                    Discard
                  </button>
                  <button className="primary" onClick={() => setDraft(x)}>
                    Review
                  </button>
                </div>
              ))}
            </div>
          )}
        </>
      ) : (
        <ImportPanel kit={kit} onDone={(names) => onCreated(names[0])} />
      )}
      {status}
    </div>
  );
}

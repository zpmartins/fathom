import { useEffect, useState } from "react";
import { api, download } from "../../api";
import { DryRun } from "../../components/DryRun";
import { useNames } from "../../naming";
import { AgentStart } from "./AgentCreate";
import { RemoteAgents } from "./RemoteAgents";
import { ToolPicker } from "./agentTools";
import { AgentLimitForm, type AgentsUsage, type AgentUsage, num, runningCost } from "./Limits";
import { del, Field, SourcePill, Switch, useAction, useLoad } from "./common";

type Agent = {
  name: string;
  description: string;
  model: string | null;
  enabled: boolean;
  tools: string[];
  skills: string[];
  mcp_expose: boolean;
  prompt: string;
  prompt_editable: boolean;
  source: "builtin" | "override" | "custom";
  in_user_dir: boolean;
  has_tools_py: boolean;
  plugin: string | null;
};
type AgentsData = {
  agents: Agent[];
  errors: { name: string; error: string }[];
  tools: string[];
  default_model: string;
  mcp_agents_on?: boolean;
  user_dir: string | null;
  mcp_servers: string[];
};
type Model = { name: string; kind: string; provider: string; model: string };

function AgentEditor({
  agent,
  data,
  models,
  usage,
  onLimits,
  onSaved,
  onCopied,
}: {
  agent: Agent;
  usage?: AgentUsage;
  onLimits: () => void;
  data: AgentsData;
  models: Model[];
  onSaved: () => void;
  onCopied: (name: string) => void;
}) {
  const [draft, setDraft] = useState(agent);
  const { busy, run, status } = useAction();
  const names = useNames();
  useEffect(() => setDraft(agent), [agent]);
  const dirty = JSON.stringify(draft) !== JSON.stringify(agent);
  const set = (patch: Partial<Agent>) => setDraft({ ...draft, ...patch });

  async function save() {
    const body: Record<string, unknown> = {
      description: draft.description,
      model: draft.model || null,
      enabled: draft.enabled,
      mcp_expose: draft.mcp_expose,
      tools: draft.tools,
      skills: draft.skills,
    };
    if (draft.prompt_editable && draft.prompt !== agent.prompt) body.prompt = draft.prompt;
    const ok = await run(
      () => api(`/settings/agents/${agent.name}`, { method: "PUT", body }),
      agent.source === "builtin"
        ? `Saved. Your copy of ${agent.name} now overrides the built-in.`
        : "Saved.",
    );
    if (ok) onSaved();
  }

  async function remove() {
    const what =
      agent.source === "override"
        ? `Reset ${agent.name} to the built-in? Your changes to it are deleted.`
        : `Delete the agent ${agent.name} and its folder?`;
    if (!window.confirm(what)) return;
    const ok = await run(() => del(`/settings/agents/${agent.name}`));
    if (ok) onSaved();
  }

  const [copying, setCopying] = useState<string | null>(null);
  const freeName = (base: string) => {
    const names = new Set(data.agents.map((a) => a.name));
    let n = base;
    for (let i = 2; names.has(n); i++) n = `${base}-${i}`;
    return n;
  };
  async function duplicate() {
    const name = copying ?? "";
    const ok = await run(() =>
      api("/settings/agent-kit/copy", { method: "POST", body: { source: agent.name, name } }),
    );
    if (ok) {
      setCopying(null);
      onCopied(name);
    }
  }
  async function exportIt() {
    const file = agent.has_tools_py ? `${agent.name}.zip` : `${agent.name}.agent.yaml`;
    await run(() => download(`/settings/agent-kit/export/${agent.name}`, file), `Saved ${file}.`);
  }

  const chatModels = models.filter((m) => m.kind === "chat");
  return (
    <div className="item-body">
      {agent.source === "builtin" && (
        <div className="muted">
          A built-in agent. Saving makes your own copy in{" "}
          <code>{data.user_dir ?? "<Fathom home>/agents"}</code>, which replaces it; you can
          reset it later.
        </div>
      )}
      <Field label="Description" hint="The orchestrator routes work on this text: say what it handles and what it doesn't.">
        <textarea rows={3} value={draft.description} onChange={(e) => set({ description: e.target.value })} />
      </Field>
      <div className="grid2">
        <Field label="Model" hint="Add or change models, and the default, in Keys & models.">
          <select value={draft.model ?? ""} onChange={(e) => set({ model: e.target.value || null })}>
            <option value="">default ({data.default_model})</option>
            {chatModels.map((m) => (
              <option key={m.name} value={m.name}>
                {m.name} — {m.provider}:{m.model}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Skills" hint="Comma separated.">
          <input
            value={draft.skills.join(", ")}
            onChange={(e) =>
              set({ skills: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) })
            }
          />
        </Field>
      </div>
      <ToolPicker
        tools={draft.tools}
        all={data.tools}
        servers={data.mcp_servers}
        onChange={(tools) => set({ tools })}
      />
      <Field
        label="Prompt"
        hint={
          draft.prompt_editable
            ? "prompt.md: the agent's instructions."
            : "This prompt holds a secret value, shown masked. Edit prompt.md in the agent folder instead."
        }
      >
        <textarea
          className="prompt"
          value={draft.prompt}
          readOnly={!draft.prompt_editable}
          onChange={(e) => set({ prompt: e.target.value })}
        />
      </Field>
      {agent.plugin && (
        <div className="muted small">
          Installed by the {agent.plugin} plugin: turning the plugin off in Settings → Integrations removes it.
          Duplicate it to make your own version.
        </div>
      )}
      {copying !== null && (
        <div className="row">
          <input
            className="mono"
            aria-label="New agent name"
            value={copying}
            onChange={(e) => setCopying(e.target.value)}
            autoFocus
          />
          <button onClick={() => setCopying(null)} disabled={busy}>
            Cancel
          </button>
          <button className="primary" onClick={duplicate} disabled={busy || !/^[a-z][a-z0-9-]{0,63}$/.test(copying)}>
            Make the copy
          </button>
        </div>
      )}
      <div className="row">
        <Switch checked={draft.enabled} onChange={(enabled) => set({ enabled })} label="Enabled" />
        <span title="Other tools that connect to Fathom's MCP server (Claude Code, Claude Desktop, another agent) can give this agent a task, when the agents group is on in mcp_server.expose. Anything it would send or change outside Fathom waits for you.">
          <Switch checked={draft.mcp_expose} onChange={(mcp_expose) => set({ mcp_expose })} label={names.offer_to_tools} />
        </span>
        <span className="spacer" />
        <button onClick={() => setCopying(freeName(`${agent.name}-copy`))} disabled={busy || copying !== null} title="A new agent of your own, starting from this one">
          Duplicate
        </button>
        <button onClick={exportIt} disabled={busy} title="Save as a file to share or keep">
          Export
        </button>
        {agent.in_user_dir && !agent.plugin && (
          <button className="danger" onClick={remove} disabled={busy}>
            {agent.source === "override" ? "Reset to built-in" : "Delete"}
          </button>
        )}
        <button onClick={() => setDraft(agent)} disabled={!dirty || busy}>
          Discard
        </button>
        <button className="primary" onClick={save} disabled={!dirty || busy}>
          Save
        </button>
      </div>
      {draft.mcp_expose && (
        <p className="muted small">
          {data.mcp_agents_on ? (
            <>
              Other tools connected to Fathom (<code>/mcp</code> in <code>fathom serve</code>) can give it a task with{" "}
              <code>run_agent</code>
              {agent.mcp_expose ? (
                <>
                  {" "}or <code>agent_{agent.name.replace(/-/g, "_")}</code>
                </>
              ) : (
                <>, and as <code>agent_{agent.name.replace(/-/g, "_")}</code> after Fathom restarts</>
              )}
              . What it would send or change outside Fathom waits for you.
            </>
          ) : (
            <>
              Other tools cannot reach it yet: add <code>agents</code> to <code>mcp_server.expose</code> in{" "}
              <code>config.yaml</code> and restart <code>fathom serve</code>.
            </>
          )}
        </p>
      )}
      {status}
      {usage && (
        <div className="agent-cost">
          <h4>Cost and limits</h4>
          <p className="muted small">
            This month: {runningCost(usage)}
            {usage.calls > 0 && (
              <>
                {" "}in {usage.calls.toLocaleString()} model calls, {num(usage.input + usage.output)} tokens
                {usage.largest_request > 0 && `, ${num(usage.largest_request)} in its largest request`}
              </>
            )}
            . At a limit Fathom pauses and asks you: go on, let the main agent finish on its own model, or stop.
          </p>
          <AgentLimitForm a={usage} onSaved={onLimits} />
        </div>
      )}
      {agent.enabled && <DryRun agent={agent.name} />}
    </div>
  );
}

export function Agents() {
  const names = useNames();
  const { data, error, reload } = useLoad<AgentsData>("/settings/agents");
  const models = useLoad<{ models: Model[] }>("/settings/models").data?.models ?? [];
  const usage = useLoad<AgentsUsage>("/usage");
  const used = new Map(usage.data?.by_agent?.map((u) => [u.agent, u]));
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const enabled = data?.agents.filter((a) => a.enabled).length ?? 0;
  return (
    <div className="page">
      <div className="section-head">
        <h2>Agents</h2>
        <button className="primary" onClick={() => setAdding(true)} disabled={adding}>
          New agent
        </button>
      </div>
      <p className="muted">
        The specialists the orchestrator delegates to. {data && `${enabled} of ${data.agents.length} enabled.`}{" "}
        Changes apply to the next message.
      </p>
      {error && <div className="error">{error}</div>}
      {adding && data && (
        <AgentStart
          kit={{
            tools: data.tools,
            mcp_servers: data.mcp_servers,
            default_model: data.default_model,
            names: [...data.agents.map((a) => a.name), ...data.errors.map((e) => e.name)],
          }}
          models={models}
          onCancel={() => setAdding(false)}
          onCreated={(n) => {
            setAdding(false);
            setOpen(n);
            reload();
          }}
        />
      )}
      {data?.errors.map((e) => (
        <div className="error" key={e.name}>
          <b>{e.name}</b> did not load: {e.error}
        </div>
      ))}
      <div className="list">
        {data?.agents.map((a) => (
          <div key={a.name} className={`item ${open === a.name ? "open" : ""} ${a.enabled ? "" : "off"}`}>
            <div className="item-head" onClick={() => setOpen(open === a.name ? null : a.name)}>
              <span className="name mono">{a.name}</span>
              <SourcePill source={a.source} />
              {a.plugin && <span className="pill">plugin</span>}
              <span className="sub">{a.description}</span>
              <span className="pill" title={a.model ? "its own model" : "the default model"}>
                {a.model ?? `${data.default_model} (default)`}
              </span>
              {(used.get(a.name)?.calls ?? 0) > 0 && (
                <span className={`pill limit-${used.get(a.name)!.level}`} title="this month so far">
                  {runningCost(used.get(a.name)!)}
                </span>
              )}
              {a.mcp_expose && (
                <span className="pill" title={`${names.offer_to_tools}: agent_${a.name.replace(/-/g, "_")}`}>
                  MCP
                </span>
              )}
              {!a.enabled && <span className="pill error">off</span>}
            </div>
            {open === a.name && (
              <AgentEditor
                agent={a}
                data={data}
                models={models}
                usage={used.get(a.name)}
                onLimits={usage.reload}
                onSaved={reload}
                onCopied={(n) => {
                  setOpen(n);
                  reload();
                }}
              />
            )}
          </div>
        ))}
      </div>
      <RemoteAgents />
    </div>
  );
}

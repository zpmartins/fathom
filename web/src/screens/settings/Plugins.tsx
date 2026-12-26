import { useState } from "react";
import { api } from "../../api";
import { Field, useAction, useLoad } from "./common";
import { ConnectionsCard, ServerPicker, type Server } from "./Connections";
import { IssueTodosCard } from "./IssueTodos";
import { MailCaptureCard } from "./MailCapture";
import { describeCron } from "./Schedules";

type Plugin = {
  name: string;
  title: string;
  description: string;
  homepage: string;
  needs: string;
  setup: string;
  settings: Record<string, { help?: string; default?: string; optional?: boolean; kind?: string }>;
  secrets: Record<string, { help?: string; optional?: boolean }>;
  servers: string[];
  rules: { source: string; tool: string; decision: string }[];
  agents: string[];
  enabled: boolean;
  values: Record<string, string>;
  missing_secrets: string[];
};

// One integration: what it adds, its settings and secrets, on or off.
function PluginCard({ p, servers, onChanged }: { p: Plugin; servers: Server[]; onChanged: () => void }) {
  const [open, setOpen] = useState(false);
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(Object.entries(p.settings).map(([k, s]) => [k, p.values[k] ?? s.default ?? ""])),
  );
  const [secrets, setSecrets] = useState<Record<string, string>>({});
  const [replace, setReplace] = useState(false);
  const { busy, run, status } = useAction();

  const turnOn = async () => {
    const out = await run(
      () => api<{ missing_secrets: string[] }>(`/settings/plugins/${p.name}`, { method: "POST", body: { settings: values, secrets, replace } }),
      `${p.title} is ${p.enabled ? "updated" : "on"}.${p.servers.length ? " Check its servers in MCP servers → Test." : ""}`,
    );
    if (out) {
      setSecrets({});
      onChanged();
    }
  };
  const turnOff = async () => {
    const out = await run(() => api(`/settings/plugins/${p.name}`, { method: "DELETE" }), `${p.title} is off.`);
    if (out) onChanged();
  };

  return (
    <section className={`card plugin ${p.enabled ? "on" : ""}`}>
      <div className="card-title">
        <span>{p.title}</span>
        {p.enabled && <span className="pill done">on</span>}
        {p.enabled && p.missing_secrets.length > 0 && <span className="pill waiting">needs {p.missing_secrets.join(", ")}</span>}
        <span className="spacer" />
        <button aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Close" : p.enabled ? "Settings" : "Set up"}
        </button>
      </div>
      <p className="muted small">{p.description}</p>
      {open && (
        <div className="plugin-body">
          <div className="small">
            {p.servers.length > 0 && (
              <>
                Adds MCP servers <b>{p.servers.join(", ")}</b>.{" "}
              </>
            )}
            {p.agents.length > 0 && (
              <>
                Brings the agent{p.agents.length > 1 ? "s" : ""} <b>{p.agents.join(", ")}</b>.
              </>
            )} {p.needs && <>Needs {p.needs} </>}
            {p.homepage && (
              <a href={p.homepage} target="_blank" rel="noreferrer noopener">
                About it
              </a>
            )}
          </div>
          {Object.entries(p.settings).map(([k, s]) => (
            <Field key={k} label={k} hint={s.help}>
              {s.kind === "server" ? (
                <ServerPicker label={k} servers={servers} value={values[k] ?? ""} onChange={(v) => setValues({ ...values, [k]: v })} />
              ) : (
                <input value={values[k] ?? ""} onChange={(e) => setValues({ ...values, [k]: e.target.value })} aria-label={k} />
              )}
            </Field>
          ))}
          {Object.entries(p.secrets).map(([k, s]) => (
            <Field key={k} label={k} hint={`${s.help ?? ""}${p.missing_secrets.includes(k) ? "" : " (set; leave empty to keep)"}`}>
              <input
                type="password"
                autoComplete="off"
                value={secrets[k] ?? ""}
                onChange={(e) => setSecrets({ ...secrets, [k]: e.target.value })}
                aria-label={k}
              />
            </Field>
          ))}
          <details className="small">
            <summary>Approval rules it adds ({p.rules.length})</summary>
            <ul className="plain">
              {p.rules.map((r, i) => (
                <li key={i}>
                  <code>{r.source}</code> <code>{r.tool}</code> → <b>{r.decision}</b>
                </li>
              ))}
            </ul>
          </details>
          {p.setup && <pre className="plugin-setup">{p.setup}</pre>}
          <label className="check">
            <input type="checkbox" checked={replace} onChange={(e) => setReplace(e.target.checked)} /> Replace MCP servers or
            agents of the same name that I set up myself
          </label>
          <div className="row">
            <button className="primary" disabled={busy} onClick={turnOn}>
              {p.enabled ? "Save" : "Turn on"}
            </button>
            {p.enabled && (
              <button disabled={busy} onClick={turnOff}>
                Turn off
              </button>
            )}
          </div>
          {status}
        </div>
      )}
    </section>
  );
}

export function Plugins() {
  const { data, error, reload } = useLoad<{ plugins: Plugin[] }>("/settings/plugins");
  const { data: mcp } = useLoad<{ servers?: Server[] }>("/settings/connections");
  // A changed connection shows in the cards that use it.
  const [turn, setTurn] = useState(0);
  if (error) return <div className="error">{error}</div>;
  if (!data) return <div className="muted">Loading…</div>;
  return (
    <div className="plugins">
      <h3>Integrations</h3>
      <p className="muted small">
        Fathom is tied to no service: your mail, calendar, chat, issues and team wiki are the MCP servers you add under MCP
        servers. Here you say which one does which job, and turn on agents that work with them.
      </p>
      <ConnectionsCard onChanged={() => setTurn(turn + 1)} />
      <MailCaptureCard key={`mail-${turn}`} describe={describeCron} />
      <IssueTodosCard key={`issues-${turn}`} />
      <h3>Agents for your tools</h3>
      {data.plugins.map((p) => (
        <PluginCard key={`${p.name}:${p.enabled}`} p={p} servers={mcp?.servers ?? []} onChanged={reload} />
      ))}
    </div>
  );
}

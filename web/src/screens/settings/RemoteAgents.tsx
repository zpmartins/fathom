// Remote agents over A2A (F-042): trusted agents elsewhere that Fathom can
// hand a task to. Fathom only calls out. Each agent has the usual Run, Ask me
// or Block setting; not set, it asks. Its answers count as outside content.
import { useState } from "react";
import { api } from "../../api";
import { useNames } from "../../naming";
import { useAction, useLoad } from "./common";

type Perm = "run" | "ask" | "block";
type RemoteAgent = {
  name: string;
  url: string;
  description: string;
  token: string | null;
  token_set: boolean;
  permission: Perm | null;
  card_name: string;
  card_description: string;
  skills: string[];
  endpoint: string;
  version: string;
  checked: string | null;
};
type Listing = { agents: RemoteAgent[]; error: string | null; dummy: boolean };

const PERMS: { id: Perm; label: string; hint: string }[] = [
  { id: "run", label: "Run", hint: "Sends the task without asking" },
  { id: "ask", label: "Ask me", hint: "Waits for your approval each time" },
  { id: "block", label: "Block", hint: "Never sends anything to it" },
];

export function RemoteAgents() {
  const names = useNames();
  const { data, error, reload } = useLoad<Listing>("/settings/remote-agents");
  const { busy, run, status, setMsg } = useAction();
  const [form, setForm] = useState<{ name: string; url: string; description: string; token: string } | null>(null);
  if (!data || !Array.isArray(data.agents)) return error ? <div className="error">{error}</div> : null;

  async function add() {
    if (!form) return;
    const ok = await run(() =>
      api(`/settings/remote-agents/${encodeURIComponent(form.name.trim())}`, {
        method: "PUT",
        body: { url: form.url, description: form.description, token: form.token || null, new: true },
      }),
    );
    if (ok) {
      setForm(null);
      setMsg(`Listed ${form.name}. Press Check to read its Agent Card.`);
      reload();
    }
  }
  async function setPerm(a: RemoteAgent, permission: Perm) {
    const ok = await run(() => api(`/settings/remote-agents/${encodeURIComponent(a.name)}/permission`, { method: "PUT", body: { permission } }));
    if (ok) reload();
  }
  async function check(a: RemoteAgent) {
    const ok = await run(() => api<RemoteAgent>(`/settings/remote-agents/${encodeURIComponent(a.name)}/check`, { method: "POST" }));
    if (ok) {
      setMsg(`${a.name}: ${ok.card_name || "card read"}.`);
      reload();
    }
  }
  async function remove(a: RemoteAgent) {
    if (!window.confirm(`Remove the remote agent ${a.name}?`)) return;
    const ok = await run(() => api(`/settings/remote-agents/${encodeURIComponent(a.name)}`, { method: "DELETE" }));
    if (ok) reload();
  }

  return (
    <section className="card remote-agents" data-testid="remote-agents">
      <div className="card-title">
        <span>Remote agents</span>
        {data.dummy && <span className="pill waiting">dummy mode: nothing is sent</span>}
        <span className="spacer" />
        {!form && (
          <button className="primary" onClick={() => setForm({ name: "", url: "https://", description: "", token: "" })}>
            Add remote agent
          </button>
        )}
      </div>
      <p className="muted small">
        Trusted agents elsewhere (over A2A) that Fathom can hand a task to, in chat or as a step in {names.workflows}. Fathom only
        calls out; nothing listens for them. Each one is <b>Run</b>, <b>Ask me</b> (waits in {names.waiting}) or <b>Block</b>; not set, it
        asks. What one answers counts as outside content, so later calls that send things out ask you.
      </p>
      {data.error && <div className="error">{data.error}</div>}
      {form && (
        <div className="remote-form">
          <label className="field">
            <span>Name</span>
            <input value={form.name} placeholder="partner-research" onChange={(e) => setForm({ ...form, name: e.target.value })} />
          </label>
          <label className="field">
            <span>Address</span>
            <input value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })} />
            <small>Its Agent Card, or its https:// address (Fathom reads /.well-known/agent-card.json there).</small>
          </label>
          <label className="field">
            <span>What it is for</span>
            <input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
          </label>
          <label className="field">
            <span>Token secret (optional)</span>
            <input value={form.token} placeholder="PARTNER_AGENT_TOKEN" onChange={(e) => setForm({ ...form, token: e.target.value })} />
            <small>The name of a secret in Settings → Keys holding its bearer token; never the token itself.</small>
          </label>
          <div className="row">
            <button className="primary" disabled={busy || !form.name.trim()} onClick={add}>
              Add
            </button>
            <button disabled={busy} onClick={() => setForm(null)}>
              Cancel
            </button>
          </div>
        </div>
      )}
      {data.agents.length === 0 && !form && <p className="muted small">No remote agents listed.</p>}
      {data.agents.map((a) => (
        <div key={a.name} className="remote-agent">
          <div className="row">
            <b className="mono">{a.name}</b>
            {a.card_name && <span className="small">{a.card_name}</span>}
            {a.version && <span className="pill">A2A {a.version}</span>}
            {a.permission === null && <span className="pill waiting">not set: asks</span>}
            {a.token && !a.token_set && <span className="pill error">{a.token} not set</span>}
            <span className="spacer" />
            <div className="seg-control" role="radiogroup" aria-label={`Setting for ${a.name}`}>
              {PERMS.map((p) => (
                <button
                  key={p.id}
                  role="radio"
                  aria-checked={a.permission === p.id}
                  className={`${a.permission === p.id ? "on" : ""} ${p.id === "run" ? "allow" : p.id === "block" ? "deny" : "ask"}`}
                  title={p.hint}
                  disabled={busy}
                  onClick={() => setPerm(a, p.id)}
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>
          <div className="small muted mono">{a.url}</div>
          {(a.description || a.card_description) && <div className="small">{a.description || a.card_description}</div>}
          {a.skills.length > 0 && <div className="small muted">Skills: {a.skills.join(", ")}</div>}
          <div className="row small">
            <span className="muted">{a.checked ? `Card read ${new Date(a.checked).toLocaleString()}` : "Card not read yet"}</span>
            <span className="spacer" />
            <button disabled={busy} onClick={() => check(a)}>
              Check
            </button>
            <button disabled={busy} onClick={() => remove(a)}>
              Remove
            </button>
          </div>
        </div>
      ))}
      {status}
    </section>
  );
}

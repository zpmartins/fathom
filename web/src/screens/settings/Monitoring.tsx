import { useState } from "react";
import { api } from "../../api";
import { Field, Switch, useAction, useLoad } from "./common";

type State = {
  enabled: boolean;
  endpoint: string;
  project: string;
  api_key_env: string;
  workspace_id: string | null;
  content: boolean;
  key_set: boolean;
  dummy: boolean;
  endpoints: { us: string; eu: string };
};
type Form = { where: "us" | "eu" | "own"; own: string; project: string; workspace: string; content: boolean };

function formOf(d: State): Form {
  const where = d.endpoint === d.endpoints.us ? "us" : d.endpoint === d.endpoints.eu ? "eu" : "own";
  return {
    where,
    own: where === "own" ? d.endpoint : "",
    project: d.project,
    workspace: d.workspace_id ?? "",
    content: d.content,
  };
}

// Agent runs in LangSmith (config.yaml `tracing:`, F-051). Off by default, and
// the notice says what leaves the computer before the switch is turned.
export function Monitoring() {
  const { data, error, reload } = useLoad<State>("/settings/monitoring");
  const [form, setForm] = useState<Form | null>(null);
  const [key, setKey] = useState("");
  const [shown, setShown] = useState<State | null>(null);
  const { busy, run, status, setMsg } = useAction();
  if (data && data !== shown) {
    setShown(data);
    setForm(formOf(data));
    setKey("");
  }
  if (!data || !form || data !== shown) return error ? <div className="error">{error}</div> : null;

  const stored = formOf(data);
  const dirty = key.trim() !== "" || JSON.stringify(form) !== JSON.stringify(stored);
  const endpoint = form.where === "own" ? form.own.trim() : data.endpoints[form.where];
  const set = (change: Partial<Form>) => setForm({ ...form, ...change });

  async function save(enabled: boolean, message: string) {
    if (!form) return;
    const body: Record<string, unknown> = {
      enabled,
      endpoint,
      project: form.project.trim() || null,
      workspace_id: form.workspace.trim() || null,
      content: form.content,
    };
    if (key.trim()) body.api_key = key.trim();
    const ok = await run(() => api("/settings/monitoring", { method: "PUT", body }));
    if (ok) {
      reload();
      setMsg(message);
    }
  }

  async function test() {
    const ok = await run(() => api<{ detail: string }>("/settings/monitoring/test", { method: "POST" }));
    if (ok) setMsg(`It works: ${ok.detail}.`);
  }

  const ready = (data.key_set || key.trim() !== "") && endpoint !== "";
  return (
    <div className="page monitoring">
      <h2>Monitoring</h2>
      <p className="muted">
        See every agent run step by step in LangSmith: which agent, model and tool ran, what they said, how long it took
        and what failed. It is optional; Fathom works the same without it.
      </p>
      <div className={`item open ${data.enabled ? "" : "off"}`}>
        <div className="item-head">
          <Switch
            checked={data.enabled}
            disabled={busy || (!data.enabled && !ready)}
            label="Send agent runs to LangSmith"
            onChange={(on) =>
              save(on, on ? "Monitoring is on from your next message." : "Monitoring is off from your next message. Runs already sent stay in LangSmith.")
            }
          />
          <span className="spacer" />
          <span className={`pill ${data.enabled ? "waiting" : ""}`}>
            {!data.enabled ? "off" : data.dummy ? "on, but not in dummy mode" : data.key_set ? "on" : "on, but no key"}
          </span>
        </div>
        <div className="item-body">
          <div className={form.content ? "outside-notice" : "notice"} role="note" aria-label="What is sent">
            <b>{data.enabled ? "What leaves this computer: " : "Before you turn it on: "}</b>
            {form.content
              ? `each run is sent to ${endpoint || "your server"} with your messages, the agents' instructions, the replies, and what the tools read and wrote. That includes text from your vault and your mail. Known secrets are masked.`
              : `only the steps of each run are sent to ${endpoint || "your server"}: which agent, model and tool ran, when, for how long, token counts and the type of an error. No text of yours is sent.`}
          </div>
          <Field label="What to send">
            <select value={form.content ? "text" : "steps"} onChange={(e) => set({ content: e.target.value === "text" })}>
              <option value="text">Steps with their text</option>
              <option value="steps">Steps only, no text</option>
            </select>
          </Field>
          <div className="grid3">
            <Field label="Where" hint="A key works only in the region it was made in.">
              <select value={form.where} onChange={(e) => set({ where: e.target.value as Form["where"] })}>
                <option value="us">LangSmith, US</option>
                <option value="eu">LangSmith, EU</option>
                <option value="own">Another address, or your own server</option>
              </select>
            </Field>
            <Field label="Project" hint="Made in LangSmith at the first run.">
              <input value={form.project} onChange={(e) => set({ project: e.target.value })} placeholder="fathom" />
            </Field>
            <Field label="Workspace id" hint="Only for a key of a whole organisation.">
              <input className="mono" value={form.workspace} onChange={(e) => set({ workspace: e.target.value })} />
            </Field>
          </div>
          {form.where === "own" && (
            <Field label="Address" hint="The API address. Your own server's ends in /api/v1.">
              <input className="mono" value={form.own} onChange={(e) => set({ own: e.target.value })} placeholder="https://langsmith.example.com/api/v1" />
            </Field>
          )}
          <Field
            label="API key"
            hint={data.key_set ? `Set, and kept as the secret ${data.api_key_env}. Type a new one to replace it.` : `Make one in LangSmith under Settings → API keys. Kept as the secret ${data.api_key_env}, never shown again.`}
          >
            <input type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} placeholder={data.key_set ? "••••••••" : ""} />
          </Field>
          <div className="row">
            <span className="spacer" />
            <button onClick={test} disabled={busy || dirty || !data.key_set || data.dummy} title={dirty ? "Save first" : undefined}>
              Test the key
            </button>
            <button className="primary" onClick={() => save(data.enabled, "Saved.")} disabled={busy || !dirty || endpoint === ""}>
              Save
            </button>
          </div>
          {status}
        </div>
      </div>
    </div>
  );
}

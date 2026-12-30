import { useEffect, useState } from "react";
import { api } from "../../api";
import { del, Field, useAction, useLoad } from "./common";
import { LimitForm, num, usd } from "./Limits";
import { ModelSetup, type Choice } from "./ModelSetup";
import { SearchModel } from "./SearchModel";

// Tells the app that the default model may have changed (its "no model" bar).
export const MODELS_CHANGED = "fathom-models-changed";

export type ModelProfile = {
  name: string;
  provider: string;
  model: string;
  kind: string;
  base_url: string | null;
  api_key_env: string | null;
  key_env: string | null;
  key_set: boolean | null;
  default: boolean;
  used_by: string[];
  price?: unknown;
  cap?: { monthly_tokens: number | null; monthly_usd: number | null } | null;
};
type ModelUse = { by_model: { profile: string; input: number; output: number; cost: number | null }[] };
type ModelsData = {
  models: ModelProfile[];
  providers: string[];
  choices?: Choice[];
  problem?: "missing" | "key" | null; // why the default model cannot answer yet
};

// The key variable a provider uses when a profile names none (as the server does).
const DEFAULT_KEY: Record<string, string> = { anthropic: "ANTHROPIC_API_KEY", openai: "OPENAI_API_KEY" };

type Draft = {
  name: string;
  provider: string;
  model: string;
  base_url: string;
  api_key_env: string;
  kind: string;
};

function toDraft(m?: ModelProfile): Draft {
  return {
    name: m?.name ?? "",
    provider: m?.provider ?? "openai-compatible",
    model: m?.model ?? "",
    base_url: m?.base_url ?? "",
    api_key_env: m?.api_key_env ?? "",
    kind: m?.kind ?? "chat",
  };
}

function ProfileForm({
  initial,
  providers,
  onDone,
  onCancel,
}: {
  initial?: ModelProfile;
  providers: string[];
  onDone: () => void;
  onCancel: () => void;
}) {
  const creating = !initial;
  const [d, setD] = useState<Draft>(toDraft(initial));
  const { busy, run, status } = useAction();
  const set = (patch: Partial<Draft>) => setD({ ...d, ...patch });
  // Another provider's usual key must not go along to this one.
  const setProvider = (provider: string) =>
    set({ provider, api_key_env: Object.values(DEFAULT_KEY).includes(d.api_key_env.trim()) ? "" : d.api_key_env });
  const nameOk = !creating || /^[a-z][a-z0-9_-]{0,63}$/.test(d.name.trim());
  const needsUrl = d.provider === "openai-compatible";
  const options = providers.includes(d.provider) ? providers : [...providers, d.provider];
  const ready = nameOk && d.model.trim() && (!needsUrl || d.base_url.trim());

  async function save(e: React.FormEvent) {
    e.preventDefault();
    const body = {
      provider: d.provider,
      model: d.model.trim(),
      base_url: d.base_url.trim() || null,
      api_key_env: d.api_key_env.trim() || null,
      kind: d.kind,
    };
    const ok = await run(() =>
      creating
        ? api("/settings/models", { method: "POST", body: { name: d.name.trim(), ...body } })
        : api(`/settings/models/${encodeURIComponent(initial.name)}`, { method: "PUT", body }),
    );
    if (ok) onDone();
  }

  return (
    <form className="newform" onSubmit={save} aria-label={creating ? "New model" : `Edit ${initial.name}`}>
      <div className="grid2">
        {creating ? (
          <Field label="Name" hint="What agents pick, e.g. fast. Lowercase letters, digits, - and _.">
            <input className="mono" value={d.name} onChange={(e) => set({ name: e.target.value })} placeholder="fast" autoFocus />
          </Field>
        ) : (
          <Field label="Name">
            <input className="mono" value={d.name} disabled />
          </Field>
        )}
        <Field label="Provider">
          <select value={d.provider} onChange={(e) => setProvider(e.target.value)}>
            {options.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Model" hint="The provider's own model name.">
          <input
            className="mono"
            value={d.model}
            onChange={(e) => set({ model: e.target.value })}
            placeholder={d.provider === "anthropic" ? "claude-sonnet-5-6" : d.provider === "openai" ? "gpt-5" : "qwen3:32b"}
          />
        </Field>
        <Field label="Kind" hint="Agents chat; search needs an embedding model.">
          <select value={d.kind} onChange={(e) => set({ kind: e.target.value })}>
            <option value="chat">chat</option>
            <option value="embedding">embedding</option>
          </select>
        </Field>
        {(needsUrl || d.base_url) && (
          <Field label="Server address" hint="An OpenAI-compatible server, e.g. Ollama or a company gateway.">
            <input className="mono" value={d.base_url} onChange={(e) => set({ base_url: e.target.value })} placeholder="http://localhost:11434/v1" />
          </Field>
        )}
        <Field
          label="Key variable"
          hint={
            <>
              The name of the secret that holds the API key (set its value below, under API keys), not the key itself.
              {DEFAULT_KEY[d.provider] && ` Empty means ${DEFAULT_KEY[d.provider]}.`}
            </>
          }
        >
          <input
            className="mono"
            value={d.api_key_env}
            onChange={(e) => set({ api_key_env: e.target.value })}
            placeholder={DEFAULT_KEY[d.provider] ?? "none"}
          />
        </Field>
      </div>
      <div className="row">
        <span className="spacer" />
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
        <button className="primary" disabled={busy || !ready}>
          {creating ? "Add model" : "Save"}
        </button>
      </div>
      {status}
    </form>
  );
}

// Model profiles (config.yaml `models:`): add, edit, remove, and the default.
export function Models({ onChanged, refresh = 0 }: { onChanged?: () => void; refresh?: number }) {
  const models = useLoad<ModelsData>("/settings/models");
  const usage = useLoad<ModelUse>("/usage");
  const { reload } = models;
  useEffect(() => {
    if (!refresh) return;
    reload(); // a key was set or removed
    window.dispatchEvent(new Event(MODELS_CHANGED));
  }, [refresh, reload]);
  const [editing, setEditing] = useState<string | null>(null);
  const [wizard, setWizard] = useState(false);
  const { busy, run, status, setMsg } = useAction();
  const missing = models.data?.problem === "missing";
  const choices = models.data?.choices ?? [];
  const list = models.data?.models ?? [];
  const providers = models.data?.providers ?? ["openai-compatible", "openai", "anthropic"];
  const chat = list.filter((m) => m.kind === "chat");
  const current = list.find((m) => m.default);
  const done = () => {
    setEditing(null);
    models.reload();
    onChanged?.();
    window.dispatchEvent(new Event(MODELS_CHANGED));
  };

  async function setDefault(name: string) {
    const ok = await run(() => api("/settings/default-model", { method: "PUT", body: { name } }), `Default model: ${name}.`);
    if (ok) done();
  }

  async function remove(m: ModelProfile) {
    if (!window.confirm(`Remove the model ${m.name} from config.yaml?`)) return;
    const ok = await run(() => del(`/settings/models/${encodeURIComponent(m.name)}`), `${m.name} removed.`);
    if (ok) done();
  }

  return (
    <>
      <div className="section-head">
        <h2>Models</h2>
        {choices.length > 0 && !missing && (
          <button className="primary" onClick={() => setWizard(true)} disabled={wizard}>
            Set up a model
          </button>
        )}
        <button onClick={() => setEditing("+new")} disabled={editing === "+new"}>
          Add model
        </button>
      </div>
      <p className="muted">
        The model profiles in <code>config.yaml</code>. The default runs the orchestrator and every agent without a
        model of its own; give an agent its own model in Settings → Agents. Changes apply to the next message.
      </p>
      {models.error && <div className="error">{models.error}</div>}
      {missing && (
        <p>
          <b>No model is set up yet.</b> Fathom works with any OpenAI-compatible server, Anthropic, OpenAI or a model on
          this computer. Three short steps:
        </p>
      )}
      {(missing || wizard) && choices.length > 0 && (
        <ModelSetup
          choices={choices}
          current={missing ? undefined : current}
          onCancel={missing ? undefined : () => setWizard(false)}
          onDone={(message) => {
            setWizard(false);
            setMsg(message);
            done();
          }}
        />
      )}
      <div className="row default-model">
        <Field label="Default model">
          <select value={current?.name ?? ""} disabled={busy} onChange={(e) => setDefault(e.target.value)}>
            {chat.map((m) => (
              <option key={m.name} value={m.name}>
                {m.name} — {m.model ? `${m.provider}:${m.model}` : "not chosen yet"}
              </option>
            ))}
          </select>
        </Field>
      </div>
      {status}
      {editing === "+new" && <ProfileForm providers={providers} onDone={done} onCancel={() => setEditing(null)} />}
      <table className="models">
        <tbody>
          {list.map((m) => (
            <ModelRow
              key={m.name}
              m={m}
              busy={busy}
              open={editing === m.name}
              onEdit={() => setEditing(editing === m.name ? null : m.name)}
              onRemove={() => remove(m)}
              used={usage.data?.by_model?.filter((u) => u.profile === m.name) ?? []}
              form={
                <>
                  <ProfileForm initial={m} providers={providers} onDone={done} onCancel={() => setEditing(null)} />
                  {m.kind === "chat" && <CapForm m={m} onSaved={models.reload} />}
                </>
              }
            />
          ))}
        </tbody>
      </table>
      {models.data && <SearchModel models={list} onChanged={done} />}
    </>
  );
}

// A monthly cap for one model, all agents on it together.
function CapForm({ m, onSaved }: { m: ModelProfile; onSaved: () => void }) {
  return (
    <div className="model-cap">
      <h4>Monthly cap</h4>
      <p className="muted small">
        For every agent that uses this model, together. At the cap Fathom pauses and asks you before it goes on.
        {!m.price && " A cap in dollars needs the model's price, in Settings → Usage."}
      </p>
      <LimitForm
        name={m.name}
        path={`/settings/models/${encodeURIComponent(m.name)}/cap`}
        fields={[
          { key: "monthly_usd", label: "US$ a month", value: m.cap?.monthly_usd ?? null, unit: "usd" },
          { key: "monthly_tokens", label: "Tokens a month", value: m.cap?.monthly_tokens ?? null },
        ]}
        onSaved={onSaved}
      />
    </div>
  );
}

// "$3.10 of $20.00" for each part of the cap, or just the month's cost.
function monthUse(m: ModelProfile, rows: ModelUse["by_model"]): string {
  const tokens = rows.reduce((n, r) => n + r.input + r.output, 0);
  const priced = rows.some((r) => r.cost !== null);
  const cost = rows.reduce((n, r) => n + (r.cost ?? 0), 0);
  const parts = [];
  if (m.cap?.monthly_usd) parts.push(`${usd(cost)} of ${usd(m.cap.monthly_usd)}`);
  if (m.cap?.monthly_tokens) parts.push(`${num(tokens)} of ${num(m.cap.monthly_tokens)} tokens`);
  if (parts.length === 0 && tokens > 0) parts.push(priced ? usd(cost) : `${num(tokens)} tokens`);
  return parts.join(", ");
}

function ModelRow({
  m,
  used: month,
  busy,
  open,
  onEdit,
  onRemove,
  form,
}: {
  m: ModelProfile;
  used: ModelUse["by_model"];
  busy: boolean;
  open: boolean;
  onEdit: () => void;
  onRemove: () => void;
  form: React.ReactNode;
}) {
  const used = m.used_by.length > 0;
  return (
    <>
      <tr>
        <td className="mono">
          {m.name} {m.default && <span className="pill">default</span>}
        </td>
        <td className="mono">
          {m.model ? `${m.provider}:${m.model}` : <span className="muted">not chosen yet</span>}
          {m.base_url && <div className="muted">{m.base_url}</div>}
        </td>
        <td>{m.kind}</td>
        <td>
          {m.key_env ? (
            <>
              <span className="mono">{m.key_env}</span>{" "}
              <span className={`pill ${m.key_set ? "done" : "error"}`}>{m.key_set ? "set" : "not set"}</span>
            </>
          ) : (
            <span className="muted">no key</span>
          )}
        </td>
        <td className="uses">
          {used ? `used by ${m.used_by.map((u) => (u === "default" ? "the default" : u)).join(", ")}` : "not used"}
          {monthUse(m, month) && <div title="this month so far">{monthUse(m, month)} this month</div>}
        </td>
        <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
          <button onClick={onEdit}>{open ? "Close" : "Edit"}</button>{" "}
          <button
            className="danger"
            disabled={busy || used}
            title={used ? "In use: choose another model there first" : undefined}
            onClick={onRemove}
          >
            Remove
          </button>
        </td>
      </tr>
      {open && (
        <tr>
          <td colSpan={6}>{form}</td>
        </tr>
      )}
    </>
  );
}

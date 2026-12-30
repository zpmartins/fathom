import { useEffect, useState } from "react";
import { api } from "../../api";
import { useAction } from "./common";

// The month's use of one agent, and its limits (GET /api/usage `by_agent`).
export type AgentUsage = {
  agent: string; // "" = calls outside any agent, and from before agents were recorded
  calls: number;
  input: number;
  output: number;
  cache_read: number;
  cost: number | null;
  unpriced_calls: number;
  largest_request: number;
  by_model: { profile: string; tokens: number; cost: number | null }[];
  monthly_tokens: number | null;
  request_tokens: number | null;
  share: number | null;
  level: "ok" | "warn" | "over";
};
export type AgentsUsage = { this_month: boolean; by_agent: AgentUsage[] };

export const usd = (v: number) => (v >= 100 ? `$${v.toFixed(0)}` : v >= 1 ? `$${v.toFixed(2)}` : `$${v.toFixed(4)}`);
export const num = (v: number) =>
  v >= 1_000_000 ? `${(v / 1_000_000).toFixed(1)}M` : v >= 10_000 ? `${Math.round(v / 1000)}k` : v.toLocaleString();

// What an agent cost so far: dollars, or tokens when its models have no price.
export function runningCost(a: AgentUsage): string {
  if (a.calls === 0) return "not used";
  if (a.cost === null) return `${num(a.input + a.output)} tokens, no price`;
  return usd(a.cost) + (a.unpriced_calls ? " + calls without a price" : "");
}

type LimitField = { key: string; label: string; value: number | null; unit?: "usd" };

// Number boxes for limits; an empty box means no limit.
export function LimitForm({ name, path, fields, onSaved }: { name: string; path: string; fields: LimitField[]; onSaved: () => void }) {
  const text = (f: LimitField) => (f.value === null ? "" : String(f.value));
  const saved = fields.map(text).join("|");
  const [values, setValues] = useState(fields.map(text));
  const { busy, run, status } = useAction();
  useEffect(() => setValues(saved.split("|")), [saved]);

  const ok = values.every((v, i) => v === "" || (Number(v) > 0 && (fields[i].unit === "usd" || Number.isInteger(Number(v)))));
  async function save() {
    const body = Object.fromEntries(fields.map((f, i) => [f.key, values[i] === "" ? null : Number(values[i])]));
    if (await run(() => api(path, { method: "PUT", body }), "Limits saved.")) onSaved();
  }
  return (
    <div className="limit-form" role="group" aria-label={`Limits of ${name}`}>
      <div className="row">
        {fields.map((f, i) => (
          <label className="inline" key={f.key}>
            {f.label}
            <input
              className="limit-input"
              type="number"
              min={f.unit === "usd" ? "0.01" : "1"}
              step={f.unit === "usd" ? "0.01" : "1"}
              placeholder="no limit"
              value={values[i] ?? ""}
              onChange={(e) => setValues(values.map((v, j) => (j === i ? e.target.value : v)))}
            />
          </label>
        ))}
        <button type="button" className="primary" disabled={busy || !ok || values.join("|") === saved} onClick={save}>
          Save limits
        </button>
      </div>
      {status}
    </div>
  );
}

export function AgentLimitForm({ a, onSaved }: { a: AgentUsage; onSaved: () => void }) {
  return (
    <LimitForm
      name={a.agent}
      path={`/settings/agents/${encodeURIComponent(a.agent)}/limits`}
      fields={[
        { key: "monthly_tokens", label: "Tokens a month", value: a.monthly_tokens },
        { key: "request_tokens", label: "Tokens per request", value: a.request_tokens },
      ]}
      onSaved={onSaved}
    />
  );
}

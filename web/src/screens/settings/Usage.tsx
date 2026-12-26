import { useEffect, useState } from "react";
import { api } from "../../api";
import { Tile } from "../../components/charts";
import { del, useAction, useLoad } from "./common";

type Price = { input: number; output: number; cache_read: number | null; cache_write: number | null };
type Model = { name: string; provider: string; model: string; kind: string; price: Price | null };
type Row = {
  profile: string;
  model: string;
  calls: number;
  input: number;
  output: number;
  cache_read: number;
  cost: number | null;
  unpriced_calls: number;
};
type UsageData = {
  month: string;
  months: string[];
  this_month: boolean;
  calls: number;
  input: number;
  output: number;
  cost: number;
  unpriced_calls: number;
  by_model: Row[];
  by_day: { day: string; calls: number; input: number; output: number; cost: number }[];
  budget: { cap: number | null; spent: number; share: number | null; level: "ok" | "warn" | "over"; warn_at: number };
};

const usd = (v: number) => (v >= 100 ? `$${v.toFixed(0)}` : v >= 1 ? `$${v.toFixed(2)}` : `$${v.toFixed(4)}`);
const num = (v: number) =>
  v >= 1_000_000 ? `${(v / 1_000_000).toFixed(1)}M` : v >= 10_000 ? `${Math.round(v / 1000)}k` : v.toLocaleString();

function daysIn(month: string): string[] {
  const [y, m] = month.split("-").map(Number);
  const n = new Date(y, m, 0).getDate();
  return Array.from({ length: n }, (_, i) => `${month}-${String(i + 1).padStart(2, "0")}`);
}

// The months to pick from: those with calls, plus this one and the one shown.
function monthOptions(d: UsageData): string[] {
  const now = new Date();
  const current = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  return [...new Set([current, d.month, ...d.months])].sort().reverse();
}

// What each model call cost, the month's total, and the monthly cap.
export function Usage() {
  const [month, setMonth] = useState<string>("");
  const usage = useLoad<UsageData>(month ? `/usage?month=${month}` : "/usage");
  const models = useLoad<{ models: Model[] }>("/settings/models");
  const d = usage.data;

  return (
    <div className="page usage">
      <div className="section-head">
        <h2>Usage</h2>
        {d && monthOptions(d).length > 1 && (
          <select value={d.month} onChange={(e) => setMonth(e.target.value)} aria-label="Month">
            {monthOptions(d).map((m) => (
              <option key={m}>{m}</option>
            ))}
          </select>
        )}
      </div>
      <p className="muted">
        Every model call is counted from the tokens your provider reports. Cost needs a price for the model, which you
        set below. Search embeddings are not counted.
      </p>
      {usage.error && <div className="error">{usage.error}</div>}
      {d && (
        <>
          <div className="tiles">
            <Tile
              label={d.this_month ? "Spent this month" : `Spent in ${d.month}`}
              value={usd(d.cost)}
              sub={d.unpriced_calls ? `${d.unpriced_calls} calls without a price` : undefined}
            />
            <Tile label="Model calls" value={d.calls.toLocaleString()} />
            <Tile label="Tokens in / out" value={`${num(d.input)} / ${num(d.output)}`} />
            <Tile
              label="Monthly budget"
              value={d.budget.cap === null ? "No cap" : usd(d.budget.cap)}
              sub={d.budget.cap !== null ? `${Math.round((d.budget.share ?? 0) * 100)}% used` : "set one below"}
            />
          </div>
          {d.budget.cap !== null && <BudgetBar b={d.budget} />}
          <DailyBars data={d} />
          {d.by_model.length > 0 && (
            <table className="dtable usage-table">
              <thead>
                <tr>
                  <th>Profile</th>
                  <th>Model</th>
                  <th className="num">Calls</th>
                  <th className="num">Input</th>
                  <th className="num">Cached</th>
                  <th className="num">Output</th>
                  <th className="num">Cost</th>
                </tr>
              </thead>
              <tbody>
                {d.by_model.map((r) => (
                  <tr key={`${r.profile}/${r.model}`}>
                    <td>{r.profile}</td>
                    <td className="mono">{r.model}</td>
                    <td className="num">{r.calls.toLocaleString()}</td>
                    <td className="num">{r.input.toLocaleString()}</td>
                    <td className="num">{r.cache_read.toLocaleString()}</td>
                    <td className="num">{r.output.toLocaleString()}</td>
                    <td className="num">{r.cost === null ? <span className="muted">no price</span> : usd(r.cost)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <BudgetForm data={d} onSaved={usage.reload} />
        </>
      )}
      <Prices models={models.data?.models ?? []} onSaved={() => (models.reload(), usage.reload())} />
    </div>
  );
}

function BudgetBar({ b }: { b: UsageData["budget"] }) {
  const pct = Math.min(100, (b.share ?? 0) * 100);
  return (
    <div className={`budget-bar ${b.level}`} role="img" aria-label={`${usd(b.spent)} of ${usd(b.cap!)} spent`}>
      <div className="budget-track">
        <span style={{ width: `${pct}%` }} />
        <i style={{ left: `${b.warn_at * 100}%` }} title={`Warns at ${Math.round(b.warn_at * 100)}%`} />
      </div>
      <span className="small">
        {usd(b.spent)} of {usd(b.cap!)}
        {b.level === "over" && " · reached: model calls are refused until next month or a higher cap"}
        {b.level === "warn" && " · nearly reached"}
      </span>
    </div>
  );
}

function DailyBars({ data }: { data: UsageData }) {
  const byDay = new Map(data.by_day.map((x) => [x.day, x]));
  const days = daysIn(data.month);
  const priced = data.cost > 0;
  const value = (x: UsageData["by_day"][number] | undefined) => (!x ? 0 : priced ? x.cost : x.input + x.output);
  const max = Math.max(...days.map((d) => value(byDay.get(d))), priced ? 0.0001 : 1);
  if (data.calls === 0) return <div className="empty">No model calls in {data.month}.</div>;
  return (
    <div className="daily">
      <h4>{priced ? "Cost per day" : "Tokens per day"}</h4>
      <div className="daily-bars">
        {days.map((day) => {
          const x = byDay.get(day);
          const v = value(x);
          const tip = x
            ? `${day}: ${priced ? usd(x.cost) + ", " : ""}${x.calls} calls, ${num(x.input)} in / ${num(x.output)} out`
            : `${day}: no calls`;
          return (
            <div key={day} className="daily-col" title={tip} aria-label={tip}>
              <span style={{ height: `${(v / max) * 100}%` }} />
            </div>
          );
        })}
      </div>
      <div className="daily-axis muted small">
        <span>{days[0].slice(5)}</span>
        <span>{days[days.length - 1].slice(5)}</span>
      </div>
    </div>
  );
}

function BudgetForm({ data, onSaved }: { data: UsageData; onSaved: () => void }) {
  const [cap, setCap] = useState("");
  const [warn, setWarn] = useState("80");
  const { busy, run, status } = useAction();
  useEffect(() => {
    setCap(data.budget.cap === null ? "" : String(data.budget.cap));
    setWarn(String(Math.round(data.budget.warn_at * 100)));
  }, [data.budget.cap, data.budget.warn_at]);

  async function save(remove: boolean) {
    const body = remove
      ? { monthly_usd: null }
      : { monthly_usd: Number(cap), warn_at: Number(warn) / 100 };
    const ok = await run(
      () => api("/settings/budget", { method: "PUT", body }),
      remove ? "Cap removed." : "Budget saved.",
    );
    if (ok) onSaved();
  }

  return (
    <div className="card">
      <h4>Monthly budget</h4>
      <p className="muted small">
        Once this month's cost reaches the cap, Fathom refuses further model calls (chats, routines, meetings) until the
        1st, or until you raise it. Only models with a price count toward it.
      </p>
      <div className="row">
        <label className="inline">
          US$ <input className="num-input" type="number" min="1" step="1" value={cap} onChange={(e) => setCap(e.target.value)} aria-label="Monthly cap in US dollars" />
        </label>
        <label className="inline">
          warn at <input className="num-input" type="number" min="10" max="100" step="5" value={warn} onChange={(e) => setWarn(e.target.value)} aria-label="Warn at percent" /> %
        </label>
        <button
          className="primary"
          disabled={busy || !(Number(cap) > 0) || !(Number(warn) >= 1 && Number(warn) <= 100)}
          onClick={() => save(false)}
        >
          Save
        </button>
        {data.budget.cap !== null && (
          <button disabled={busy} onClick={() => save(true)}>
            Remove cap
          </button>
        )}
      </div>
      {status}
    </div>
  );
}

function Prices({ models, onSaved }: { models: Model[]; onSaved: () => void }) {
  const chat = models.filter((m) => m.kind === "chat");
  return (
    <div className="card">
      <h4>Prices</h4>
      <p className="muted small">
        US dollars per million tokens, from your provider's price page. Fathom ships no prices, since they change. Cached
        input defaults to the input price. A local model can stay without a price.
      </p>
      <table className="dtable prices">
        <thead>
          <tr>
            <th>Profile</th>
            <th>Model</th>
            <th>Input</th>
            <th>Output</th>
            <th>Cached input</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {chat.map((m) => (
            <PriceRow key={m.name} m={m} onSaved={onSaved} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function PriceRow({ m, onSaved }: { m: Model; onSaved: () => void }) {
  const [inp, setInp] = useState(m.price ? String(m.price.input) : "");
  const [out, setOut] = useState(m.price ? String(m.price.output) : "");
  const [cache, setCache] = useState(m.price?.cache_read != null ? String(m.price.cache_read) : "");
  const { busy, run, status } = useAction();
  const valid = inp !== "" && out !== "" && Number(inp) >= 0 && Number(out) >= 0;

  async function save() {
    const body = {
      input: Number(inp),
      output: Number(out),
      cache_read: cache === "" ? null : Number(cache),
      cache_write: m.price?.cache_write ?? null,
    };
    if (await run(() => api(`/settings/models/${encodeURIComponent(m.name)}/price`, { method: "PUT", body }), "Saved.")) onSaved();
  }
  async function remove() {
    if (await run(() => del(`/settings/models/${encodeURIComponent(m.name)}/price`), "Removed.")) {
      setInp("");
      setOut("");
      setCache("");
      onSaved();
    }
  }

  return (
    <>
      <tr>
        <td>{m.name}</td>
        <td className="mono small">
          {m.provider}:{m.model}
        </td>
        <td>
          <input className="num-input" type="number" min="0" step="0.01" value={inp} onChange={(e) => setInp(e.target.value)} aria-label={`${m.name} input price`} />
        </td>
        <td>
          <input className="num-input" type="number" min="0" step="0.01" value={out} onChange={(e) => setOut(e.target.value)} aria-label={`${m.name} output price`} />
        </td>
        <td>
          <input className="num-input" type="number" min="0" step="0.01" value={cache} placeholder="= input" onChange={(e) => setCache(e.target.value)} aria-label={`${m.name} cached input price`} />
        </td>
        <td>
          <div className="row-actions">
          <button disabled={busy || !valid} onClick={save}>
            Save
          </button>
          {m.price && (
            <button disabled={busy} onClick={remove}>
              Remove
            </button>
          )}
          {status}
          </div>
        </td>
      </tr>
    </>
  );
}

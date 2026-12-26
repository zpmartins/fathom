import { useState } from "react";
import { api, ApiError } from "../../api";
import { Field, useAction, useLoad } from "./common";

type Decision = "allow" | "ask" | "deny";
type Rule = { id: number | null; tool: string | null; source: string | null; agent: string | null; when: string | null; decision: Decision };
type PolicyData = {
  default: Decision;
  rules: Rule[];
  locked: { rule: string; decision: Decision; reason: string }[];
  version: string;
  error: string | null;
  agents: string[];
  sources: string[];
};
type Verdict = { decision: Decision; rule: string | null; rule_index: number | null; locked: boolean; reason: string };

const DECISIONS: Decision[] = ["allow", "ask", "deny"];
const pillFor = (d: Decision) => `pill ${d === "allow" ? "done" : d === "deny" ? "error" : "waiting"}`;
const same = (a: Rule[], b: Rule[]) => JSON.stringify(a) === JSON.stringify(b);
const blank = (): Rule => ({ id: null, tool: "", source: "", agent: "", when: "", decision: "ask" });
const empty = (v: string | null) => !v || !v.trim();

function RuleRow({
  rule,
  onChange,
  onRemove,
}: {
  rule: Rule;
  onChange: (r: Rule) => void;
  onRemove: () => void;
}) {
  const set = (k: keyof Rule) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    onChange({ ...rule, [k]: e.target.value });
  const wide = !empty(rule.tool) && rule.tool === "*" && rule.decision === "allow" && empty(rule.when);
  return (
    <tr className={rule.id === null ? "new" : ""}>
      <td>
        <input className="mono" list="approval-sources" value={rule.source ?? ""} onChange={set("source")} placeholder="any" aria-label="Source" />
      </td>
      <td>
        <input className="mono" value={rule.tool ?? ""} onChange={set("tool")} placeholder="any" aria-label="Tool" title={rule.tool ?? ""} />
      </td>
      <td>
        <input className="mono" list="approval-agents" value={rule.agent ?? ""} onChange={set("agent")} placeholder="any" aria-label="Agent" />
      </td>
      <td>
        <input className="mono" value={rule.when ?? ""} onChange={set("when")} placeholder="always" aria-label="When" title={rule.when ?? ""} />
      </td>
      <td>
        <select value={rule.decision} onChange={set("decision")} aria-label="Decision" className={`decision ${rule.decision}`}>
          {DECISIONS.map((d) => (
            <option key={d}>{d}</option>
          ))}
        </select>
        {wide && <span className="danger small" title="allows every tool of this source"> every tool</span>}
      </td>
      <td>
        <button className="link danger" onClick={onRemove} title="Remove this rule" aria-label="Remove rule">
          ✕
        </button>
      </td>
    </tr>
  );
}

function TryCall() {
  const [tool, setTool] = useState("write_file");
  const [source, setSource] = useState("builtin");
  const [agent, setAgent] = useState("orchestrator");
  const [args, setArgs] = useState('{"path": "/vault/wiki/concepts/x.md"}');
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const { busy, run, status, setError } = useAction();
  async function check() {
    let parsed: unknown;
    try {
      parsed = args.trim() ? JSON.parse(args) : {};
    } catch {
      setError("Arguments must be JSON, such as {\"path\": \"/vault/wiki/x.md\"}.");
      return;
    }
    const v = await run(() =>
      api<Verdict>("/settings/approvals/explain", { method: "POST", body: { tool: tool.trim(), source: source.trim(), agent: agent.trim(), args: parsed } }),
    );
    setVerdict(v ?? null);
  }
  return (
    <div className="item open">
      <div className="item-head">
        <span className="name">Try a call</span>
        <span className="sub">What would the saved rules decide?</span>
      </div>
      <div className="item-body">
        <div className="grid3">
          <Field label="Tool">
            <input className="mono" value={tool} onChange={(e) => setTool(e.target.value)} />
          </Field>
          <Field label="Source">
            <input className="mono" list="approval-sources" value={source} onChange={(e) => setSource(e.target.value)} />
          </Field>
          <Field label="Agent">
            <input className="mono" list="approval-agents" value={agent} onChange={(e) => setAgent(e.target.value)} />
          </Field>
        </div>
        <Field label="Arguments (JSON)" hint="path, method, target and the other arguments the rules' conditions read.">
          <input className="mono" value={args} onChange={(e) => setArgs(e.target.value)} />
        </Field>
        <div className="row">
          {verdict && (
            <span className="verdict">
              <span className={pillFor(verdict.decision)}>{verdict.decision}</span>{" "}
              {verdict.locked ? "built-in rule" : verdict.rule_index ? `rule ${verdict.rule_index}` : "the default"}
              <span className="muted"> · {verdict.reason}</span>
            </span>
          )}
          <span className="spacer" />
          <button className="primary" onClick={check} disabled={busy || !tool.trim()}>
            Check
          </button>
        </div>
        {status}
      </div>
    </div>
  );
}

export function Approvals() {
  const { data, error, reload } = useLoad<PolicyData>("/settings/approvals");
  const [rules, setRules] = useState<Rule[]>([]);
  const [def, setDef] = useState<Decision>("ask");
  const [shown, setShown] = useState<PolicyData | null>(null);
  const [filter, setFilter] = useState("");
  const { busy, run, status, setMsg } = useAction();
  if (data && data !== shown) {
    setShown(data);
    setRules(data.rules);
    setDef(data.default);
  }
  if (!data || data !== shown) return <div className="page">{error && <div className="error">{error}</div>}</div>;
  const dirty = def !== data.default || !same(rules, data.rules);
  const q = filter.trim().toLowerCase();
  const visible = rules
    .map((r, i) => [r, i] as const)
    .filter(([r]) => !q || [r.source, r.tool, r.agent, r.when, r.decision].some((v) => v?.toLowerCase().includes(q)));

  async function save() {
    const body = {
      default: def,
      version: data!.version,
      rules: rules.map((r) => ({
        id: r.id,
        tool: empty(r.tool) ? null : r.tool,
        source: empty(r.source) ? null : r.source,
        agent: empty(r.agent) ? null : r.agent,
        when: empty(r.when) ? null : r.when,
        decision: r.decision,
      })),
    };
    const ok = await run(async () => {
      try {
        return await api<PolicyData>("/settings/approvals", { method: "PUT", body });
      } catch (e) {
        // Changed meanwhile: show the file as it is now (the message says so).
        if (e instanceof ApiError && e.status === 409) reload();
        throw e;
      }
    });
    if (ok) {
      reload();
      setMsg("Saved. The next tool call uses these rules.");
    }
  }

  return (
    <div className="page approvals">
      <div className="section-head">
        <h2>Approvals</h2>
        <button
          onClick={() => {
            setRules([...rules, blank()]);
            setFilter("");
          }}
        >
          Add rule
        </button>
      </div>
      <p className="muted">
        What Fathom may do without asking. For each tool call the most specific matching rule wins (tool, then agent, then
        condition, then source); on a tie the stricter one. Empty fields match anything; <code>|</code> separates
        alternatives and <code>*</code> is a wildcard. Saved to <code>approvals.yaml</code> with its comments kept.
      </p>
      {error && <div className="error">{error}</div>}
      {data.error && (
        <div className="error">
          approvals.yaml does not load, so the last good rules apply: {data.error}. Fix the file by hand.
        </div>
      )}
      <datalist id="approval-sources">
        {data.sources.map((s) => (
          <option key={s} value={s} />
        ))}
      </datalist>
      <datalist id="approval-agents">
        {data.agents.map((a) => (
          <option key={a} value={a} />
        ))}
      </datalist>
      <div className="row">
        <Field label="When no rule matches">
          <select value={def} onChange={(e) => setDef(e.target.value as Decision)} aria-label="Default decision">
            {DECISIONS.map((d) => (
              <option key={d}>{d}</option>
            ))}
          </select>
        </Field>
        {def === "allow" && (
          <div className="warning">With <b>allow</b> as the default, any tool that no rule names runs without asking, MCP tools added later included.</div>
        )}
        <span className="spacer" />
        <input className="filter" placeholder="Filter rules" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter rules" />
      </div>
      <table className="rules">
        <thead>
          <tr>
            <th>Source</th>
            <th>Tool</th>
            <th>Agent</th>
            <th>When</th>
            <th>Decision</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {visible.map(([r, i]) => (
            <RuleRow
              key={r.id ?? `new-${i}`}
              rule={r}
              onChange={(nr) => setRules(rules.map((x, j) => (j === i ? nr : x)))}
              onRemove={() => setRules(rules.filter((_, j) => j !== i))}
            />
          ))}
        </tbody>
      </table>
      {visible.length === 0 && <div className="empty">No rule matches the filter.</div>}
      <div className="row sticky-actions">
        <span className="muted">
          {rules.length} rules{dirty ? " · unsaved changes" : ""}
        </span>
        <span className="spacer" />
        <button
          onClick={() => {
            setRules(data.rules);
            setDef(data.default);
          }}
          disabled={!dirty || busy}
        >
          Discard
        </button>
        <button className="primary" onClick={save} disabled={!dirty || busy}>
          Save
        </button>
      </div>
      {status}
      <h3 className="subhead">Built in</h3>
      <p className="muted">These always apply, whatever the rules above say.</p>
      <ul className="locked">
        {data.locked.map((l) => (
          <li key={l.reason}>
            <span className={pillFor(l.decision)}>{l.decision}</span> {l.reason.replace(/^locked: /, "")}
          </li>
        ))}
      </ul>
      <h3 className="subhead">Check</h3>
      <TryCall />
    </div>
  );
}

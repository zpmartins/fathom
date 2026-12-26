import { useMemo, useState } from "react";
import { api } from "../../api";
import { useNames } from "../../naming";
import { useAction, useLoad } from "./common";
import { SETTINGS, type Setting } from "./McpTools";

export type Decision = "allow" | "ask" | "deny";
export type DecisionRow = {
  source: string;
  tool: string;
  decision: Decision;
  rule: string;
  reason: string;
  agents: string[];
  setting: "set" | "unset" | "changed" | null;
  permission: Decision | null;
  outside_asks: boolean;
  rule_index: number | null;
};
export type ToolOverview = {
  agents: string[];
  rows: DecisionRow[];
  servers: Record<string, { listed: boolean; error: string | null }>;
  errors: { where: string; message: string }[];
  default: Decision;
};

const LABEL: Record<Decision, { text: string; cls: string }> = {
  allow: { text: "Runs", cls: "pill green" },
  ask: { text: "Asks you", cls: "pill amber" },
  deny: { text: "Blocked", cls: "pill red" },
};

type Show = "all" | Decision | "unset" | "outside";
const SHOW: { id: Show; label: string }[] = [
  { id: "all", label: "All" },
  { id: "allow", label: "Runs" },
  { id: "ask", label: "Asks" },
  { id: "deny", label: "Blocked" },
  { id: "unset", label: "Not set" },
  { id: "outside", label: "Acts outside" },
];

// "Approval rule #3" reads better than the rule's pattern; the pattern is in the tooltip.
export function ruleLabel(r: DecisionRow): string {
  const note = r.rule.endsWith("conditions may change it") ? "conditions may change it" : "";
  if (r.rule.startsWith("tool setting")) return [r.setting === "set" ? "your setting for this tool" : "", note].filter(Boolean).join("; ");
  if (r.rule_index === null) return r.rule === "default" ? "default for anything not covered" : r.rule;
  return `approval rule #${r.rule_index}${r.rule.endsWith("conditions may change it") ? "; conditions may change it" : ""}`;
}

export function sourceLabel(source: string): string {
  if (source === "builtin") return "Built in (vault tools)";
  if (source === "custom") return "Your tools.py";
  if (source.startsWith("mcp:")) return `MCP server ${source.slice(4)}`;
  if (source.startsWith("system:")) return `System ${source.slice(7)}`;
  return source;
}

// Every tool every agent binds, with what a call gets today, on one page.
export function ToolDecisions() {
  const { data, error, reload } = useLoad<ToolOverview>("/settings/tools");
  const [filter, setFilter] = useState("");
  const [agent, setAgent] = useState("");
  const [show, setShow] = useState<Show>("all");
  const { busy, run, status } = useAction();
  const names = useNames();

  const shown = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return (data?.rows ?? []).filter(
      (r) =>
        (!q || r.tool.toLowerCase().includes(q) || r.source.toLowerCase().includes(q)) &&
        (!agent || r.agents.includes(agent)) &&
        (show === "all" ||
          (show === "unset" ? r.setting !== null && r.setting !== "set" : show === "outside" ? r.outside_asks : r.decision === show)),
    );
  }, [data, filter, agent, show]);

  const groups = useMemo(() => {
    const out = new Map<string, DecisionRow[]>();
    for (const r of shown) out.set(r.source, [...(out.get(r.source) ?? []), r]);
    return [...out.entries()];
  }, [shown]);

  async function setTool(row: DecisionRow, value: Setting) {
    const server = row.source.slice(4);
    const label = SETTINGS.find((s) => s.id === value)?.label;
    const out = await run(
      () => api(`/settings/mcp/${server}/tools`, { method: "PUT", body: { permissions: { [row.tool]: value } } }),
      `${row.tool}: ${label}.`,
    );
    if (out) reload();
  }

  if (error) return <div className="error">{error}</div>;
  if (!data) return <div className="muted">Loading…</div>;
  const all = data.rows;
  const count = (d: Decision) => all.filter((r) => r.decision === d).length;
  const unlisted = Object.entries(data.servers).filter(([, s]) => !s.listed);
  const outside = all.filter((r) => r.outside_asks).length;

  return (
    <div className="tool-decisions">
      <h2>Tool decisions</h2>
      <p className="muted">
        Every tool your agents can use, and what happens when one calls it: it <b>runs</b>, <b>asks you</b> (it waits in {names.waiting}) or
        is <b>blocked</b>. Set an MCP tool right here; the others follow your approval rules (Approvals). The rules are checked without a
        call's details, so a rule with conditions (for example mail to outside addresses) can still ask for some calls.
      </p>
      <div className="tool-summary">
        <span className="pill green">{count("allow")} run</span>
        <span className="pill amber">{count("ask")} ask</span>
        <span className="pill red">{count("deny")} blocked</span>
        {outside > 0 && (
          <span className="pill" title="These run now, but once mail or web content was read in a conversation they ask first">
            {outside} act outside
          </span>
        )}
      </div>
      {unlisted.length > 0 && (
        <div className="outside-notice" role="note">
          Not shown yet: {unlisted.map(([n]) => n).join(", ")}. Open MCP servers and press <b>Test</b> on {unlisted.length === 1 ? "it" : "each"} to
          list its tools.
        </div>
      )}
      <div className="tool-decisions-filters">
        <input className="tool-filter" placeholder="Filter tools…" value={filter} onChange={(e) => setFilter(e.target.value)} />
        <select aria-label="Agent" value={agent} onChange={(e) => setAgent(e.target.value)}>
          <option value="">Every agent</option>
          {data.agents.map((a) => (
            <option key={a} value={a}>
              {a}
            </option>
          ))}
        </select>
        <div className="seg-control" role="radiogroup" aria-label="Show">
          {SHOW.map((s) => (
            <button key={s.id} role="radio" aria-checked={show === s.id} className={show === s.id ? "on" : ""} onClick={() => setShow(s.id)}>
              {s.label}
            </button>
          ))}
        </div>
      </div>
      {groups.length === 0 && <div className="empty">No tool matches.</div>}
      {groups.map(([source, rows]) => (
        <section key={source} className="tool-group">
          <h3>
            {sourceLabel(source)} <span className="muted small">{rows.length}</span>
          </h3>
          <table className="tool-table">
            <tbody>
              {rows.map((r) => (
                <tr key={`${r.tool}|${r.decision}|${r.rule}`}>
                  <td className="tool-name">
                    <div className="mono">{r.tool}</div>
                    <div className="muted small" title={r.agents.join(", ")}>
                      {r.agents.length > 4 ? `${r.agents.slice(0, 4).join(", ")} and ${r.agents.length - 4} more` : r.agents.join(", ")}
                    </div>
                  </td>
                  <td className="tool-state">
                    <span className={LABEL[r.decision].cls}>{LABEL[r.decision].text}</span>
                    {r.setting === "unset" && <span className="pill amber">not set</span>}
                    {r.setting === "changed" && <span className="pill red">changed</span>}
                    {r.outside_asks && (
                      <div className="small outside-note" title="Once mail or web content was read in a conversation, this tool asks first">
                        asks after outside content
                      </div>
                    )}
                    <div className="muted small rule" title={`${r.rule}\n${r.reason}`}>
                      {ruleLabel(r)}
                    </div>
                  </td>
                  <td className="tool-choice">
                    {r.source.startsWith("mcp:") ? (
                      <div className="seg-control" role="radiogroup" aria-label={`Setting for ${r.tool}`}>
                        {SETTINGS.map((s) => (
                          <button
                            key={s.id}
                            role="radio"
                            aria-checked={r.permission === s.id}
                            className={`${r.permission === s.id ? "on" : ""} ${s.id}`}
                            title={s.hint}
                            disabled={busy}
                            onClick={() => setTool(r, s.id)}
                          >
                            {s.label}
                          </button>
                        ))}
                      </div>
                    ) : (
                      <span className="muted small">set by approval rules</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ))}
      {data.errors.length > 0 && (
        <div className="tool-errors">
          {data.errors.map((e, i) => (
            <div key={i} className="error small">
              {e.where}: {e.message}
            </div>
          ))}
        </div>
      )}
      {status}
    </div>
  );
}

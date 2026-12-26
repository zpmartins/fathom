import { useEffect, useMemo, useState } from "react";
import { api } from "../../api";
import { useNames } from "../../naming";
import { useAction } from "./common";

export type Setting = "allow" | "ask" | "deny";
export type ToolRow = {
  name: string;
  description: string;
  permission: Setting | null; // the setting that applies (null: not set, or changed)
  was: Setting | null; // for a changed tool: what the owner had set
  state: "unset" | "set" | "changed";
  gone: boolean;
  first_seen: string | null;
  last_seen: string | null;
  set_at: string | null;
  set_by: string | null;
  suggested: "allow" | "ask" | "deny";
  suggested_by: string;
  decision: "allow" | "ask" | "deny";
  reason: string;
};
export type ToolTable = { server: string; listed_at: string | null; tools: ToolRow[] };

export const SETTINGS: { id: Setting; label: string; hint: string }[] = [
  { id: "allow", label: "Run", hint: "Runs without asking" },
  { id: "ask", label: "Ask me", hint: "Waits for your approval each time" },
  { id: "deny", label: "Block", hint: "Never runs" },
];

const day = (iso: string | null) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "never");

function StatePill({ t }: { t: ToolRow }) {
  if (t.gone) return <span className="pill">no longer offered</span>;
  if (t.state === "changed" && t.was === "deny")
    return (
      <span className="pill red" title="Its description or inputs changed since you blocked it. It stays blocked until you choose again.">
        changed, still blocked
      </span>
    );
  if (t.state === "changed")
    return (
      <span className="pill red" title={`You had set it to ${t.was}. Its description or inputs changed since, so it asks until you choose again.`}>
        changed, asks
      </span>
    );
  if (t.state === "unset") return <span className="pill amber">not set, asks</span>;
  return null;
}

// The per-tool settings of one MCP server: each tool runs, asks or is blocked.
export function ToolSettings({ server, refreshKey, onChanged }: { server: string; refreshKey?: number; onChanged?: () => void }) {
  const [table, setTable] = useState<ToolTable | null>(null);
  const [filter, setFilter] = useState("");
  const { busy, run, status } = useAction();
  const names = useNames();

  useEffect(() => {
    api<ToolTable>(`/settings/mcp/${server}/tools`)
      .then(setTable)
      .catch(() => setTable({ server, listed_at: null, tools: [] }));
  }, [server, refreshKey]);

  async function save(permissions: Record<string, Setting | null>, done: string) {
    const out = await run(() => api<ToolTable>(`/settings/mcp/${server}/tools`, { method: "PUT", body: { permissions } }), done);
    if (out) {
      setTable(out);
      onChanged?.();
    }
  }

  const shown = useMemo(() => {
    const q = filter.trim().toLowerCase();
    const rows = table?.tools ?? [];
    return q ? rows.filter((t) => t.name.toLowerCase().includes(q) || t.description.toLowerCase().includes(q)) : rows;
  }, [table, filter]);

  if (!table) return null;
  const live = table.tools.filter((t) => !t.gone);
  const count = (s: Setting) => live.filter((t) => t.state === "set" && t.permission === s).length;
  const unset = live.filter((t) => t.state !== "set");
  // Suggestions come from the approval rules; applying them is your choice.
  const suggestions = Object.fromEntries(unset.map((t) => [t.name, t.suggested] as const));

  return (
    <div className="tool-settings">
      <div className="section-head">
        <h3>Tools this server offers</h3>
        <span className="muted small">listed {day(table.listed_at)}</span>
      </div>
      {table.tools.length === 0 ? (
        <div className="empty">No tools recorded yet. Press Test to start the server and list what it offers.</div>
      ) : (
        <>
          <p className="muted small">
            Choose for each tool: <b>Run</b> (no prompt), <b>Ask me</b> (waits in {names.waiting}) or <b>Block</b>. A tool you have not set
            asks, and so does a tool whose description changed since you set it.
          </p>
          <div className="tool-summary">
            <span className="pill green">{count("allow")} run</span>
            <span className="pill amber">{count("ask")} ask</span>
            <span className="pill red">{count("deny")} blocked</span>
            <span className="pill">{unset.length} not set</span>
            <span className="spacer" />
            {unset.length > 0 && (
              <>
                <button disabled={busy} title="Set every tool not set yet to Ask me" onClick={() => save(Object.fromEntries(unset.map((t) => [t.name, "ask"])), "Every tool not set now asks.")}>
                  Set the rest to Ask me
                </button>
                <button
                  disabled={busy}
                  title="Set each tool not set yet to what your approval rules suggest (shown on each row)"
                  onClick={() => save(suggestions, "Suggestions applied. Check the list.")}
                >
                  Use suggestions
                </button>
              </>
            )}
          </div>
          {table.tools.length > 8 && <input className="tool-filter" placeholder="Filter tools…" value={filter} onChange={(e) => setFilter(e.target.value)} />}
          <table className="tool-table">
            <tbody>
              {shown.map((t) => (
                <tr key={t.name} className={t.gone ? "off" : ""}>
                  <td className="tool-name">
                    <div className="mono">{t.name}</div>
                    <div className="muted small">{t.description.split("\n")[0].slice(0, 200)}</div>
                  </td>
                  <td className="tool-state">
                    <StatePill t={t} />
                    {t.state !== "set" && !t.gone && (
                      <div className="muted small" title={`From: ${t.suggested_by}`}>
                        rules suggest: {SETTINGS.find((s) => s.id === t.suggested)?.label}
                      </div>
                    )}
                  </td>
                  <td className="tool-choice">
                    <div className="seg-control" role="radiogroup" aria-label={`Setting for ${t.name}`}>
                      {SETTINGS.map((s) => (
                        <button
                          key={s.id}
                          role="radio"
                          aria-checked={t.permission === s.id}
                          className={`${t.permission === s.id ? "on" : ""} ${s.id}`}
                          title={s.hint}
                          disabled={busy}
                          onClick={() => save({ [t.name]: s.id }, `${t.name}: ${s.label}.`)}
                        >
                          {s.label}
                        </button>
                      ))}
                    </div>
                    {/* Always rendered (hidden when there is nothing to clear) so the switches line up. */}
                    <button
                      className={`link small ${t.permission !== null || t.state === "changed" ? "" : "invisible"}`}
                      disabled={busy || (t.permission === null && t.state !== "changed")}
                      aria-hidden={t.permission === null && t.state !== "changed"}
                      title="Clear: the tool asks"
                      onClick={() => save({ [t.name]: null }, `${t.name}: not set (asks).`)}
                    >
                      clear
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      {status}
    </div>
  );
}

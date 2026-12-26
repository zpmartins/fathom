// Write calls from other tools (MCP clients such as Claude Code) that wait for
// the owner's approval (F-028). Approving runs the call now; the client reads
// the outcome with approval_status.
import { useCallback, useEffect, useState } from "react";
import { api } from "../api";

export type McpCall = {
  id: string;
  tool: string;
  client: string;
  created: string;
  status: string;
  what: string;
  reason: string | null;
  result: string | null;
  preview?: string;
};

const TOOL = { add_decision: "Decision", add_source: "Source", update_action: "Task" } as Record<string, string>;

export function McpCalls({ onChanged }: { onChanged?: () => void }) {
  const [calls, setCalls] = useState<McpCall[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const r = await api<{ pending?: McpCall[] }>("/mcp/pending");
      setCalls(Array.isArray(r?.pending) ? r.pending : []);
    } catch {
      /* this list is an extra: leave it out when it cannot load */
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const answer = async (c: McpCall, decision: "approve" | "reject") => {
    setBusy(c.id);
    setError(null);
    setDone(null);
    try {
      const r = await api<McpCall>(`/mcp/pending/${encodeURIComponent(c.id)}`, { method: "POST", body: { decision } });
      setDone(r.status === "failed" ? null : `${r.status === "approved" ? "Approved" : "Rejected"}: ${r.result ?? ""}`);
      if (r.status === "failed") setError(r.result ?? "failed");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
      await load();
      onChanged?.();
    }
  };

  if (!calls.length && !done && !error) return null;
  return (
    <section className="mcp-calls">
      <h3>From other tools</h3>
      <p className="muted small">
        Write calls from tools connected to Fathom over MCP (Claude Code, Claude Desktop). Approving one makes the change
        now; the tool reads the outcome later.
      </p>
      {error && <div className="error">{error}</div>}
      {done && <div className="notice">{done}</div>}
      {calls.map((c) => (
        <div key={c.id} className="card">
          <div className="card-title">
            <span className="pill approval">{TOOL[c.tool] ?? c.tool}</span>
            <span>
              from <b>{c.client}</b>
            </span>
            <span className="muted small">
              {c.created.slice(0, 16).replace("T", " ")} · {c.id}
            </span>
          </div>
          <div className="mcp-what">{c.what}</div>
          {c.preview && (
            <details>
              <summary>Show the text</summary>
              <pre className="mcp-preview">{c.preview}</pre>
            </details>
          )}
          <div className="row">
            <button className="primary" disabled={busy !== null} onClick={() => answer(c, "approve")}>
              {busy === c.id ? "Working…" : "Approve"}
            </button>
            <button disabled={busy !== null} onClick={() => answer(c, "reject")}>
              Reject
            </button>
          </div>
        </div>
      ))}
    </section>
  );
}

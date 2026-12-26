// Agent dry run: try an agent without letting it act.
// Built-in reads of the vault run; every other call is only recorded with
// what a real run would do. The model is called, so a run costs tokens.
import { useState } from "react";
import { api } from "../api";

export type DryStep = {
  agent: string;
  tool: string;
  source: string;
  args: string;
  would: "run" | "ask" | "block";
  done: boolean;
  reason: string | null;
  rule: string | null;
  outside: string[];
  kind: "read" | "handoff" | "run" | "ask" | "block";
};
export type DryReport = {
  agent: string | null;
  message: string;
  reply: string | null;
  steps: DryStep[];
  counts: { read: number; run: number; ask: number; block: number };
  warnings: string[];
  more: number;
};

const LABEL = { read: "Read", handoff: "Handed on", run: "Would run", ask: "Would ask you", block: "Blocked" };
const PILL = { read: "done", handoff: "done", run: "", ask: "waiting", block: "error" };

export function DryRunSteps({ report }: { report: DryReport }) {
  const c = report.counts;
  return (
    <div className="dry-report">
      <div className="dry-counts small">
        <span className="pill done">{c.read} read</span> <span className="pill">{c.run} would run</span>{" "}
        <span className="pill waiting">{c.ask} would ask you</span> <span className="pill error">{c.block} blocked</span>{" "}
        <span className="muted">Nothing was written or sent.</span>
      </div>
      {report.steps.length === 0 ? (
        <div className="muted small">The agent made no tool calls.</div>
      ) : (
        <table className="dry-steps">
          <tbody>
            {report.steps.map((s, i) => {
              const kind = s.kind ?? (s.done ? "read" : s.would);
              return (
                <tr key={i}>
                  <td>
                    <span className={`pill ${PILL[kind]}`}>{LABEL[kind]}</span>
                  </td>
                  <td className="mono small">{s.agent}</td>
                  <td>
                    <span className="mono">{s.tool}</span>{" "}
                    {s.source !== "builtin" && <span className="muted small">({s.source})</span>}
                    <div className="mono small muted dry-args">{s.args}</div>
                    {!s.done && s.reason && kind !== "run" && <div className="small">{s.reason}</div>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {report.more > 0 && <div className="muted small">… and {report.more} more calls.</div>}
      {report.warnings.map((w, i) => (
        <div key={i} className="muted small">
          {w}
        </div>
      ))}
      {report.reply && (
        <details open>
          <summary>The agent's reply</summary>
          <pre className="dry-reply">{report.reply}</pre>
        </details>
      )}
    </div>
  );
}

export function DryRun({ agent }: { agent: string }) {
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<DryReport | null>(null);
  const go = async () => {
    setBusy(true);
    setError(null);
    setReport(null);
    try {
      setReport(await api<DryReport>("/dry-run", { method: "POST", body: { message, agent } }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="dry-run">
      <div className="small">
        <b>Dry run</b>{" "}
        <span className="muted">
          · see what this agent would read, call and write, without letting it act. It reads the vault; every other call
          is only listed. It calls the model, so it costs a turn's tokens.
        </span>
      </div>
      <div className="row">
        <input
          className="grow"
          aria-label={`Dry run request for ${agent}`}
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          placeholder="What it should do, as you would ask in chat"
        />
        <button disabled={busy || !message.trim()} onClick={go}>
          {busy ? "Running…" : "Dry run"}
        </button>
      </div>
      {error && <div className="error">{error}</div>}
      {report && <DryRunSteps report={report} />}
    </section>
  );
}

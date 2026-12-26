import { useState } from "react";
import { api } from "../../api";
import { useAction, useLoad } from "./common";

type Status = "ok" | "warn" | "fail" | "info";
export type Check = { id: string; group: string; title: string; status: Status; detail: string; fix: string };
export type DoctorData = {
  checks: Check[];
  summary: { ok: number; warn: number; fail: number; info: number; ready: boolean; dummy?: boolean };
  connect: boolean;
};

const MARK: Record<Status, string> = { ok: "✓", warn: "!", fail: "✗", info: "·" };
const WORD: Record<Status, string> = { ok: "ok", warn: "warning", fail: "fix this", info: "note" };

// The checks in their groups, in the order the server gave them.
export function groups(checks: Check[]): [string, Check[]][] {
  const out = new Map<string, Check[]>();
  for (const c of checks) out.set(c.group, [...(out.get(c.group) ?? []), c]);
  return [...out.entries()];
}

export function verdict(s: DoctorData["summary"]): { level: "ok" | "warn" | "fail"; text: string } {
  if (!s.ready) return { level: "fail", text: `Not ready: ${s.fail} ${s.fail === 1 ? "thing needs" : "things need"} fixing first.` };
  if (s.dummy) return { level: "warn", text: "Ready to try in dummy mode: replies are placeholders, no model is called." };
  if (s.warn) return { level: "warn", text: `Ready, with ${s.warn} ${s.warn === 1 ? "warning" : "warnings"}.` };
  return { level: "ok", text: "Ready for a real run." };
}

// fathom doctor in the web UI: is everything in place for a real run?
export function Doctor({ onSetupModel }: { onSetupModel?: () => void }) {
  const offline = useLoad<DoctorData>("/doctor");
  const [connected, setConnected] = useState<DoctorData | null>(null);
  const { busy, run, status } = useAction();
  const d = connected ?? offline.data;

  const recheck = () => {
    setConnected(null);
    offline.reload();
  };
  const connect = async () => {
    const out = await run(() => api<DoctorData>("/doctor?connect=true"));
    if (out) setConnected(out);
  };

  return (
    <div className="page doctor">
      <div className="section-head">
        <h2>Setup check</h2>
        <button onClick={recheck} disabled={busy}>
          Check again
        </button>
        <button className="primary" onClick={connect} disabled={busy}>
          {busy ? "Checking…" : "Check connections too"}
        </button>
      </div>
      <p className="muted">
        Everything a real run needs: keys, models, the vault, MCP servers and the web build. No model is called.{" "}
        <b>Check connections too</b> asks each model provider whether your key works and the model exists (no tokens
        are spent) and starts each MCP server. The same check is <code>fathom doctor</code>; then{" "}
        <code>fathom first-run</code> walks you through the live checks.
      </p>
      {offline.error && <div className="error">{offline.error}</div>}
      {status}
      {d && (
        <>
          <div className={`doctor-verdict ${verdict(d.summary).level}`} role="status">
            <b>{verdict(d.summary).text}</b>
            <span className="muted small">
              {d.summary.ok} ok · {d.summary.warn} {d.summary.warn === 1 ? "warning" : "warnings"} · {d.summary.fail} to fix
              {d.connect ? " · connections checked" : ""}
            </span>
          </div>
          {groups(d.checks).map(([group, checks]) => (
            <section className="card doctor-group" key={group}>
              <div className="card-title">{group}</div>
              <ul className="doctor-list">
                {checks.map((c, i) => (
                  <li key={`${c.id}-${i}`} className={`doctor-check ${c.status}`}>
                    <span className={`doctor-mark ${c.status}`} aria-label={WORD[c.status]} title={WORD[c.status]}>
                      {MARK[c.status]}
                    </span>
                    <div>
                      <div>
                        <b>{c.title}</b>
                        {c.detail && <span className="muted">: {c.detail}</span>}
                      </div>
                      {c.fix && c.status !== "ok" && <div className="doctor-fix small">→ {c.fix}</div>}
                      {/* the wizard changes the default model: not for a fix that names another profile.
                          The search model's own wizard is on the same page. */}
                      {onSetupModel && c.status === "fail" && /fathom setup(?! --name)/.test(c.fix) && (
                        <button className="small" onClick={onSetupModel}>
                          {c.fix.includes("--search") ? "Set up the search model" : "Set up a model"}
                        </button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </>
      )}
    </div>
  );
}

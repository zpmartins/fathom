import { useCallback, useEffect, useState } from "react";
import { api, type Draft, type TurnResult } from "../api";

// Replies an agent drafted: the owner edits them here and presses Send. Send
// starts one turn that sends the text as written; the send call itself still
// waits for approval in Waiting for you.
export function Drafts({ onChanged, onOpenThread }: { onChanged: () => void; onOpenThread: (id: string) => void }) {
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [edits, setEdits] = useState<Record<string, Partial<Draft>>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setDrafts((await api<{ drafts?: Draft[] }>("/drafts")).drafts ?? []);
    } catch (e) {
      setError(String(e));
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const field = (d: Draft, key: "to" | "cc" | "subject" | "body") => {
    const v = edits[d.id]?.[key] ?? d[key];
    return Array.isArray(v) ? v.join(", ") : (v as string);
  };
  const setField = (d: Draft, key: "to" | "cc" | "subject" | "body", value: string) =>
    setEdits((e) => ({
      ...e,
      [d.id]: { ...e[d.id], [key]: key === "to" || key === "cc" ? value.split(/[,;]/).map((s) => s.trim()).filter(Boolean) : value },
    }));

  async function run(d: Draft, what: "save" | "send" | "discard" | "reopen") {
    setBusy(`${what}:${d.id}`);
    setError(null);
    setNotice(null);
    try {
      const change = edits[d.id];
      if ((what === "save" || what === "send") && change) {
        await api(`/drafts/${d.id}`, { method: "PUT", body: change });
        setEdits((e) => {
          const { [d.id]: _, ...rest } = e;
          return rest;
        });
      }
      if (what === "send") {
        const r = await api<TurnResult>(`/drafts/${d.id}/send`, { method: "POST" });
        setNotice(r.interrupt ? "Approve the send below to deliver it." : r.reply || "Sent.");
        onChanged();
      } else if (what === "discard") {
        await api(`/drafts/${d.id}`, { method: "DELETE" });
      } else if (what === "reopen") {
        await api(`/drafts/${d.id}/reopen`, { method: "POST" });
      } else {
        setNotice("Saved.");
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(null);
      load();
    }
  }

  if (drafts.length === 0) return null;
  return (
    <section className="drafts">
      <h3>Replies to review</h3>
      {error && <div className="error">{error}</div>}
      {notice && <div className="notice">{notice}</div>}
      {drafts.map((d) => {
        const sending = d.status === "sending";
        return (
          <div key={d.id} className="card draft">
            <div className="card-title">
              <span className="pill">{d.channel === "mail" ? "Email" : "Chat"}</span>
              <span>{d.about || d.subject || "Reply"}</span>
              <span className="spacer" />
              {sending && (
                <span className="pill approval">{d.waiting ? "Waiting for your approval" : "Sent or stopped"}</span>
              )}
            </div>
            <div className="draft-form">
              <label>
                To
                <input value={field(d, "to")} disabled={sending} placeholder={d.in_reply_to ? "the sender" : ""} onChange={(e) => setField(d, "to", e.target.value)} />
              </label>
              {(d.cc.length > 0 || edits[d.id]?.cc) && (
                <label>
                  Cc
                  <input value={field(d, "cc")} disabled={sending} onChange={(e) => setField(d, "cc", e.target.value)} />
                </label>
              )}
              {d.channel === "mail" && (
                <label>
                  Subject
                  <input value={field(d, "subject")} disabled={sending} onChange={(e) => setField(d, "subject", e.target.value)} />
                </label>
              )}
              <label>
                Message
                <textarea rows={Math.min(14, Math.max(4, field(d, "body").split("\n").length + 1))} value={field(d, "body")} disabled={sending} onChange={(e) => setField(d, "body", e.target.value)} />
              </label>
            </div>
            <div className="row">
              {!sending ? (
                <>
                  <button className="primary" disabled={busy !== null || !field(d, "body").trim()} onClick={() => run(d, "send")}>
                    {busy === `send:${d.id}` ? "Sending…" : "Send"}
                  </button>
                  <button disabled={busy !== null || !edits[d.id]} onClick={() => run(d, "save")}>
                    Save
                  </button>
                  <button disabled={busy !== null} onClick={() => run(d, "discard")}>
                    Discard
                  </button>
                </>
              ) : (
                <>
                  <button onClick={() => onOpenThread(d.send_thread)}>Open the chat</button>
                  {!d.waiting && (
                    <>
                      <button className="primary" disabled={busy !== null} onClick={() => run(d, "discard")}>
                        Done
                      </button>
                      <button disabled={busy !== null} onClick={() => run(d, "reopen")}>
                        Edit again
                      </button>
                    </>
                  )}
                </>
              )}
              {d.agent_thread && !sending && (
                <button className="link" onClick={() => onOpenThread(d.agent_thread)}>
                  Where it was drafted
                </button>
              )}
            </div>
          </div>
        );
      })}
    </section>
  );
}

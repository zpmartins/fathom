// Captures from email that wait for review (F-039): with "Review captures
// first" on, a tagged mail from a safe sender waits here instead of being
// filed. Accept files it as shown (or as edited); Reject files nothing.
import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { useNames } from "../naming";

export type WaitingCapture = {
  id: string;
  text: string;
  subject: string;
  sender: string;
  written: string;
  created: string;
  status: string;
  result: string | null;
  edited: boolean;
  files?: string[]; // F-041: the mail's files, kept once it is accepted
  preview?: { kind: string; text: string; owner?: string | null; due?: string | null; when?: string; problem?: string };
};

const KIND: Record<string, string> = { todo: "To-do", note: "Note", log: "Worklog", decision: "Decision", event: "Event" };

function Item({
  c,
  busy,
  answer,
}: {
  c: WaitingCapture;
  busy: string | null;
  answer: (c: WaitingCapture, decision: "accept" | "reject", text?: string) => Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(c.text);
  const p = c.preview;
  return (
    <div className="card capture-review-item">
      <div className="card-title">
        <span className="pill approval">{KIND[p?.kind ?? ""] ?? "Capture"}</span>
        <span>
          from <b>{c.sender}</b>
        </span>
        <span className="muted small">
          {c.written.slice(0, 16).replace("T", " ")} · {c.id}
        </span>
      </div>
      <div className="muted small">Subject: {c.subject}</div>
      {editing ? (
        <textarea aria-label={`Edit ${c.id}`} className="capture-review-edit" rows={2} value={text} onChange={(e) => setText(e.target.value)} />
      ) : (
        <div className="mcp-what">{p?.text || c.text}</div>
      )}
      {!editing && p && (p.owner || p.due) && (
        <div className="muted small">
          {p.owner && <>owner {p.owner}</>}
          {p.owner && p.due && " · "}
          {p.due && <>due {p.due}</>}
        </div>
      )}
      {!editing && p?.kind === "event" && (
        <div className={p.problem ? "error small" : "muted small"}>
          {p.problem ? `Cannot add it yet: ${p.problem}. Edit the text, or reject it.` : `${p.when} · added to your calendar only when you press Add to calendar`}
        </div>
      )}
      {!!c.files?.length && (
        <div className="muted small capture-review-files">
          📎 {c.files.join(", ")}{" "}
          <span>(kept in the vault if you accept, deleted if you reject)</span>
        </div>
      )}
      <div className="row">
        <button className="primary" disabled={busy !== null || !text.trim()} onClick={() => answer(c, "accept", editing ? text : undefined)}>
          {busy === c.id ? "Working…" : p?.kind === "event" ? (editing ? "Add edited to calendar" : "Add to calendar") : editing ? "Accept edited" : "Accept"}
        </button>
        <button disabled={busy !== null} onClick={() => (editing ? (setEditing(false), setText(c.text)) : setEditing(true))}>
          {editing ? "Cancel edit" : "Edit"}
        </button>
        <button disabled={busy !== null} onClick={() => answer(c, "reject")}>
          Reject
        </button>
      </div>
    </div>
  );
}

export function CaptureReview({ onChanged }: { onChanged?: () => void }) {
  const names = useNames();
  const [items, setItems] = useState<WaitingCapture[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const r = await api<{ pending?: WaitingCapture[] }>("/capture/review");
      setItems(Array.isArray(r?.pending) ? r.pending : []);
    } catch {
      /* an extra on this screen: leave it out when it cannot load */
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const answer = async (c: WaitingCapture, decision: "accept" | "reject", text?: string) => {
    setBusy(c.id);
    setError(null);
    setDone(null);
    try {
      const body: Record<string, unknown> = { decision };
      if (text !== undefined) body.text = text;
      const r = await api<WaitingCapture>(`/capture/review/${encodeURIComponent(c.id)}`, { method: "POST", body });
      if (r.status === "failed") setError(r.result ?? "failed");
      else setDone(r.status === "accepted" ? `Filed ${r.result ?? ""}` : `Rejected: ${c.subject}`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
      await load();
      onChanged?.();
    }
  };

  if (!items.length && !done && !error) return null;
  return (
    <section className="capture-review">
      <h3>Captures from email</h3>
      <p className="muted small">
        Mails you tagged for Fathom, held for a look before they are filed ({names.settings} → Integrations → Capture from email →
        Review captures first). Accept files it in the inbox page; Edit changes the text first; Reject files nothing.
      </p>
      {error && <div className="error">{error}</div>}
      {done && <div className="notice">{done}</div>}
      {items.map((c) => (
        <Item key={c.id} c={c} busy={busy} answer={answer} />
      ))}
    </section>
  );
}

import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type ApprovalHint, type Interrupt } from "../api";
import { AnswerForm, InterruptSummary } from "../components/AnswerForm";
import { CaptureReview } from "../components/CaptureReview";
import { IssueOffers } from "../components/IssueOffers";
import { WorkflowWaits } from "../components/WorkflowWaits";
import { Drafts } from "../components/Drafts";
import { Gardener } from "../components/Gardener";
import { McpCalls } from "../components/McpCalls";

const KIND = { approval: "Approval", question: "Question", note: "Note to confirm", limit: "Token limit" };

const keyOf = (p: Interrupt) => `${p.thread_id}:${p.id}`;

// A readable name for the thread an item waits on.
export function threadLabel(id: string): string {
  let m = id.match(/^routine-(.+)-(\d{4}-\d{2}-\d{2})$/);
  if (m) return `Routine ${m[1]} · ${m[2]}`;
  m = id.match(/^agenda-(\d{4}-\d{2}-\d{2})$/);
  if (m) return `Reading the calendar · ${m[1]}`;
  m = id.match(/^meeting-(\d{4}-\d{2}-\d{2})-(.+)\.capture$/);
  if (m) return `Meeting notes · ${m[2].replace(/-/g, " ")} · ${m[1]}`;
  m = id.match(/^draft-send-(d-[a-z0-9]+)-[a-z0-9]+$/);
  if (m) return `Sending a reply · ${m[1]}`;
  m = id.match(/^inbox-(\d{4}-\d{2}-\d{2})-list/);
  if (m) return `Inbox · new mail · ${m[1]}`;
  m = id.match(/^inbox-(\d{4}-\d{2}-\d{2})-/);
  if (m) return `Inbox · an email · ${m[1]}`;
  m = id.match(/^mcp-([a-z0-9-]+)-([0-9a-f]{12})$/);
  if (m) return `Asked by ${m[1]} over MCP · ${m[2].slice(0, 6)}`;
  const uuid = /^[0-9a-f]{8}-[0-9a-f-]{27}$/i.test(id);
  return `Chat · ${uuid ? id.slice(0, 8) : id}`;
}

function typing(e: KeyboardEvent): boolean {
  const t = e.target as HTMLElement | null;
  return !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable);
}

export function Approvals({
  pending,
  mcpWaiting = 0,
  onChanged,
  onOpenThread,
}: {
  pending: Interrupt[];
  mcpWaiting?: number;
  onChanged: () => void;
  onOpenThread: (id: string) => void;
}) {
  const [hints, setHints] = useState<ApprovalHint[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [focus, setFocus] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadHints = useCallback(async () => {
    try {
      setHints((await api<{ hints: ApprovalHint[] }>("/approval-hints")).hints);
    } catch {
      /* the suggestions are a nicety: leave them out */
    }
  }, []);

  useEffect(() => {
    loadHints();
  }, [loadHints]);

  // Keep the selection and focus to what still waits.
  const keys = useMemo(() => new Set(pending.map(keyOf)), [pending]);
  useEffect(() => {
    setSelected((s) => new Set([...s].filter((k) => keys.has(k))));
    setFocus((f) => Math.max(0, Math.min(f, pending.length - 1)));
  }, [keys, pending.length]);

  const approvals = pending.filter((p) => p.kind === "approval");
  const chosen = approvals.filter((p) => selected.has(keyOf(p)));

  const answerMany = useCallback(
    async (items: Interrupt[], type: "approve" | "reject") => {
      if (!items.length) return;
      setBusy(type);
      setError(null);
      setNotice(null);
      let done = 0;
      const failed: string[] = [];
      // One at a time: each answer resumes its thread for a turn.
      for (const p of items) {
        try {
          await api(`/approvals/${encodeURIComponent(p.thread_id)}`, {
            method: "POST",
            body: { interrupt_id: p.id, value: { type } },
          });
          done++;
        } catch (e) {
          failed.push(`${threadLabel(p.thread_id)}: ${(e as Error).message}`);
        }
      }
      setBusy(null);
      setSelected(new Set());
      if (done) setNotice(`${type === "approve" ? "Approved" : "Rejected"} ${done}.`);
      if (failed.length) setError(failed.join(" · "));
      onChanged();
      loadHints();
    },
    [onChanged, loadHints],
  );

  const toggle = (p: Interrupt) =>
    setSelected((s) => {
      const n = new Set(s);
      if (n.has(keyOf(p))) n.delete(keyOf(p));
      else n.add(keyOf(p));
      return n;
    });

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (typing(e) || e.metaKey || e.ctrlKey || e.altKey || busy) return;
      const p = pending[focus];
      if (e.key === "j" || e.key === "ArrowDown") setFocus((f) => Math.min(f + 1, pending.length - 1));
      else if (e.key === "k" || e.key === "ArrowUp") setFocus((f) => Math.max(f - 1, 0));
      else if (!p) return;
      else if (e.key === "x" && p.kind === "approval") toggle(p);
      else if (e.key === "a" && p.kind === "approval") answerMany([p], "approve");
      else if (e.key === "r" && p.kind === "approval") answerMany([p], "reject");
      else if (e.key === "o") onOpenThread(p.thread_id);
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pending, focus, busy, answerMany, onOpenThread]);

  useEffect(() => {
    document.getElementById(`waiting-${focus}`)?.scrollIntoView?.({ block: "nearest" });
  }, [focus]);

  const answerHint = async (h: ApprovalHint, action: "accept" | "dismiss") => {
    setBusy(`hint:${h.key}`);
    try {
      await api("/approval-hints", { method: "POST", body: { key: h.key, action } });
      if (action === "accept") setNotice(`Saved: ${h.tool} (${h.source}) now runs without asking.`);
      await loadHints();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="page waiting-page">
      <h2>Waiting for you</h2>
      <p className="muted">
        Approvals, questions and notes from chats and routines. Answering one lets its thread carry on.
        {pending.length > 0 && (
          <>
            {" "}
            Keys: <kbd>j</kbd>/<kbd>k</kbd> move, <kbd>a</kbd> approve, <kbd>r</kbd> reject, <kbd>x</kbd> select,{" "}
            <kbd>o</kbd> open the chat.
          </>
        )}
      </p>
      {hints.map((h) => (
        <div key={h.key} className="card hint">
          <div>
            You approved <code>{h.tool}</code> <span className="muted">({h.source})</span> {h.approvals} times in the last
            30 days and never rejected or changed it. Let it run without asking?
          </div>
          <div className="row">
            <button className="primary" disabled={busy !== null} onClick={() => answerHint(h, "accept")}>
              Always allow
            </button>
            <button disabled={busy !== null} onClick={() => answerHint(h, "dismiss")}>
              Keep asking
            </button>
          </div>
        </div>
      ))}
      {error && <div className="error">{error}</div>}
      {notice && <div className="notice">{notice}</div>}
      {approvals.length > 1 && (
        <div className="row toolbar batch">
          <label className="check">
            <input
              type="checkbox"
              checked={chosen.length === approvals.length}
              onChange={(e) => setSelected(e.target.checked ? new Set(approvals.map(keyOf)) : new Set())}
            />{" "}
            All approvals
          </label>
          <span className="spacer" />
          <button className="primary" disabled={!chosen.length || busy !== null} onClick={() => answerMany(chosen, "approve")}>
            {busy === "approve" ? "Approving…" : `Approve selected (${chosen.length})`}
          </button>
          <button disabled={!chosen.length || busy !== null} onClick={() => answerMany(chosen, "reject")}>
            {busy === "reject" ? "Rejecting…" : `Reject selected (${chosen.length})`}
          </button>
        </div>
      )}
      <CaptureReview onChanged={onChanged} />
      <IssueOffers onChanged={onChanged} />
      <WorkflowWaits onChanged={onChanged} />
      <McpCalls onChanged={onChanged} />
      <Gardener onChanged={onChanged} />
      <Drafts onChanged={onChanged} onOpenThread={onOpenThread} />
      {pending.length === 0 && mcpWaiting === 0 && <div className="empty">Nothing is waiting.</div>}
      {pending.map((p, i) => (
        <div
          key={keyOf(p)}
          id={`waiting-${i}`}
          className={`card${i === focus ? " focused" : ""}`}
          onClick={() => setFocus(i)}
        >
          <div className="card-title">
            {p.kind === "approval" && (
              <input
                type="checkbox"
                aria-label={`Select ${threadLabel(p.thread_id)}`}
                checked={selected.has(keyOf(p))}
                onChange={() => toggle(p)}
              />
            )}
            <span className={`pill ${p.kind}`}>{KIND[p.kind]}</span>
            <a
              href="#"
              title={p.thread_id}
              onClick={(e) => {
                e.preventDefault();
                onOpenThread(p.thread_id);
              }}
            >
              {threadLabel(p.thread_id)}
            </a>
          </div>
          <InterruptSummary intr={p} />
          <AnswerForm
            intr={p}
            onDone={() => {
              onChanged();
              loadHints();
            }}
          />
        </div>
      ))}
    </div>
  );
}

import { useState } from "react";
import { api, type Interrupt, type TurnResult } from "../api";

// The owner's answer to one interrupt: an approval, questions, or a note.
// The server checks the answer again (e.g. no "always" on locked approvals).

export function InterruptSummary({ intr }: { intr: Interrupt }) {
  const p = intr.payload;
  if (intr.kind === "question") {
    return (
      <ul className="questions">
        {(p.questions ?? []).map((q: string, i: number) => (
          <li key={i}>{q}</li>
        ))}
      </ul>
    );
  }
  if (intr.kind === "note") {
    return (
      <div className="kv">
        <div>
          <b>{p.action === "remove" ? "Remove note on" : "Save note on"}</b> [[{String(p.page)}]]
        </div>
        <blockquote>{String(p.note ?? "")}</blockquote>
        {p.answer && <div className="muted">Your answer: “{String(p.answer)}”</div>}
      </div>
    );
  }
  if (intr.kind === "limit") {
    return (
      <div className="kv">
        <div>
          <b>A limit is reached.</b> Fathom waits for you before it uses more.
        </div>
        <ul>
          {(p.limits ?? []).map((l: string) => (
            <li key={l}>{l}</li>
          ))}
        </ul>
        <div className="muted">
          {p.agent === "orchestrator" ? "The main agent" : `Agent ${String(p.agent)}`} runs on {String(p.model)}.
        </div>
      </div>
    );
  }
  const outside: string[] = Array.isArray(p.outside) ? p.outside.map(String) : [];
  return (
    <div className="kv">
      {outside.length > 0 && <OutsideNotice sources={outside} />}
      <div>
        <b>tool</b> <code>{String(p.tool)}</code>
        {p.agent && (
          <>
            {" "}
            <b>agent</b> {String(p.agent)}
          </>
        )}
      </div>
      {p.target && (
        <div>
          <b>clicks</b> “{String(p.target)}”
        </div>
      )}
      <pre className="args">{JSON.stringify(p.args, null, 2)}</pre>
      {p.reason && <div className="muted">{String(p.reason)}</div>}
      {!p.reason && p.rule && <div className="muted">rule: {String(p.rule)}</div>}
    </div>
  );
}

// The outside-content guard raised this call (or it asks anyway and the
// conversation has read outside text): say where that text came from, so the
// owner can check the step is really theirs before approving.
export function OutsideNotice({ sources }: { sources: string[] }) {
  return (
    <div className="outside-notice" role="note">
      <b>Outside content was read in this conversation</b>
      <ul>
        {sources.map((s) => (
          <li key={s}>{s}</li>
        ))}
      </ul>
      <span>
        Text from a mail, a web page or another system can ask for things. Approve only if this step is
        what you wanted.
      </span>
    </div>
  );
}

export function AnswerForm({
  intr,
  onDone,
  submit,
}: {
  intr: Interrupt;
  onDone: (r: TurnResult) => void;
  /** Send the answer another way (Chat streams the turn it resumes). */
  submit?: (value: Record<string, unknown>) => Promise<TurnResult>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [comment, setComment] = useState("");
  const [answers, setAnswers] = useState<string[]>(
    (intr.payload.questions ?? []).map(() => ""),
  );
  const [editing, setEditing] = useState(false);
  const [editText, setEditText] = useState(
    intr.kind === "note"
      ? String(intr.payload.note ?? "")
      : JSON.stringify(intr.payload.args ?? {}, null, 2),
  );

  async function send(value: Record<string, unknown>) {
    setBusy(true);
    setError(null);
    try {
      const r = submit
        ? await submit(value)
        : await api<TurnResult>(`/approvals/${encodeURIComponent(intr.thread_id)}`, {
            method: "POST",
            body: { interrupt_id: intr.id, value },
          });
      onDone(r);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const withComment = (v: Record<string, unknown>) =>
    comment.trim() ? { ...v, comment: comment.trim() } : v;

  if (intr.kind === "question") {
    return (
      <form
        className="answer"
        onSubmit={(e) => {
          e.preventDefault();
          send({ answers });
        }}
      >
        {(intr.payload.questions ?? []).map((q: string, i: number) => (
          <label key={i}>
            {q}
            <input
              value={answers[i]}
              placeholder="Leave empty to skip"
              onChange={(e) => setAnswers(answers.map((a, j) => (j === i ? e.target.value : a)))}
            />
          </label>
        ))}
        <div className="row">
          <button className="primary" disabled={busy}>
            Answer
          </button>
        </div>
        {error && <div className="error">{error}</div>}
      </form>
    );
  }

  if (intr.kind === "note") {
    const remove = intr.payload.action === "remove";
    return (
      <div className="answer">
        {editing && <textarea rows={3} value={editText} onChange={(e) => setEditText(e.target.value)} />}
        <div className="row">
          {editing ? (
            <button className="primary" disabled={busy || !editText.trim()} onClick={() => send({ type: "edit", note: editText })}>
              Save edited note
            </button>
          ) : (
            <button className="primary" disabled={busy} onClick={() => send({ type: "save" })}>
              {remove ? "Remove" : "Save"}
            </button>
          )}
          {!remove && !editing && (
            <button disabled={busy} onClick={() => setEditing(true)}>
              Edit
            </button>
          )}
          <button disabled={busy} onClick={() => send({ type: "decline" })}>
            Decline
          </button>
        </div>
        {error && <div className="error">{error}</div>}
      </div>
    );
  }

  if (intr.kind === "limit") {
    const p = intr.payload;
    return (
      <div className="answer">
        <div className="row">
          <button className="primary" disabled={busy} onClick={() => send({ type: "go_on" })}>
            Go on: {String(p.more)} more
          </button>
          {p.handover && (
            <button disabled={busy} onClick={() => send({ type: "handover" })}>
              Let the main agent finish
            </button>
          )}
          <button disabled={busy} onClick={() => send({ type: "stop" })}>
            Stop here
          </button>
        </div>
        {p.handover && <div className="muted small">The main agent would finish on {String(p.handover)}.</div>}
        {busy && <div className="muted">Working…</div>}
        {error && <div className="error">{error}</div>}
      </div>
    );
  }

  const always = intr.payload.always !== false;
  return (
    <div className="answer">
      {editing && (
        <textarea
          className="mono"
          rows={8}
          value={editText}
          onChange={(e) => setEditText(e.target.value)}
        />
      )}
      <input
        value={comment}
        placeholder="Comment (optional; a rejection's comment goes to the agent)"
        onChange={(e) => setComment(e.target.value)}
      />
      <div className="row">
        {editing ? (
          <button
            className="primary"
            disabled={busy}
            onClick={() => {
              let args: unknown;
              try {
                args = JSON.parse(editText);
              } catch {
                setError("The arguments are not valid JSON.");
                return;
              }
              send(withComment({ type: "edit", args }));
            }}
          >
            Approve edited
          </button>
        ) : (
          <button className="primary" disabled={busy} onClick={() => send(withComment({ type: "approve" }))}>
            Approve
          </button>
        )}
        <button disabled={busy} onClick={() => send(withComment({ type: "reject" }))}>
          Reject
        </button>
        {!editing && (
          <button disabled={busy} onClick={() => setEditing(true)}>
            Edit args
          </button>
        )}
        {always && (
          <>
            <button disabled={busy} onClick={() => send(withComment({ type: "always_allow" }))}>
              Always allow
            </button>
            <button disabled={busy} onClick={() => send(withComment({ type: "always_deny" }))}>
              Always deny
            </button>
          </>
        )}
        {!always && <span className="muted">This one asks every time.</span>}
      </div>
      {busy && <div className="muted">Working… the agent continues after your answer.</div>}
      {error && <div className="error">{error}</div>}
    </div>
  );
}

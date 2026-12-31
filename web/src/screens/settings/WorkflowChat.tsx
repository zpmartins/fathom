// The chat that builds a workflow (F-043): say what it should do, see what it
// proposes, and choose whether it replaces what is on the screen. Each message
// is one call to the default model; nothing is saved until Save.
import { useEffect, useRef, useState } from "react";
import { api } from "../../api";
import { Diagram } from "../../components/Diagram";
import { useAction } from "./common";
import { describeCron } from "./Schedules";
import type { Workflow } from "./Workflows";

type Definition = Omit<Workflow, "name" | "diagram" | "version">;
export type Proposal = {
  reply: string;
  workflow: Definition | null;
  diagram: string;
  changes: string[];
  schedule: { schedule: string; input: string } | null;
  name: string | null;
  problem: string | null;
};
type Said =
  | { role: "user"; text: string }
  | { role: "assistant"; text: string; proposal: Proposal; choice: "open" | "replaced" | "kept" };

const EXAMPLES = [
  "Read a meeting's notes, draft a status update, let me check it, then file it",
  "Every Friday at 16:00, list what is blocked and draft a note to me about it",
];

export function WorkflowChat({
  current,
  name,
  onReplace,
  canUndo,
  onUndo,
}: {
  current: Definition;
  name: string | null;
  onReplace: (p: Proposal) => void;
  canUndo: boolean;
  onUndo: () => void;
}) {
  const [said, setSaid] = useState<Said[]>([]);
  const [text, setText] = useState("");
  const { busy, run, status } = useAction();
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (said.length) end.current?.scrollIntoView?.({ block: "nearest" });
  }, [said, busy]);

  async function send() {
    const message = text.trim();
    if (!message || busy) return;
    // A proposal left unanswered is not used.
    const before = said.map((m) => (m.role === "assistant" && m.choice === "open" ? { ...m, choice: "kept" as const } : m));
    const all: Said[] = [...before, { role: "user", text: message }];
    setSaid(all);
    setText("");
    const p = await run(() =>
      api<Proposal>("/workflows/assist", {
        method: "POST",
        body: {
          messages: all.slice(-40).map((m) => ({ role: m.role, text: m.text, workflow: m.role === "assistant" ? m.proposal.workflow : null })),
          current,
          name,
        },
      }),
    );
    if (p) setSaid([...all, { role: "assistant", text: p.reply, proposal: p, choice: "open" }]);
    else {
      setSaid(before); // not answered: the words go back in the box
      setText(message);
    }
  }

  const choose = (i: number, choice: "open" | "replaced" | "kept") =>
    setSaid((all) => all.map((m, j) => (j === i && m.role === "assistant" ? { ...m, choice } : m)));
  const latest = said.length - 1;

  return (
    <section className="card wf-chat" data-testid="wf-chat">
      <div className="card-title">
        <span>Describe it</span>
        <span className="muted small">Say what the workflow should do, or what to change. You choose whether to use the answer.</span>
      </div>
      {said.length > 0 && (
        <div className="wf-chat-log" aria-live="polite">
          {said.map((m, i) =>
            m.role === "user" ? (
              <div key={i} className="wf-said you">
                {m.text}
              </div>
            ) : (
              <div key={i} className="wf-said">
                <div>{m.text}</div>
                {m.proposal.problem && <div className="warning small">The definition it gave can't be used: {m.proposal.problem}. Say what to change and try again.</div>}
                {m.proposal.workflow && (
                  <>
                    {m.proposal.changes.length > 0 && (
                      <ul className="small wf-changes">
                        {m.proposal.changes.map((c) => (
                          <li key={c}>{c}</li>
                        ))}
                      </ul>
                    )}
                    {m.proposal.schedule && (
                      <div className="small">
                        Runs {describeCron(m.proposal.schedule.schedule) ?? m.proposal.schedule.schedule}
                        {m.proposal.schedule.input && ` with “${m.proposal.schedule.input}”`}, once you save it.
                      </div>
                    )}
                    {m.choice === "open" ? (
                      <div className="row wf-ask">
                        <b>Replace the current definition?</b>
                        <button
                          className="primary"
                          disabled={busy}
                          onClick={() => {
                            onReplace(m.proposal);
                            choose(i, "replaced");
                          }}
                        >
                          Replace it
                        </button>
                        <button disabled={busy} onClick={() => choose(i, "kept")}>
                          Keep mine
                        </button>
                      </div>
                    ) : (
                      <div className="row small muted">
                        {m.choice === "replaced" ? "Replaced. Press Save to keep it." : "Not used."}
                        {m.choice === "replaced" && i === latest && canUndo && (
                          <button
                            disabled={busy}
                            onClick={() => {
                              onUndo();
                              choose(i, "open");
                            }}
                          >
                            Undo
                          </button>
                        )}
                      </div>
                    )}
                    {i === latest && m.choice === "open" && <Diagram source={m.proposal.diagram} />}
                  </>
                )}
              </div>
            ),
          )}
          {busy && <div className="wf-said muted">Thinking…</div>}
          <div ref={end} />
        </div>
      )}
      <textarea
        rows={2}
        aria-label="Describe the workflow"
        placeholder={said.length ? "Say what to change…" : EXAMPLES[0]}
        value={text}
        maxLength={4000}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            void send();
          }
        }}
      />
      <div className="row">
        {said.length === 0 && !text && (
          <button className="chip" onClick={() => setText(EXAMPLES[1])}>
            {EXAMPLES[1]}
          </button>
        )}
        <span className="spacer" />
        <button disabled={busy || !text.trim()} onClick={send} title="A call to your default model (it costs tokens)">
          Send
        </button>
      </div>
      {status}
    </section>
  );
}

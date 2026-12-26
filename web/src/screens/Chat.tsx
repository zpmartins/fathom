import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  streamTurn,
  type Interrupt,
  type Message,
  type ThreadSummary,
  type ToolCall,
  type TurnEvent,
  type TurnResult,
} from "../api";
import { AnswerForm, InterruptSummary } from "../components/AnswerForm";
import { Markdown } from "../components/Markdown";

type Step = { call: ToolCall; result?: string };
type LiveStep = Step & { depth: number };

// Group each assistant message's tool calls with their results, so a turn
// reads as: your message, the agent's collapsible steps, the reply.
function toItems(messages: Message[]) {
  const results = new Map<string, string>();
  for (const m of messages) if (m.role === "tool" && m.tool_call_id) results.set(m.tool_call_id, m.text);
  const items: ({ kind: "user" | "reply"; text: string } | { kind: "steps"; steps: Step[] })[] = [];
  for (const m of messages) {
    if (m.role === "user") items.push({ kind: "user", text: m.text });
    if (m.role === "assistant") {
      if (m.tool_calls.length) {
        items.push({
          kind: "steps",
          steps: m.tool_calls.map((c) => ({ call: c, result: c.id ? results.get(c.id) : undefined })),
        });
      }
      if (m.text.trim()) items.push({ kind: "reply", text: m.text });
    }
  }
  return items;
}

function stepTarget(c: ToolCall): string {
  const a = (c.args ?? {}) as Record<string, unknown>;
  if (c.name === "task") return `→ ${String(a.subagent_type ?? "agent")}`;
  const target = a.file_path ?? a.path ?? a.query ?? a.url;
  return target ? String(target) : "";
}

function stepLabel(c: ToolCall): string {
  const a = (c.args ?? {}) as Record<string, unknown>;
  if (c.name === "task") return `delegated to ${String(a.subagent_type ?? "agent")}`;
  const target = a.file_path ?? a.path ?? a.query ?? a.url;
  return target ? `${c.name} ${String(target)}` : c.name;
}

export function Chat({
  initialThread,
  onChanged,
  onOpenPage,
}: {
  initialThread: string | null;
  onChanged: () => void;
  onOpenPage: (path: string) => void;
}) {
  const [threads, setThreads] = useState<ThreadSummary[]>([]);
  const [current, setCurrent] = useState<string | null>(initialThread);
  const [messages, setMessages] = useState<Message[]>([]);
  const [pending, setPending] = useState<Interrupt | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  // The turn running now, as it streams in: its steps and the reply so far.
  const [liveSteps, setLiveSteps] = useState<LiveStep[]>([]);
  const [liveReply, setLiveReply] = useState("");
  const [running, setRunning] = useState(false); // a turn started elsewhere
  const [stopping, setStopping] = useState(false);
  const [liveThread, setLiveThread] = useState<string | null>(null); // where this tab's turn runs
  const end = useRef<HTMLDivElement>(null);
  const shown = useRef<string | null>(null);
  const fresh = useRef<string | null>(null); // a thread this tab just made: nothing to load
  shown.current = current;

  const loadThreads = useCallback(async () => {
    try {
      setThreads((await api<{ threads: ThreadSummary[] }>("/threads")).threads);
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  const loadThread = useCallback(async (id: string) => {
    const t = await api<{ messages: Message[]; pending: Interrupt | null; running?: boolean; busy?: boolean }>(
      `/threads/${encodeURIComponent(id)}`,
    );
    if (shown.current !== id) return;
    setMessages(t.messages);
    setPending(t.pending);
    setRunning(!!t.running);
    if (!t.running) setStopping(false);
  }, []);

  useEffect(() => {
    loadThreads();
  }, [loadThreads]);

  useEffect(() => {
    setError(null);
    setWarnings([]);
    if (current && fresh.current === current) fresh.current = null;
    else if (current) loadThread(current).catch((e) => setError((e as Error).message));
    else {
      setMessages([]);
      setPending(null);
    }
  }, [current, loadThread]);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [messages, pending, busy, liveSteps, liveReply]);

  // A turn running from another tab or an earlier visit: check until it ends.
  useEffect(() => {
    if (!running || busy || !current) return;
    const t = window.setInterval(() => {
      loadThread(current).catch(() => undefined);
    }, 2000);
    return () => window.clearInterval(t);
  }, [running, busy, current, loadThread]);

  function onEvent(e: TurnEvent) {
    if (e.type === "reply") setLiveReply(e.text);
    else if (e.type === "tool_call") {
      setLiveReply("");
      setLiveSteps((s) => [...s, { call: { id: e.id, name: e.name, args: e.args }, depth: e.depth }]);
    } else if (e.type === "tool_result") {
      setLiveSteps((s) => s.map((x) => (x.call.id && x.call.id === e.tool_call_id ? { ...x, result: e.text } : x)));
    }
  }

  function resetLive() {
    setLiveSteps([]);
    setLiveReply("");
    setStopping(false);
  }

  async function stop() {
    const id = busy ? liveThread : current;
    if (!id) return;
    setStopping(true);
    try {
      await api(`/threads/${encodeURIComponent(id)}/stop`, { method: "POST" });
    } catch (e) {
      setStopping(false);
      setError((e as Error).message);
    }
  }

  async function answer(id: string, value: Record<string, unknown>): Promise<TurnResult> {
    setBusy(true);
    resetLive();
    setLiveThread(id);
    try {
      return await streamTurn(`/approvals/${encodeURIComponent(id)}`, { interrupt_id: pending?.id ?? null, value }, onEvent);
    } catch (e) {
      // it may have resumed before the error: show where it got to
      resetLive();
      loadThread(id).catch(() => undefined);
      throw e;
    } finally {
      setBusy(false);
    }
  }

  async function afterTurn(id: string, r: TurnResult & { stopped?: boolean }) {
    setWarnings(r.stopped ? ["Stopped. What was done before the stop is saved.", ...r.warnings] : r.warnings);
    await loadThread(id).catch(() => undefined);
    resetLive();
    loadThreads();
    onChanged();
  }

  async function send() {
    const text = draft.trim();
    if (!text || busy) return;
    setBusy(true);
    setError(null);
    resetLive();
    let id = current;
    try {
      if (!id) {
        id = (await api<{ id: string }>("/threads", { method: "POST" })).id;
        fresh.current = id;
        shown.current = id;
        setCurrent(id);
      }
      setLiveThread(id);
      setMessages((m) => [...m, { role: "user", text }]);
      setDraft("");
      const r = await streamTurn(`/threads/${encodeURIComponent(id)}/messages`, { text }, onEvent);
      await afterTurn(id, r);
    } catch (e) {
      setError((e as Error).message);
      if (id) loadThread(id).catch(() => undefined);
      resetLive();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="chat">
      <aside className="threads">
        <button className="primary wide" onClick={() => setCurrent(null)}>
          New chat
        </button>
        {threads.map((t) => (
          <button
            key={t.id}
            className={t.id === current ? "thread active" : "thread"}
            onClick={() => setCurrent(t.id)}
            title={t.id}
          >
            {t.pending && <span className="dot" />}
            {t.title}
          </button>
        ))}
      </aside>
      <section className="conversation">
        <div className="messages">
          {!current && messages.length === 0 && (
            <div className="empty">Ask Fathom anything, or tell it what to file away.</div>
          )}
          {toItems(messages).map((item, i) =>
            item.kind === "steps" ? (
              <details key={i} className="steps">
                <summary>
                  {item.steps.length} step{item.steps.length > 1 ? "s" : ""}:{" "}
                  {item.steps.map((s) => stepLabel(s.call)).join(", ")}
                </summary>
                {item.steps.map((s, j) => (
                  <div key={j} className="step">
                    <code>{s.call.name}</code>
                    <pre className="args">{JSON.stringify(s.call.args, null, 2)}</pre>
                    {s.result !== undefined && <pre className="result">{s.result}</pre>}
                  </div>
                ))}
              </details>
            ) : (
              <div key={i} className={`bubble ${item.kind}`}>
                {item.kind === "reply" ? (
                  <Markdown
                    text={item.text}
                    onWikiLink={(t) => onOpenPage(t)}
                  />
                ) : (
                  item.text
                )}
              </div>
            ),
          )}
          {busy && liveThread === current && liveSteps.length > 0 && (
            <details className="steps live" open>
              <summary>
                {liveSteps.length} step{liveSteps.length > 1 ? "s" : ""} so far
              </summary>
              {liveSteps.map((s, j) => (
                <div key={j} className="step" style={{ marginLeft: 16 + 16 * s.depth }}>
                  <code>{s.call.name}</code> <span className="muted">{stepTarget(s.call)}</span>
                  {s.result === undefined ? <span className="spinner" aria-label="running" /> : <span className="tick">✓</span>}
                </div>
              ))}
            </details>
          )}
          {busy && liveThread === current && liveReply && (
            <div className="bubble reply live">
              <Markdown text={liveReply} onWikiLink={(t) => onOpenPage(t)} />
            </div>
          )}
          {((busy && liveThread === current) || running) && (
            <div className="muted thinking">
              {stopping ? "Stopping after this step…" : "Fathom is working…"}
            </div>
          )}
          {busy && liveThread !== current && <div className="muted thinking">Fathom is working in another chat…</div>}
          {pending && current && (
            <div className="card waiting">
              <div className="card-title">Waiting for you</div>
              <InterruptSummary intr={pending} />
              <AnswerForm
                key={pending.id ?? ""}
                intr={pending}
                submit={(value) => answer(current, value)}
                onDone={(r) => afterTurn(current, r)}
              />
            </div>
          )}
          {warnings.map((w, i) => (
            <div key={i} className="warning">
              ! {w}
            </div>
          ))}
          {error && <div className="error">{error}</div>}
          <div ref={end} />
        </div>
        <form
          className="composer"
          onSubmit={(e) => {
            e.preventDefault();
            send();
          }}
        >
          <textarea
            value={draft}
            rows={3}
            disabled={busy || running || !!pending}
            placeholder={pending ? "Answer the item above first" : "Message Fathom (Enter to send, Shift+Enter for a new line)"}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                send();
              }
            }}
          />
          {busy || running ? (
            <button type="button" className="stop" onClick={stop} disabled={stopping}>
              {stopping ? "Stopping…" : "Stop"}
            </button>
          ) : (
            <button className="primary" disabled={!!pending || !draft.trim()}>
              Send
            </button>
          )}
        </form>
      </section>
    </div>
  );
}

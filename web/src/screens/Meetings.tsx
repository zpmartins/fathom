import { useCallback, useEffect, useRef, useState } from "react";
import { api, type MeetingCapture, type MeetingLine, type TurnResult } from "../api";
import { lower, useNames } from "../naming";

type Transcript = { name: string; text: string };

export function Meetings({
  initialMeeting = null,
  onOpenPage,
  onOpenThread,
  onChanged,
}: {
  initialMeeting?: string | null;
  onOpenPage: (path: string) => void;
  onOpenThread: (id: string) => void;
  onChanged: () => void;
}) {
  const names = useNames();
  const [list, setList] = useState<MeetingCapture[]>([]);
  const [current, setCurrent] = useState<MeetingCapture | null>(null);
  const [creating, setCreating] = useState(false);
  const [title, setTitle] = useState("");
  const [people, setPeople] = useState("");
  const [line, setLine] = useState("");
  const [transcript, setTranscript] = useState<Transcript | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<TurnResult | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  const input = useRef<HTMLInputElement>(null);
  // Lines still on their way to the server: End waits for them.
  const sending = useRef<Promise<unknown>>(Promise.resolve());
  // The meeting on screen now, for replies that arrive after a switch.
  const shownId = useRef<string | null>(null);
  shownId.current = current?.id ?? null;
  const end = useRef<HTMLDivElement>(null);

  const loadList = useCallback(async () => {
    try {
      const l = (await api<{ meetings: MeetingCapture[] }>("/meetings")).meetings;
      setList(l);
      return l;
    } catch (e) {
      setError((e as Error).message);
      return [];
    }
  }, []);

  const open = useCallback(async (id: string) => {
    setError(null);
    setResult(null);
    setTranscript(null);
    setWarnings([]);
    setLine("");
    setCreating(false);
    try {
      setCurrent(await api<MeetingCapture>(`/meetings/${encodeURIComponent(id)}`));
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    loadList().then((l) => {
      if (initialMeeting) open(initialMeeting);
      else if (l.length) open(l[0].id);
      else setCreating(true);
    });
  }, [loadList, open, initialMeeting]);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
    if (current?.status === "open") input.current?.focus();
  }, [current]);

  const start = async () => {
    if (!title.trim()) return;
    setBusy("start");
    setError(null);
    try {
      const m = await api<MeetingCapture>("/meetings", {
        method: "POST",
        body: {
          title,
          attendees: people
            .split(",")
            .map((p) => p.trim())
            .filter(Boolean),
        },
      });
      setTitle("");
      setPeople("");
      setCreating(false);
      setCurrent(m);
      setResult(null);
      loadList();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const add = async () => {
    const text = line.trim();
    if (!text || !current) return;
    const id = current.id;
    setLine("");
    const request = api<MeetingLine>(`/meetings/${encodeURIComponent(id)}/comments`, {
      method: "POST",
      body: { text },
    });
    sending.current = sending.current.then(() => request.catch(() => undefined));
    try {
      const l = await request;
      setCurrent((c) => (c?.id === id ? { ...c, lines: [...(c.lines ?? []), l], count: c.count + 1 } : c));
    } catch (e) {
      if (shownId.current === id) setLine((now) => now || text);
      setError((e as Error).message);
    }
  };

  const finish = async () => {
    if (!current) return;
    const id = current.id;
    setBusy("end");
    setError(null);
    try {
      await sending.current;
      const m = await api<MeetingCapture & { warnings: string[] }>(`/meetings/${encodeURIComponent(id)}/end`, {
        method: "POST",
        body: transcript ? { transcript } : {},
      });
      setCurrent((c) => (c?.id === id ? m : c));
      setWarnings(m.warnings ?? []);
      setTranscript(null);
    } catch (e) {
      setError((e as Error).message);
      // it may have ended even so: show what the server has
      api<MeetingCapture>(`/meetings/${encodeURIComponent(id)}`)
        .then((m) => setCurrent((c) => (c?.id === id ? m : c)))
        .catch(() => undefined);
    } finally {
      setBusy(null);
      loadList();
    }
  };

  const review = async () => {
    if (!current) return;
    const id = current.id;
    setBusy("review");
    setError(null);
    try {
      const r = await api<TurnResult>(`/meetings/${encodeURIComponent(id)}/review`, { method: "POST" });
      onChanged();
      const m = await api<MeetingCapture>(`/meetings/${encodeURIComponent(id)}`);
      if (shownId.current === id) {
        setCurrent(m);
        setResult(r);
      }
      loadList();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const pickTranscript = (file: File | undefined) => {
    if (!file) return setTranscript(null);
    file.text().then((text) => setTranscript({ name: file.name, text }));
  };

  const openList = list.filter((m) => m.status === "open");
  const ended = list.filter((m) => m.status === "sealed");

  return (
    <div className="meetings">
      <aside className="threads">
        <button className="primary wide" onClick={() => { setCreating(true); setCurrent(null); setResult(null); }}>
          New {lower(names.meeting)}
        </button>
        {openList.length > 0 && <h4>In progress</h4>}
        {openList.map((m) => (
          <button key={m.id} className={current?.id === m.id ? "thread active" : "thread"} onClick={() => open(m.id)}>
            <span className="dot live" />
            {m.title}
          </button>
        ))}
        {ended.length > 0 && <h4>Ended</h4>}
        {ended.map((m) => (
          <button key={m.id} className={current?.id === m.id ? "thread active" : "thread"} onClick={() => open(m.id)} title={m.page ? "Notes written" : "Notes not written yet"}>
            {!m.page && <span className="dot" />}
            {m.title} <span className="muted">{m.date}</span>
          </button>
        ))}
      </aside>
      <section className="capture">
        {error && <div className="error">{error}</div>}
        {creating && (
          <div className="page narrow">
            <h2>New {lower(names.meeting)}</h2>
            <p className="muted">
              Type short comments while the {lower(names.meeting)} runs. No model runs while you type.
              When it ends, Fathom writes the notes and asks you about anything missing.
            </p>
            <form
              className="newform"
              onSubmit={(e) => {
                e.preventDefault();
                start();
              }}
            >
              <label className="field">
                <span>Title</span>
                <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Atlas steering" autoFocus />
              </label>
              <label className="field">
                <span>Attendees</span>
                <input value={people} onChange={(e) => setPeople(e.target.value)} placeholder="Ana Costa, Rui Lopes" />
                <small>Separate names with commas.</small>
              </label>
              <div className="row">
                <button className="primary" type="submit" disabled={!title.trim() || busy !== null}>
                  Start
                </button>
              </div>
            </form>
          </div>
        )}
        {!creating && !current && <div className="empty">Pick from the {lower(names.meetings)} or start a new one.</div>}
        {!creating && current && (
          <>
            <header className="capture-head">
              <div>
                <h2>{current.title}</h2>
                <div className="muted">
                  {current.date} · {current.started}
                  {current.ended && `–${current.ended}`}
                  {current.status === "open" ? (
                    <span className="pill live">Live</span>
                  ) : (
                    <span className="pill done">Ended</span>
                  )}
                </div>
                {current.attendees.length > 0 && (
                  <div className="chips attendees">
                    {current.attendees.map((a, i) => (
                      <span key={`${i}-${a}`} className="chip">
                        {a}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </header>
            <div className="lines">
              {(current.lines ?? []).length === 0 && (
                <div className="empty">{current.status === "open" ? "Type your first comment below." : "No comments were typed."}</div>
              )}
              {(current.lines ?? []).map((l, i) => (
                <div key={i} className="line">
                  <span className="mono muted">{l.time}</span>
                  <span>{l.text}</span>
                </div>
              ))}
              <div ref={end} />
            </div>
            {current.status === "open" ? (
              <div className="capture-foot">
                <form
                  className="composer-row"
                  onSubmit={(e) => {
                    e.preventDefault();
                    add();
                  }}
                >
                  <input
                    ref={input}
                    value={line}
                    onChange={(e) => setLine(e.target.value)}
                    placeholder="Decision, action, who said what… Enter adds it with the time."
                    aria-label="Comment"
                  />
                  <button type="submit" disabled={!line.trim()}>
                    Add
                  </button>
                </form>
                <div className="row">
                  <label className="filepick">
                    <input type="file" accept=".vtt,.txt" onChange={(e) => pickTranscript(e.target.files?.[0])} />
                    {transcript ? `Transcript: ${transcript.name}` : "Attach a transcript (.vtt or .txt)"}
                  </label>
                  <span className="spacer" />
                  <button className="primary" onClick={finish} disabled={busy !== null}>
                    {busy === "end" ? "Ending…" : `End ${lower(names.meeting)}`}
                  </button>
                </div>
              </div>
            ) : (
              <div className="capture-foot">
                {warnings.map((w, i) => (
                  <div key={`w${i}`} className="warning">
                    {w}
                  </div>
                ))}
                {current.transcript && <div className="muted">Transcript: {current.transcript}</div>}
                {result?.interrupt && (
                  <div className="notice">Fathom has questions about these notes. Answer them to finish.</div>
                )}
                {result && !result.interrupt && result.reply && <div className="notice">{result.reply}</div>}
                {result?.warnings.map((w, i) => (
                  <div key={i} className="warning">
                    {w}
                  </div>
                ))}
                <div className="row">
                  {current.page && (
                    <button onClick={() => onOpenPage(current.page!)}>Open the notes</button>
                  )}
                  {(result || current.page) && (
                    <button onClick={() => onOpenThread(current.thread_id)}>
                      {result?.interrupt ? "Answer the questions" : "Open the conversation"}
                    </button>
                  )}
                  <span className="spacer" />
                  <button className="primary" onClick={review} disabled={busy !== null}>
                    {busy === "review" ? "Writing the notes…" : current.page ? "Update the notes" : "Write the notes"}
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </section>
    </div>
  );
}

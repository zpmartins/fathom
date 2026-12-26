import { useCallback, useEffect, useState } from "react";
import { api, type Interrupt, type MeetingCapture, type TodayData, type TodayEvent, type TurnResult } from "../api";
import { Markdown } from "../components/Markdown";
import { PrepPanel } from "../components/PrepPanel";
import { meetingSoon } from "../notify";
import { lower, useNames } from "../naming";

// The page to start the day from: today's calendar (with "start notes" for each
// meeting), what is due, what waits for you, meetings still to finish, and the
// daily brief. Nothing here calls a model except "Refresh calendar".

function nowHHMM(): string {
  const d = new Date();
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

function when(e: TodayEvent): string {
  if (!e.start) return "All day";
  return e.end ? `${e.start}–${e.end}` : e.start;
}

// Minutes from "HH:MM" now to "HH:MM" start (negative once it has started).
function minutesUntil(start: string, now: string): number {
  const m = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
  return m(start) - m(now);
}

function longDate(iso: string): string {
  const d = new Date(`${iso}T12:00:00`);
  return d.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
}

export function Today({
  pending,
  onOpenPage,
  onOpenMeeting,
  onOpenThread,
  onOpenWaiting,
  onOpenTasks,
  onOpenWaitingOn,
  onChanged,
}: {
  pending: Interrupt[];
  onOpenPage: (path: string) => void;
  onOpenMeeting: (id: string) => void;
  onOpenThread: (id: string) => void;
  onOpenWaiting: () => void;
  onOpenTasks: () => void;
  onOpenWaitingOn?: () => void;
  onChanged: () => void;
}) {
  const names = useNames();
  const [data, setData] = useState<TodayData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [showBrief, setShowBrief] = useState(false);
  const [clock, setClock] = useState(nowHHMM());
  const [prepOpen, setPrepOpen] = useState<Record<string, boolean>>({});

  const load = useCallback(async () => {
    try {
      setData(await api<TodayData>("/today"));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    load();
    const t = window.setInterval(() => setClock(nowHHMM()), 30_000);
    return () => window.clearInterval(t);
  }, [load]);

  const refresh = async () => {
    setBusy("refresh");
    setNotice(null);
    try {
      const r = await api<TurnResult & { updated: boolean }>("/today/agenda", { method: "POST" });
      if (r.interrupt) {
        setNotice(`Reading the calendar needs your answer: see ${names.waiting}.`);
        onChanged();
      } else if (r.warnings.length) {
        setNotice(r.warnings.join(" "));
      }
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const startNotes = async (e: TodayEvent) => {
    setBusy(`start:${e.id}`);
    setError(null);
    try {
      const m = await api<MeetingCapture>("/meetings", {
        method: "POST",
        body: { title: e.title, attendees: e.attendees, event_id: e.id },
      });
      onOpenMeeting(m.id);
    } catch (err) {
      setError((err as Error).message);
      setBusy(null);
    }
  };

  const fileNotes = async () => {
    setBusy("file");
    setNotice(null);
    try {
      const r = await api<TurnResult>("/capture/file", { method: "POST" });
      if (r.interrupt) {
        setNotice(`Filing the notes waits for your answer: see ${names.waiting}.`);
        onChanged();
      } else if (r.reply) setNotice(r.reply);
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const tick = async (id: string) => {
    setBusy(`tick:${id}`);
    try {
      const r = await api<{ warnings: string[] }>(`/actions/${id}`, { method: "POST", body: { done: true } });
      if (r.warnings.length) setNotice(r.warnings.join(" "));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  // A browser notification (when they are on) as a meeting comes close.
  const soonId = (() => {
    if (!data?.agenda || data.prep_minutes === null) return null;
    const e = data.agenda.events.find(
      (ev) => ev.start && minutesUntil(ev.start, clock) >= 0 && minutesUntil(ev.start, clock) <= data.prep_minutes!,
    );
    return e ? e.id : null;
  })();
  useEffect(() => {
    if (!soonId || !data) return;
    const e = data.agenda!.events.find((ev) => ev.id === soonId)!;
    meetingSoon(`${data.date}:${e.id}`, e.start, minutesUntil(e.start, clock));
  }, [soonId]);

  if (error && !data) return <div className="page error">{error}</div>;
  if (!data) return <div className="page muted">Loading…</div>;

  const events = data.agenda?.events ?? [];
  const overdue = data.due.filter((d) => d.overdue);
  const dueToday = data.due.filter((d) => !d.overdue);
  const nextIdx = events.findIndex((e) => e.start && (e.end || e.start) > clock);
  const next = nextIdx >= 0 ? events[nextIdx] : null;
  const soon =
    next && data.prep_minutes !== null && minutesUntil(next.start, clock) >= 0 && minutesUntil(next.start, clock) <= data.prep_minutes
      ? next
      : null;
  const approvals = pending.filter((p) => p.kind === "approval").length;
  const questions = pending.length - approvals;
  const replies = data?.drafts ?? 0;

  return (
    <div className="page today">
      <div className="section-head">
        <h2>{longDate(data.date)}</h2>
        <span className="muted">
          {events.length} {events.length === 1 ? lower(names.meeting) : lower(names.meetings)}
          {" · "}
          {data.due.length} {lower(names.tasks)} due
          {pending.length > 0 && <> · {pending.length} {lower(names.waiting)}</>}
        </span>
      </div>
      {error && <div className="error">{error}</div>}
      {notice && <div className="warning">{notice}</div>}

      <div className="today-grid">
        <section className="card today-agenda">
          <div className="card-title">
            <span>Calendar</span>
            <span className="spacer" />
            {data.agenda && (
              <span className="muted small" title={data.agenda.fetched_at}>
                {data.agenda.source === "demo" ? "sample events" : `as of ${data.agenda.fetched_at.slice(11, 16)}`}
              </span>
            )}
            <button onClick={refresh} disabled={busy !== null} title="Read today's events from your calendar (one agent turn)">
              {busy === "refresh" ? "Reading…" : "Refresh"}
            </button>
          </div>
          {!data.agenda && (
            <div className="muted">
              No calendar for today yet. Refresh reads it through your calendar MCP server; the daily brief also
              refreshes it each morning.
            </div>
          )}
          {data.agenda && events.length === 0 && <div className="muted">No events today.</div>}
          <ul className="agenda">
            {events.map((e, i) => {
              const past = !!e.start && (e.end || e.start) <= clock;
              const showPrep = prepOpen[e.id] ?? soon?.id === e.id;
              return (
                <li key={e.id} className={`${past ? "past" : ""} ${i === nextIdx ? "next" : ""}`}>
                  <div className="agenda-time">{when(e)}</div>
                  <div className="agenda-body">
                    <div className="agenda-title">
                      {e.title}
                      {i === nextIdx && (
                        <span className="pill">
                          {soon?.id === e.id ? `in ${minutesUntil(e.start, clock)} min` : "next"}
                        </span>
                      )}
                    </div>
                    <div className="todo-meta">
                      {e.people.map((p) =>
                        p.page ? (
                          <button key={p.name} className="srclink" onClick={() => onOpenPage(`wiki/people/${p.page}.md`)}>
                            {p.name}
                          </button>
                        ) : (
                          <span key={p.name}>{p.name}</span>
                        ),
                      )}
                      {e.location && <span>📍 {e.location}</span>}
                    </div>
                  </div>
                  <div className="row-actions">
                    <button
                      aria-expanded={showPrep}
                      onClick={() => setPrepOpen((o) => ({ ...o, [e.id]: !showPrep }))}
                      title="Who is coming, their open to-dos, the last meetings with them"
                    >
                      Prep
                    </button>
                    {e.join_url && (
                      <a className="button" href={e.join_url} target="_blank" rel="noreferrer noopener">
                        Join
                      </a>
                    )}
                    {e.capture ? (
                      e.capture.page ? (
                        <button onClick={() => onOpenPage(e.capture!.page!)}>Notes</button>
                      ) : (
                        <button onClick={() => onOpenMeeting(e.capture!.id)}>
                          {e.capture.status === "open" ? "Continue notes" : "Finish notes"}
                        </button>
                      )
                    ) : (
                      <button
                        className={i === nextIdx ? "primary" : ""}
                        disabled={busy !== null}
                        onClick={() => startNotes(e)}
                      >
                        {busy === `start:${e.id}` ? "Starting…" : "Start notes"}
                      </button>
                    )}
                  </div>
                  {showPrep && <PrepPanel eventId={e.id} onOpenPage={onOpenPage} />}
                </li>
              );
            })}
          </ul>
        </section>

        <div className="today-side">
          <section className={pending.length || replies ? "card waiting" : "card"}>
            <div className="card-title">
              <span>{names.waiting}</span>
              <span className="spacer" />
              {(pending.length > 0 || replies > 0) && <button onClick={onOpenWaiting}>Open</button>}
            </div>
            {pending.length === 0 && replies === 0 ? (
              <div className="muted">Nothing waits for you.</div>
            ) : (
              <div>
                {approvals > 0 && <div>{approvals} approval{approvals === 1 ? "" : "s"}</div>}
                {questions > 0 && <div>{questions} question{questions === 1 ? "" : "s"} or note{questions === 1 ? "" : "s"}</div>}
                {replies > 0 && <div>{replies} drafted repl{replies === 1 ? "y" : "ies"} to review</div>}
              </div>
            )}
          </section>

          {data.waiting_on && (
            <section className="card">
              <div className="card-title">
                <span>Waiting on others</span>
                <span className="spacer" />
                {onOpenWaitingOn && <button onClick={onOpenWaitingOn}>{data.waiting_on.me_set ? "Open" : "Set up"}</button>}
              </div>
              {!data.waiting_on.me_set ? (
                <div className="muted small">Say who you are, and the to-dos others owe you show here.</div>
              ) : data.waiting_on.items === 0 ? (
                <div className="muted">Nobody owes you anything open.</div>
              ) : (
                <>
                  <div>
                    {data.waiting_on.items} from {data.waiting_on.people}{" "}
                    {data.waiting_on.people === 1 ? "person" : "people"}
                    {data.waiting_on.overdue > 0 && <span className="danger"> · {data.waiting_on.overdue} overdue</span>}
                  </div>
                  <ul className="plain">
                    {data.waiting_on.top.map((t) => (
                      <li key={t.owner} className="small">
                        {t.page ? (
                          <button className="srclink" onClick={() => onOpenPage(t.page!)}>
                            {t.owner}
                          </button>
                        ) : (
                          t.owner
                        )}{" "}
                        <span className="muted">{t.count}</span>
                        {t.overdue > 0 && <span className="danger"> · {t.overdue} overdue</span>}
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </section>
          )}

          {data.inbox_notes.length > 0 && (
            <section className="card">
              <div className="card-title">
                <span>Notes to file</span>
                <span className="spacer" />
                <button
                  disabled={busy !== null}
                  onClick={fileNotes}
                  title="Fathom adds each note to the page it is about (one agent turn)"
                >
                  {busy === "file" ? "Filing…" : "File them"}
                </button>
              </div>
              <ul className="plain">
                {data.inbox_notes.slice(0, 5).map((n, i) => (
                  <li key={i} className="small">
                    {n}
                  </li>
                ))}
              </ul>
              {data.inbox_notes.length > 5 && <div className="muted small">and {data.inbox_notes.length - 5} more</div>}
            </section>
          )}

          <section className="card">
            <div className="card-title">
              <span>Meetings to finish</span>
            </div>
            {data.to_finish.length === 0 ? (
              <div className="muted">All meeting notes are written.</div>
            ) : (
              <ul className="plain">
                {data.to_finish.map((m) => (
                  <li key={m.id}>
                    <button className="linkish" onClick={() => onOpenMeeting(m.id)}>
                      {m.title}
                    </button>{" "}
                    <span className="muted small">
                      {m.date} · {m.status === "open" ? "still open" : "notes to write"}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>

      <section className="today-due">
        <div className="section-head">
          <h3>Due</h3>
          <button className="srclink" onClick={onOpenTasks}>
            All {lower(names.tasks)}
          </button>
        </div>
        {data.due.length === 0 && <div className="muted">Nothing due today or overdue.</div>}
        {[
          ["Overdue", overdue],
          ["Due today", dueToday],
        ].map(([label, items]) =>
          (items as TodayData["due"]).length ? (
            <section key={label as string} className="bucket">
              <h4>
                {label as string} <span className="muted">{(items as TodayData["due"]).length}</span>
              </h4>
              <ul className="todo">
                {(items as TodayData["due"]).map((d) => (
                  <li key={d.id}>
                    <input
                      type="checkbox"
                      checked={false}
                      disabled={busy !== null || d.flags.includes("duplicate id")}
                      onChange={() => tick(d.id)}
                      aria-label={`Done: ${d.text}`}
                    />
                    <div className="todo-body">
                      <div className="todo-text">
                        {d.priority && (
                          <span className={`prio ${d.priority}`} title={`${d.priority} priority`}>
                            {{ high: "⏫", medium: "🔼", low: "🔽" }[d.priority]}{" "}
                          </span>
                        )}
                        {d.text}
                        {d.recur && <span className="muted small" title="Ticking it adds the next one"> 🔁</span>}
                      </div>
                      <div className="todo-meta">
                        {d.owner && <span>👤 {d.owner}</span>}
                        {d.due && <span className={d.overdue ? "danger" : ""}>📅 {d.due}</span>}
                        <button className="srclink" onClick={() => onOpenPage(d.path)} title={d.path}>
                          from {d.path.split("/").pop()!.replace(/\.md$/, "")}
                        </button>
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          ) : null,
        )}
      </section>

      <section className="card">
        <div className="card-title">
          <span>Daily brief</span>
          <span className="spacer" />
          {data.brief && (
            <>
              <button onClick={() => setShowBrief((s) => !s)}>{showBrief ? "Hide" : "Show"}</button>
              <button onClick={() => onOpenThread(data.brief!.thread_id)}>Open in {names.chat}</button>
            </>
          )}
        </div>
        {!data.brief && <div className="muted">The daily brief has not run today.</div>}
        {data.brief?.waiting && <div className="warning">The brief waits for your answer.</div>}
        {data.brief && showBrief && data.brief.text && <Markdown text={data.brief.text} onWikiLink={onOpenPage} />}
      </section>
    </div>
  );
}

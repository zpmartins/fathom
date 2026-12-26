import { useEffect, useState } from "react";
import { api, type MeetingPrep } from "../api";
import { lower, useNames } from "../naming";

// What to know before a meeting, read from the vault (no model call): the
// community it is a meeting of (when its title names one), who is coming, the
// open to-dos they own, the last meetings with them and the goals involved.
export function PrepPanel({ eventId, onOpenPage }: { eventId: string; onOpenPage: (path: string) => void }) {
  const names = useNames();
  const [prep, setPrep] = useState<MeetingPrep | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api<MeetingPrep>(`/today/prep/${encodeURIComponent(eventId)}`)
      .then((p) => live && setPrep(p))
      .catch((e) => live && setError((e as Error).message));
    return () => {
      live = false;
    };
  }, [eventId]);

  if (error) return <div className="prep error small">{error}</div>;
  if (!prep) return <div className="prep muted small">Gathering prep…</div>;

  const link = (path: string, label: string) => (
    <button className="srclink" onClick={() => onOpenPage(path)} title={path}>
      {label}
    </button>
  );

  const c = prep.community;
  return (
    <div className="prep" aria-label="Meeting prep">
      {c && (
        <div className="prep-block prep-community">
          <h5>
            {names.community} · {link(c.page, c.title)}
          </h5>
          {c.purpose && <div className="small">{c.purpose}</div>}
          <div className="muted small">
            {c.cadence && <>{names.cadence}: {c.cadence} · </>}
            {names.last_met}:{" "}
            {c.last_met ? (c.last_meeting ? link(c.last_meeting, c.last_met) : c.last_met) : "no notes yet"}
          </div>
          {c.open_todos.length > 0 && (
            <ul className="plain">
              {c.open_todos.map((t) => (
                <li key={t.id} className="small">
                  {t.text} {t.owner && <span className="muted">👤 {t.owner}</span>}
                  {t.due && <span className={t.overdue ? "danger" : "muted"}> 📅 {t.due}</span>}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <div className="prep-block">
        <h5>Who</h5>
        {prep.people.length === 0 && <div className="muted small">No attendees listed.</div>}
        <ul className="plain">
          {prep.people.map((p) => (
            <li key={p.name} className="small">
              {p.page ? link(p.page, p.name) : p.name}
              {(p.role || p.org) && <span className="muted"> · {[p.role, p.org].filter(Boolean).join(", ")}</span>}
            </li>
          ))}
        </ul>
      </div>
      <div className="prep-block">
        <h5>Their open {lower(names.tasks)}</h5>
        {prep.todos.length === 0 && <div className="muted small">None.</div>}
        <ul className="plain">
          {prep.todos.map((t) => (
            <li key={t.id} className="small">
              {t.text} <span className="muted">👤 {t.owner}</span>
              {t.due && <span className={t.overdue ? "danger" : "muted"}> 📅 {t.due}</span>}
            </li>
          ))}
        </ul>
      </div>
      <div className="prep-block">
        <h5>Last met</h5>
        {prep.meetings.length === 0 && <div className="muted small">No earlier notes with them.</div>}
        <ul className="plain">
          {prep.meetings.map((m) => (
            <li key={m.page} className="small">
              <span className="muted">{m.date}</span> {link(m.page, m.title)}
              {m.summary && <div className="muted">{m.summary}</div>}
            </li>
          ))}
        </ul>
      </div>
      {prep.goals.length > 0 && (
        <div className="prep-block">
          <h5>{names.initiatives}</h5>
          <ul className="plain">
            {prep.goals.map((g) => (
              <li key={g.stem} className="small">
                {link(g.page, g.title)}
                {g.status && <span className={`pill ${g.status}`}>{g.status}</span>}
                {g.reason && <div className="muted">{g.reason}</div>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

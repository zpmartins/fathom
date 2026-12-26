import { useEffect, useState } from "react";
import { api } from "../api";
import { lower, useNames, type Names } from "../naming";

type Task = { id: string; text: string; owner: string | null; due: string | null; path: string };
type Page = { path: string; title: string; section: string; changes: number };
export type DigestData = {
  start: string;
  end: string;
  days: number;
  commits: number;
  by_kind: Record<string, number>;
  tasks: { done: Task[]; new: Task[]; overdue: Task[]; due_soon: Task[]; open: number };
  statuses: { path: string; title: string; kind: string; before: string | null; after: string }[];
  pages: { new: Page[]; updated: Page[]; removed: string[] };
  meetings: Page[];
};

const SHOWN = 8;
const day = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });
// Dates as the server writes them (YYYY-MM-DD), from local date parts: never
// toISOString, which is UTC and can be a day off.
const ymd = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const shift = (iso: string, n: number) => {
  const d = new Date(`${iso}T12:00:00`);
  d.setDate(d.getDate() + n);
  return ymd(d);
};
// The vault's folder and status words, in the chosen naming style.
const sectionLabel = (n: Names, section: string) =>
  lower(({ initiatives: n.initiatives, platforms: n.platforms, people: n.people, meetings: n.meetings } as Record<string, string>)[section] ?? section);
const kindLabel = (n: Names, kind: string) =>
  lower(({ initiative: n.initiative, platform: n.platform } as Record<string, string>)[kind] ?? kind);
const statusLabel = (n: Names, s: string | null) => (s ? (n.status as Record<string, string>)[s] ?? s : "none");

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

function Tasks({ title, items, onOpenPage, tone }: { title: string; items: Task[]; onOpenPage: (p: string) => void; tone?: string }) {
  const [all, setAll] = useState(false);
  if (!items.length) return null;
  return (
    <div className="digest-block">
      <h4>
        {title} <span className={`pill ${tone ?? ""}`}>{items.length}</span>
      </h4>
      <ul className="plain">
        {(all ? items : items.slice(0, SHOWN)).map((t) => (
          <li key={t.id}>
            {t.text}
            <span className="muted">
              {t.owner ? ` · ${t.owner}` : ""}
              {t.due ? ` · due ${day(t.due)}` : ""} ·{" "}
            </span>
            <button className="linkish" onClick={() => onOpenPage(t.path)}>
              {t.path.split("/").pop()?.replace(/\.md$/, "")}
            </button>
          </li>
        ))}
      </ul>
      {items.length > SHOWN && !all && (
        <button className="linkish" onClick={() => setAll(true)}>
          Show all {items.length}
        </button>
      )}
    </div>
  );
}

// "What changed" for a week: tasks done, new, overdue and due soon, status
// changes, meetings and pages, from the vault's history (no model is called).
export function Digest({ onOpenPage }: { onOpenPage: (path: string) => void }) {
  const names = useNames();
  const [end, setEnd] = useState<string | null>(null);
  const [data, setData] = useState<DigestData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let current = true; // a slower answer for a week no longer shown is dropped
    setSaved(null);
    setSaveError(null);
    api<DigestData>(`/digest${end ? `?end=${end}` : ""}`)
      .then((d) => {
        if (!current) return;
        setData(d);
        setError(null);
      })
      .catch((e) => current && setError((e as Error).message));
    return () => {
      current = false;
    };
  }, [end]);

  async function save() {
    if (!data) return;
    setBusy(true);
    setSaveError(null);
    try {
      const r = await api<{ path: string; commit: string | null }>("/digest", { method: "POST", body: { end: data.end, days: data.days } });
      setSaved(r.path);
    } catch (e) {
      setSaveError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (error) return <div className="error">{error}</div>;
  if (!data) return <div className="muted">Loading…</div>;
  const today = ymd(new Date());
  const isLatest = !end || data.end >= today;
  const k = data.by_kind;
  const by = [
    k.fathom ? `${k.fathom} by Fathom` : "",
    k.owner ? plural(k.owner, "owner edit") : "",
    k.import ? plural(k.import, "import") : "",
    k.undo ? plural(k.undo, "undo") : "",
  ].filter(Boolean);
  const newPages = data.pages.new.filter((p) => p.section !== "meetings");
  return (
    <div className="digest">
      <div className="row">
        <button onClick={() => setEnd(shift(data.end, -7))} aria-label="Previous week">
          ←
        </button>
        <strong>
          {day(data.start)} – {day(data.end)}
        </strong>
        <button onClick={() => setEnd(isLatest ? null : shift(data.end, 7))} disabled={isLatest} aria-label="Next week">
          →
        </button>
        <span className="muted">
          {plural(data.commits, "change")}
          {by.length ? ` (${by.join(", ")})` : ""} · {data.tasks.open} {lower(names.tasks)} open
        </span>
        <span className="spacer" />
        {saved ? (
          <button className="linkish" onClick={() => onOpenPage(saved)}>
            Saved: {saved}
          </button>
        ) : (
          <button onClick={save} disabled={busy} title="Save as a wiki page under wiki/digests/, in its own commit">
            Save as a page
          </button>
        )}
      </div>
      {saveError && <div className="error">{saveError}</div>}
      {data.commits === 0 && <p className="muted">Nothing changed in the vault in this period.</p>}
      <div className="digest-grid">
        <Tasks title="Done" items={data.tasks.done} onOpenPage={onOpenPage} tone="done" />
        <Tasks title="Overdue" items={data.tasks.overdue} onOpenPage={onOpenPage} tone="error" />
        <Tasks title="Due in the next 7 days" items={data.tasks.due_soon} onOpenPage={onOpenPage} tone="waiting" />
        <Tasks title="New" items={data.tasks.new} onOpenPage={onOpenPage} />
        {data.statuses.length > 0 && (
          <div className="digest-block">
            <h4>Status changes</h4>
            <ul className="plain">
              {data.statuses.map((s) => (
                <li key={s.path}>
                  <button className="linkish" onClick={() => onOpenPage(s.path)}>
                    {s.title}
                  </button>{" "}
                  <span className="muted">{kindLabel(names, s.kind)}</span>{" "}
                  <span className={`pill ${s.before ?? ""}`}>{statusLabel(names, s.before)}</span> →{" "}
                  <span className={`pill ${s.after}`}>{statusLabel(names, s.after)}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
        {data.meetings.length > 0 && (
          <div className="digest-block">
            <h4>Meetings</h4>
            <ul className="plain">
              {data.meetings.map((m) => (
                <li key={m.path}>
                  <button className="linkish" onClick={() => onOpenPage(m.path)}>
                    {m.title}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {(newPages.length > 0 || data.pages.updated.length > 0) && (
          <div className="digest-block">
            <h4>Pages</h4>
            <ul className="plain">
              {newPages.slice(0, SHOWN).map((p) => (
                <li key={p.path}>
                  <span className="pill done">new</span>{" "}
                  <button className="linkish" onClick={() => onOpenPage(p.path)}>
                    {p.title}
                  </button>{" "}
                  <span className="muted">{sectionLabel(names, p.section)}</span>
                </li>
              ))}
              {data.pages.updated.slice(0, SHOWN).map((p) => (
                <li key={p.path}>
                  <button className="linkish" onClick={() => onOpenPage(p.path)}>
                    {p.title}
                  </button>{" "}
                  <span className="muted">
                    {sectionLabel(names, p.section)} · {plural(p.changes, "change")}
                  </span>
                </li>
              ))}
            </ul>
            {(newPages.length > SHOWN || data.pages.updated.length > SHOWN) && (
              <div className="muted">
                {[
                  newPages.length > SHOWN ? `${newPages.length - SHOWN} more new` : "",
                  data.pages.updated.length > SHOWN ? `${data.pages.updated.length - SHOWN} more updated` : "",
                ]
                  .filter(Boolean)
                  .join(", ")}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

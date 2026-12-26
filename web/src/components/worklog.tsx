// Pieces of the worklog (F-021) shared by its screen, the quick capture box and
// the person, initiative and platform pages.

import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Logged, type WorklogData, type WorklogEntry, type WorklogFilter, type WorklogKind, type WorklogPart } from "../api";
import { lower, type Names } from "../naming";

export function fmtMinutes(m: number): string {
  const h = Math.floor(m / 60);
  const r = m % 60;
  return h ? `${h}h${r ? ` ${r}m` : ""}` : `${r}m`;
}

export function kindLabel(kind: WorklogKind, n: Names): string {
  return {
    note: "Written",
    edit: "Edited",
    chat: n.chat,
    capture: "Captured",
    task: n.task,
    meeting: n.meeting,
    file: "File",
    import: "Import",
    undo: "Undo",
    approval: "Approval",
    other: "Fathom",
  }[kind];
}

export function pageKind(type: string | undefined, n: Names): string {
  if (type === "person") return "person";
  if (type === "initiative") return lower(n.initiative);
  if (type === "platform") return lower(n.platform);
  if (type === "community") return lower(n.community);
  return type ?? "page";
}

// An entry's text, its [[links]] as buttons that open the page.
export function EntryText({ parts, onOpenPage }: { parts: WorklogPart[]; onOpenPage: (path: string) => void }) {
  return (
    <>
      {parts.map((p, i) =>
        p.path ? (
          <button key={i} className={`wl-link ${p.type ?? ""}`} onClick={() => onOpenPage(p.path!)}>
            {p.text}
          </button>
        ) : (
          <span key={i}>{p.text}</span>
        ),
      )}
    </>
  );
}

export function filterQuery(f: WorklogFilter): string {
  return (["person", "initiative", "platform", "community"] as const)
    .filter((k) => f[k])
    .map((k) => `&${k}=${encodeURIComponent(f[k]!)}`)
    .join("");
}

const DAY_FMT = new Intl.DateTimeFormat(undefined, { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
export function dayLabel(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return DAY_FMT.format(new Date(Date.UTC(y, m - 1, d)));
}

// What a typed line will be logged as, while it is typed (nothing is saved).
export function usePreview(text: string, enabled = true): Logged | null {
  const [preview, setPreview] = useState<Logged | null>(null);
  useEffect(() => {
    if (!enabled || !text.trim()) {
      setPreview(null);
      return;
    }
    let stale = false;
    const t = window.setTimeout(() => {
      api<Logged>("/worklog/preview", { method: "POST", body: { text } })
        .then((p) => !stale && setPreview(p))
        .catch(() => !stale && setPreview(null));
    }, 350);
    return () => {
      stale = true;
      window.clearTimeout(t);
    };
  }, [text, enabled]);
  return preview;
}

export function PreviewLine({ p, n, saved }: { p: Logged; n: Names; saved?: boolean }) {
  return (
    <div className="wl-preview small">
      <span className="muted">
        {saved ? "Logged for" : "For"} {dayLabel(p.day)}
        {p.time && ` ${p.time}`}
        {p.minutes ? ` · ${fmtMinutes(p.minutes)}` : ""}
      </span>
      {p.linked.map((l) => (
        <span key={l.path} className={`wl-chip ${l.type}`} title={pageKind(l.type, n)}>
          {l.title}
        </span>
      ))}
      {p.unknown.map((u) => (
        <span key={`${u.kind}:${u.name}`} className="wl-unknown" title="No page by this name yet; kept as text">
          {u.name}? <span className="muted">no {pageKind(u.kind, n)} page</span>
        </span>
      ))}
    </div>
  );
}

// The box that writes a line in the worklog.
export function LogComposer({ n, onLogged, placeholder }: { n: Names; onLogged: (l: Logged) => void; placeholder?: string }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [last, setLast] = useState<Logged | null>(null);
  const preview = usePreview(text);
  const input = useRef<HTMLInputElement>(null);

  const save = async () => {
    if (!text.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      const l = await api<Logged>("/worklog", { method: "POST", body: { text } });
      setText("");
      setLast(l);
      onLogged(l);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      input.current?.focus();
    }
  };

  return (
    <div className="card wl-composer">
      <div className="row wl-composer-row">
        <input
          ref={input}
          aria-label="What did you work on?"
          placeholder={placeholder ?? "Checked the rollout with Ana of the project billing for 45m"}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.nativeEvent.isComposing) {
              e.preventDefault();
              save();
            }
          }}
        />
        <button className="primary" disabled={busy || !text.trim()} onClick={save}>
          {busy ? "Saving…" : "Log"}
        </button>
      </div>
      {preview && text.trim() ? (
        <PreviewLine p={preview} n={n} />
      ) : last ? (
        <PreviewLine p={last} n={n} saved />
      ) : (
        <div className="small muted wl-preview">
          Names of people, {lower(n.platforms)}, {lower(n.initiatives)} and{" "}
          {lower(n.communities)} become links (“with Ana in the {lower(n.community)} Architecture”). “yesterday”, “on monday”, “at 14:30” and “for 45m” set the day, time and time spent.
        </div>
      )}
      {error && <div className="error">{error}</div>}
    </div>
  );
}

// The last weeks of the worklog on a person's, initiative's, platform's or
// community's page.
export function WorklogCard({
  filter,
  title,
  n,
  onOpenPage,
  onOpenWorklog,
  days = 30,
  max = 8,
}: {
  filter: WorklogFilter;
  title: string;
  n: Names;
  onOpenPage: (path: string) => void;
  onOpenWorklog?: (f: WorklogFilter) => void;
  days?: number;
  max?: number;
}) {
  const [data, setData] = useState<WorklogData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const key = filterQuery(filter);

  const load = useCallback(async () => {
    try {
      setData(await api<WorklogData>(`/worklog?days=${days}${key}`));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [days, key]);

  useEffect(() => {
    setData(null);
    void load();
  }, [load]);

  const entries: WorklogEntry[] = data ? [...data.entries].reverse() : [];
  const minutes = entries.reduce((s, e) => s + (e.minutes ?? 0), 0);
  return (
    <section className="card wl-card">
      <div className="card-title">
        <h3>{n.worklog}</h3>
        <span className="muted small">
          last {days} days{data && ` · ${entries.length} ${entries.length === 1 ? "entry" : "entries"}`}
          {minutes > 0 && ` · ${fmtMinutes(minutes)} logged`}
        </span>
        <span className="spacer" />
        {onOpenWorklog && <button onClick={() => onOpenWorklog(filter)}>Open {lower(n.worklog)}</button>}
      </div>
      {error && <div className="error">{error}</div>}
      {data && entries.length === 0 && <div className="muted small">Nothing logged about {title} in the last {days} days.</div>}
      <ul className="plain wl-mini">
        {entries.slice(0, max).map((e, i) => (
          <li key={`${e.at}-${i}`} className={e.kind === "note" ? "written" : ""}>
            <span className="muted small wl-mini-when">
              {dayLabel(e.day)}
              {e.time && ` ${e.time}`}
            </span>
            <span>
              <EntryText parts={e.parts} onOpenPage={onOpenPage} />
              {e.minutes ? <span className="muted small"> · {fmtMinutes(e.minutes)}</span> : null}
            </span>
          </li>
        ))}
      </ul>
      {entries.length > max && onOpenWorklog && (
        <button className="linkish small" onClick={() => onOpenWorklog(filter)}>
          {entries.length - max} more…
        </button>
      )}
    </section>
  );
}

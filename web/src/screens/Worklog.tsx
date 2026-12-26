// The worklog (F-021): a day or a week of what the owner worked on. The lines
// they write ("checked the rollout with Ana of the project billing") and what
// they did in Fathom (pages edited, chats, captures, to-dos, meetings, files,
// approvals), filterable by person, platform and initiative.

import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type WorklogData, type WorklogEntry, type WorklogFilter, type WorklogPages } from "../api";
import { lower, useNames } from "../naming";
import { EntryText, LogComposer, dayLabel, filterQuery, fmtMinutes, kindLabel } from "../components/worklog";

type Span = "day" | "week";
type Show = "all" | "written" | "activity";

function shift(iso: string, days: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const t = new Date(Date.UTC(y, m - 1, d + days));
  return t.toISOString().slice(0, 10);
}

function monday(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  const wd = (new Date(Date.UTC(y, m - 1, d)).getUTCDay() + 6) % 7; // Monday 0
  return shift(iso, -wd);
}

function localToday(): string {
  const t = new Date();
  return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(t.getDate()).padStart(2, "0")}`;
}

const LONG_FMT = new Intl.DateTimeFormat(undefined, { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" });
function longDay(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return LONG_FMT.format(new Date(Date.UTC(y, m - 1, d)));
}

export function Worklog({
  initialFilter,
  onOpenPage,
  onOpenThread,
}: {
  initialFilter?: WorklogFilter;
  onOpenPage: (path: string) => void;
  onOpenThread: (id: string) => void;
}) {
  const names = useNames();
  const [span, setSpan] = useState<Span>("week");
  const [day, setDay] = useState(localToday);
  const [filter, setFilter] = useState<WorklogFilter>(initialFilter ?? {});
  const [show, setShow] = useState<Show>("all");
  const [data, setData] = useState<WorklogData | null>(null);
  const [pages, setPages] = useState<WorklogPages | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);

  const start = span === "week" ? monday(day) : day;
  const end = span === "week" ? shift(start, 6) : day;

  const load = useCallback(async () => {
    try {
      setData(await api<WorklogData>(`/worklog?start=${start}&end=${end}&show=${show}${filterQuery(filter)}`));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [start, end, show, filter]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    api<WorklogPages>("/worklog/pages")
      .then(setPages)
      .catch(() => setPages({ people: [], initiatives: [], platforms: [], communities: [] }));
  }, []);

  const byDay = useMemo(() => {
    const out = new Map<string, WorklogEntry[]>();
    for (const e of data?.entries ?? []) {
      if (!out.has(e.day)) out.set(e.day, []);
      out.get(e.day)!.push(e);
    }
    return out;
  }, [data]);

  const total = data?.entries.length ?? 0;
  const minutes = data?.days.reduce((s, d) => s + d.minutes, 0) ?? 0;
  const maxCount = Math.max(1, ...(data?.days.map((d) => d.entries) ?? [1]));
  const today = data?.today ?? localToday();
  const filtered = !!(filter.person || filter.initiative || filter.platform || filter.community);

  const remove = async (e: WorklogEntry) => {
    if (!e.id) return;
    try {
      await api(`/worklog/${e.day}/${e.id}`, { method: "DELETE" });
      setRemoving(null);
      void load();
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const pick = (key: keyof WorklogFilter, value: string) => setFilter((f) => ({ ...f, [key]: value || undefined }));

  return (
    <div className="page worklog">
      <div className="section-head">
        <h2>{names.worklog}</h2>
        <span className="muted">
          {total} {total === 1 ? "entry" : "entries"}
          {minutes > 0 && <> · {fmtMinutes(minutes)} logged</>}
        </span>
      </div>

      <LogComposer n={names} onLogged={(l) => {
        // show the day the line went to
        if (l.day < start || l.day > end) setDay(l.day);
        else void load();
      }} />

      <div className="row toolbar wl-toolbar">
        <div className="seg-control">
          <button className={span === "day" ? "on" : ""} onClick={() => setSpan("day")}>
            Day
          </button>
          <button className={span === "week" ? "on" : ""} onClick={() => setSpan("week")}>
            Week
          </button>
        </div>
        <button aria-label={`Previous ${span}`} onClick={() => setDay((d) => shift(d, span === "week" ? -7 : -1))}>
          ‹
        </button>
        <button disabled={start <= today && today <= end} onClick={() => setDay(localToday())}>
          {span === "week" ? "This week" : "Today"}
        </button>
        <button aria-label={`Next ${span}`} disabled={end >= today} onClick={() => setDay((d) => shift(d, span === "week" ? 7 : 1))}>
          ›
        </button>
        <strong className="wl-range">{span === "week" ? `${dayLabel(start)} – ${dayLabel(end)}` : longDay(day)}</strong>
      </div>
      <div className="row toolbar wl-filters">
        <select aria-label="Person" value={filter.person ?? ""} onChange={(e) => pick("person", e.target.value)}>
          <option value="">Anyone</option>
          {pages?.people.map((p) => (
            <option key={p.stem} value={p.stem}>
              {p.title}
            </option>
          ))}
        </select>
        <select aria-label={names.platform} value={filter.platform ?? ""} onChange={(e) => pick("platform", e.target.value)}>
          <option value="">Any {lower(names.platform)}</option>
          {pages?.platforms.map((p) => (
            <option key={p.stem} value={p.stem}>
              {p.title}
            </option>
          ))}
        </select>
        <select aria-label={names.initiative} value={filter.initiative ?? ""} onChange={(e) => pick("initiative", e.target.value)}>
          <option value="">Any {lower(names.initiative)}</option>
          {pages?.initiatives.map((p) => (
            <option key={p.stem} value={p.stem}>
              {p.title}
            </option>
          ))}
        </select>
        {(pages?.communities?.length ?? 0) > 0 && (
          <select aria-label={names.community} value={filter.community ?? ""} onChange={(e) => pick("community", e.target.value)}>
            <option value="">Any {lower(names.community)}</option>
            {pages?.communities?.map((p) => (
              <option key={p.stem} value={p.stem}>
                {p.title}
              </option>
            ))}
          </select>
        )}
        {filtered && <button onClick={() => setFilter({})}>Clear</button>}
        <span className="spacer" />
        <div className="seg-control">
          {(["all", "written", "activity"] as const).map((s) => (
            <button key={s} className={show === s ? "on" : ""} onClick={() => setShow(s)}>
              {s === "all" ? "Everything" : s === "written" ? "My lines" : "Fathom activity"}
            </button>
          ))}
        </div>
      </div>

      {error && <div className="error">{error}</div>}

      {span === "week" && data && (
        <div className="wl-week" role="list" aria-label="The week">
          {data.days.map((d) => (
            <button
              key={d.day}
              role="listitem"
              className={`wl-daycell${d.day === today ? " today" : ""}${d.day > today ? " future" : ""}`}
              disabled={d.day > today}
              onClick={() => {
                setDay(d.day);
                setSpan("day");
              }}
              title={`Open ${longDay(d.day)}`}
            >
              <span className="wl-daycell-name">{dayLabel(d.day)}</span>
              <span className="wl-daycell-bar">
                <span style={{ height: `${(d.entries / maxCount) * 100}%` }} />
              </span>
              <span className="wl-daycell-n">{d.entries || "–"}</span>
              <span className="muted small">{d.minutes ? fmtMinutes(d.minutes) : " "}</span>
            </button>
          ))}
        </div>
      )}

      {data && total === 0 && (
        <div className="empty">
          {filtered ? "Nothing logged about this in this " + span + "." : `Nothing logged this ${span} yet.`}
        </div>
      )}

      {[...byDay.entries()].map(([d, entries]) => {
        const mins = entries.reduce((s, e) => s + (e.minutes ?? 0), 0);
        return (
          <section key={d} className="wl-day">
            {span === "week" && (
              <h3 className="wl-day-head">
                {longDay(d)}
                <span className="muted small">
                  {" "}
                  {entries.length} {entries.length === 1 ? "entry" : "entries"}
                  {mins > 0 && ` · ${fmtMinutes(mins)} logged`}
                </span>
              </h3>
            )}
            <ol className="wl-timeline">
              {entries.map((e, i) => (
                <li key={`${e.at}-${i}`} className={`wl-entry k-${e.kind}`}>
                  <span className="wl-time">{e.time ?? ""}</span>
                  <span className="wl-mark" aria-hidden="true" />
                  <div className="wl-body">
                    <div className="wl-text">
                      <EntryText parts={e.parts} onOpenPage={onOpenPage} />
                    </div>
                    <div className="wl-meta small">
                      <span className={`wl-kind k-${e.kind}`}>{kindLabel(e.kind, names)}</span>
                      {e.minutes ? <span> · {fmtMinutes(e.minutes)}</span> : null}
                      {e.thread && (
                        <>
                          {" · "}
                          <button className="srclink" onClick={() => onOpenThread(e.thread!)}>
                            open chat
                          </button>
                        </>
                      )}
                      {e.kind === "note" && e.path && (
                        <>
                          {" · "}
                          <button className="srclink" onClick={() => onOpenPage(e.path!)}>
                            day page
                          </button>
                        </>
                      )}
                      {e.kind === "note" && e.id && (
                        <>
                          {" · "}
                          {removing === e.id ? (
                            <>
                              <button className="srclink danger" onClick={() => remove(e)}>
                                remove it
                              </button>{" "}
                              <button className="srclink" onClick={() => setRemoving(null)}>
                                keep
                              </button>
                            </>
                          ) : (
                            <button className="srclink" onClick={() => setRemoving(e.id)}>
                              remove
                            </button>
                          )}
                        </>
                      )}
                    </div>
                  </div>
                </li>
              ))}
            </ol>
          </section>
        );
      })}
    </div>
  );
}

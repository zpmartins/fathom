import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type PersonDetail, type PersonSummary } from "../api";
import { lower, useNames } from "../naming";
import type { WorklogFilter } from "../api";
import { WorklogCard } from "../components/worklog";
import { OneOnOne } from "../components/OneOnOne";

// Everyone with a page under wiki/people/: who they are, where they are
// involved, their open to-dos, the meetings they were in and who they work with.

function initials(name: string): string {
  const parts = name.split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

// How someone is tied to this person, as "Works with" lists it.
const KIND_LABEL: Record<string, string> = {
  works_with: "works with",
  reports_to: "their manager",
  direct_report: "reports to them",
  org: "organisation",
  met_at: "met at",
  links: "linked",
};

export function People({
  onOpenPage,
  onShowInGraph,
  onOpenWorklog,
}: {
  onOpenPage: (path: string) => void;
  onShowInGraph: (id: string) => void;
  onOpenWorklog?: (f: WorklogFilter) => void;
}) {
  const names = useNames();
  const [people, setPeople] = useState<PersonSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [org, setOrg] = useState("");
  const [chosen, setChosen] = useState<string | null>(null);
  const [detail, setDetail] = useState<PersonDetail | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [often, setOften] = useState<Record<string, number>>({});
  const [onlyOften, setOnlyOften] = useState(false);
  const [prep, setPrep] = useState<string | null>(null); // a 1:1 asked for by hand

  useEffect(() => {
    api<{ people: PersonSummary[] }>("/people")
      .then((r) => {
        setPeople(r.people);
        setChosen((c) => c ?? r.people[0]?.stem ?? null);
      })
      .catch((e) => setError((e as Error).message));
    api<{ people: { stem: string; meetings: number }[] }>("/one-on-ones")
      .then((r) => setOften(Object.fromEntries(r.people.map((p) => [p.stem, p.meetings]))))
      .catch(() => setOften({}));
  }, []);

  const latest = useRef(""); // only the person picked last may fill the detail
  const open = useCallback(async (stem: string) => {
    latest.current = stem;
    setDetailError(null);
    try {
      const d = await api<PersonDetail>(`/people/${encodeURIComponent(stem)}`);
      if (latest.current === stem) setDetail(d);
    } catch (e) {
      if (latest.current !== stem) return;
      setDetail(null);
      setDetailError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    if (chosen) open(chosen);
  }, [chosen, open]);

  const orgs = useMemo(
    () => [...new Set((people ?? []).map((p) => p.org?.title).filter((o): o is string => !!o))].sort(),
    [people],
  );

  if (error) return <div className="page error">{error}</div>;
  if (!people) return <div className="page muted">Loading…</div>;

  const q = query.trim().toLowerCase();
  const shown = people.filter(
    (p) =>
      (!org || p.org?.title === org) &&
      (!onlyOften || p.stem in often) &&
      (!q ||
        [p.title, p.role ?? "", p.org?.title ?? "", ...p.aliases, ...p.emails, ...p.tags]
          .join(" ")
          .toLowerCase()
          .includes(q)),
  );

  return (
    <div className="people-screen">
      <aside className="people-list">
        <div className="section-head">
          <h2>{names.people}</h2>
          <span className="muted">{people.length}</span>
        </div>
        <input
          className="filter"
          placeholder="Name, role, organisation…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          aria-label="Filter people"
        />
        {orgs.length > 1 && (
          <select value={org} onChange={(e) => setOrg(e.target.value)} aria-label="Organisation">
            <option value="">Every organisation</option>
            {orgs.map((o) => (
              <option key={o}>{o}</option>
            ))}
          </select>
        )}
        {Object.keys(often).length > 0 && (
          <label className="check small one-filter">
            <input type="checkbox" checked={onlyOften} onChange={(e) => setOnlyOften(e.target.checked)} />
            Only people I meet often (1:1)
          </label>
        )}
        {people.length === 0 && (
          <div className="empty small">
            No people yet. Pages in <code>wiki/people/</code> show here; Fathom adds them as it reads your notes and meetings.
          </div>
        )}
        <ul>
          {shown.map((p) => (
            <li key={p.stem}>
              <button className={chosen === p.stem ? "person-row on" : "person-row"} onClick={() => setChosen(p.stem)}>
                <span className="avatar" aria-hidden>
                  {initials(p.title)}
                </span>
                <span className="person-row-text">
                  <b>{p.title}</b>
                  <span className="muted small">{[p.role, p.org?.title].filter(Boolean).join(" · ") || " "}</span>
                </span>
                {p.stem in often && (
                  <span className="pill one-pill" title={`${often[p.stem]} ${lower(names.meetings)} together recently: open for a 1:1`}>
                    1:1
                  </span>
                )}
                {p.open_task_count > 0 && (
                  <span className="pill" title={`${p.open_task_count} open ${lower(names.tasks)}`}>
                    {p.open_task_count}
                  </span>
                )}
              </button>
            </li>
          ))}
        </ul>
      </aside>
      <section className="person-detail">
        {detailError && <div className="error">{detailError}</div>}
        {!detail && !detailError && <div className="muted">{chosen ? "Loading…" : "Pick someone."}</div>}
        {detail && (
          <>
            <div className="person-head">
              <span className="avatar big" aria-hidden>
                {initials(detail.title)}
              </span>
              <div>
                <h2>{detail.title}</h2>
                <div className="muted">
                  {detail.role}
                  {detail.role && detail.org && " · "}
                  {detail.org &&
                    (detail.org.path ? (
                      <button className="linkish" onClick={() => onOpenPage(detail.org!.path!)}>
                        {detail.org.title}
                      </button>
                    ) : (
                      detail.org.title
                    ))}
                </div>
                {(detail.emails.length > 0 || detail.aliases.length > 0) && (
                  <div className="small person-contact">
                    {detail.emails.map((e) => (
                      <a key={e} href={`mailto:${e}`}>
                        {e}
                      </a>
                    ))}
                    {detail.aliases.length > 0 && <span className="muted">also: {detail.aliases.join(", ")}</span>}
                  </div>
                )}
              </div>
              <span className="spacer" />
              <button onClick={() => onOpenPage(detail.path)}>Open page</button>
              {detail.id && (
                <button onClick={() => onShowInGraph(detail.id!)}>Show in {lower(names.graph)}</button>
              )}
            </div>

            {detail.stem in often || prep === detail.stem ? (
              <OneOnOne stem={detail.stem} onOpenPage={onOpenPage} />
            ) : (
              <div className="one-ask">
                <button onClick={() => setPrep(detail.stem)}>Prepare a 1:1</button>
              </div>
            )}

            <div className="person-grid">
              <div className="card">
                <h4>{names.platforms}</h4>
                {detail.platforms.length === 0 && <div className="muted small">No {lower(names.team)} yet.</div>}
                <ul className="plain">
                  {detail.platforms.map((p) => (
                    <li key={p.stem}>
                      <button className="linkish" onClick={() => onOpenPage(p.path)}>
                        {p.title}
                      </button>
                      {p.role && <span className="muted"> · {p.role}</span>}
                    </li>
                  ))}
                </ul>
                <h4>{names.initiatives}</h4>
                {detail.initiatives.length === 0 && <div className="muted small">Not a contact on any.</div>}
                <ul className="plain">
                  {detail.initiatives.map((i, n) => (
                    <li key={`${i.stem}-${n}`}>
                      <button className="linkish" onClick={() => onOpenPage(i.path)}>
                        {i.title}
                      </button>
                      <span className="muted"> · for {i.platform_title}</span>
                    </li>
                  ))}
                </ul>
                {(detail.communities?.length ?? 0) > 0 && (
                  <>
                    <h4>{names.communities}</h4>
                    <ul className="plain">
                      {detail.communities!.map((c) => (
                        <li key={c.stem}>
                          <button className="linkish" onClick={() => onOpenPage(c.path)}>
                            {c.title}
                          </button>
                          {c.role && <span className="muted"> · {c.role}</span>}
                        </li>
                      ))}
                    </ul>
                  </>
                )}
              </div>

              <div className="card">
                <h4>
                  Open {lower(names.tasks)} <span className="muted">{detail.tasks.length}</span>
                </h4>
                {detail.tasks.length === 0 && <div className="muted small">Nothing open.</div>}
                <ul className="plain">
                  {detail.tasks.map((t) => (
                    <li key={`${t.path}:${t.id}`}>
                      {t.text}
                      <span className="muted small">
                        {" "}
                        {t.due && <>📅 {t.due} · </>}
                        <button className="srclink" onClick={() => onOpenPage(t.path)}>
                          source
                        </button>
                      </span>
                    </li>
                  ))}
                </ul>
              </div>

              <div className="card">
                <h4>
                  {names.meetings} <span className="muted">{detail.meeting_count}</span>
                </h4>
                {detail.meetings.length === 0 && <div className="muted small">No meeting notes name them yet.</div>}
                <ul className="plain">
                  {detail.meetings.map((m) => (
                    <li key={m.id ?? m.title}>
                      <span className="muted small">{m.date ?? "undated"} </span>
                      {m.path ? (
                        <button className="linkish" onClick={() => onOpenPage(m.path!)}>
                          {m.title}
                        </button>
                      ) : (
                        m.title
                      )}
                    </li>
                  ))}
                </ul>
              </div>

              <div className="card">
                <h4>Works with</h4>
                {detail.related.length === 0 && <div className="muted small">No one linked yet.</div>}
                <ul className="plain">
                  {detail.related.map((r) => (
                    <li key={`${r.id}-${r.kind}`}>
                      {r.path ? (
                        <button className="linkish" onClick={() => onOpenPage(r.path!)}>
                          {r.title}
                        </button>
                      ) : (
                        r.title
                      )}
                      <span className="muted small"> · {KIND_LABEL[r.kind] ?? r.kind.replace(/_/g, " ")}</span>
                    </li>
                  ))}
                </ul>
                {detail.mentioned_in.length > 0 && (
                  <>
                    <h4>Mentioned in</h4>
                    <ul className="plain">
                      {detail.mentioned_in.map((r) => (
                        <li key={r.id ?? r.title}>
                          {r.path ? (
                            <button className="linkish" onClick={() => onOpenPage(r.path!)}>
                              {r.title}
                            </button>
                          ) : (
                            r.title
                          )}
                        </li>
                      ))}
                    </ul>
                  </>
                )}
              </div>
            </div>
            <WorklogCard
              filter={{ person: detail.stem }}
              title={detail.title}
              n={names}
              onOpenPage={onOpenPage}
              onOpenWorklog={onOpenWorklog}
            />
          </>
        )}
      </section>
    </div>
  );
}

import { useEffect, useState } from "react";
import { api } from "../api";
import { lower, useNames } from "../naming";

export type OneItem = { id: string; text: string; due: string | null; overdue: boolean; path: string };
export type OneOnOneView = {
  stem: string;
  title: string;
  path: string;
  knows_me: boolean;
  theirs: OneItem[];
  mine: OneItem[];
  meetings: { stem: string; title: string; date: string; summary: string }[];
  questions: { text: string; meeting: string; date: string }[];
  agenda: string[];
  own_points: string[];
  markdown: string;
};

const plain = (t: string) => t.replace(/\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]/g, (_m, a, b) => b ?? a);

function Items({ items, empty, onOpenPage }: { items: OneItem[]; empty: string; onOpenPage: (p: string) => void }) {
  if (items.length === 0) return <div className="muted small">{empty}</div>;
  return (
    <ul className="plain">
      {items.map((i) => (
        <li key={`${i.path}:${i.id}`}>
          {plain(i.text)}{" "}
          <span className="muted small">
            {i.due && <span className={i.overdue ? "late" : ""}>📅 {i.due} · </span>}
            <button className="srclink" onClick={() => onOpenPage(i.path)}>
              source
            </button>
          </span>
        </li>
      ))}
    </ul>
  );
}

// Before a 1:1: what they owe you, what you owe them, last time, and an agenda.
export function OneOnOne({ stem, onOpenPage }: { stem: string; onOpenPage: (p: string) => void }) {
  const [view, setView] = useState<OneOnOneView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const names = useNames();

  useEffect(() => {
    setView(null);
    setError(null);
    setCopied(false);
    let active = true;
    api<OneOnOneView>(`/people/${encodeURIComponent(stem)}/one-on-one`)
      .then((v) => active && setView(v))
      .catch((e) => active && setError((e as Error).message));
    return () => {
      active = false;
    };
  }, [stem]);

  if (error) return <div className="error small">{error}</div>;
  if (!view) return <div className="muted small">Loading the 1:1…</div>;
  const first = view.title.split(/\s+/)[0] || view.title;

  async function copy() {
    try {
      await navigator.clipboard.writeText(view!.markdown);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  return (
    <section className="card one-on-one" aria-label={`1:1 with ${view.title}`}>
      <div className="section-head">
        <h3>1:1 with {first}</h3>
        <span className="spacer" />
        <button onClick={copy} title="Copy the agenda and both lists as Markdown, to paste into a meeting page or a chat">
          {copied ? "Copied" : "Copy as Markdown"}
        </button>
      </div>
      <h4>Agenda</h4>
      {view.agenda.length === 0 ? (
        <div className="muted small">
          Nothing yet. Add your own points under <code>## Next 1:1</code> on {first}'s page.
        </div>
      ) : (
        <ol className="one-agenda">
          {view.agenda.map((a, i) => (
            <li key={i} className={i < view.own_points.length ? "own" : ""}>
              {a}
            </li>
          ))}
        </ol>
      )}
      <div className="grid-2">
        <div>
          <h4>
            {first} owes you <span className="muted">{view.theirs.length}</span>
          </h4>
          <Items items={view.theirs} empty="Nothing open." onOpenPage={onOpenPage} />
        </div>
        <div>
          <h4>
            You owe {first} <span className="muted">{view.knows_me ? view.mine.length : ""}</span>
          </h4>
          {view.knows_me ? (
            <Items items={view.mine} empty="Nothing open." onOpenPage={onOpenPage} />
          ) : (
            <div className="muted small">
              Add <code>me: [Your Name]</code> to config.yaml (Settings → Setup check) to see your side.
            </div>
          )}
        </div>
      </div>
      {view.meetings.length > 0 && (
        <>
          <h4>Last time</h4>
          <ul className="plain one-last">
            {view.meetings.map((m) => (
              <li key={m.stem}>
                <span className="muted small">{m.date} </span>
                <button className="linkish" onClick={() => onOpenPage(`wiki/meetings/${m.stem}.md`)}>
                  {m.title}
                </button>
                {m.summary && <div className="muted small">{m.summary}</div>}
              </li>
            ))}
          </ul>
        </>
      )}
      <p className="muted small">Built from {lower(names.meetings)}, {lower(names.tasks)} and {first}'s page. Nothing is sent.</p>
    </section>
  );
}

import { useEffect, useState } from "react";
import { api } from "../api";
import { useNames, type Names } from "../naming";
import { LineChart, Tile } from "./charts";
import { GardenNow } from "./Gardener";

// Wiki health (F-024): how well the compiled wiki is kept, measured without a
// model, with its trend by week and the last evaluation run (`fathom eval`).

type Measure = { key: string; label: string; good: number; total: number; percent: number | null };
type Point = { date: string; score: number | null } & Record<string, number | null | string>;
type EvalSummary = {
  started: string;
  passed: number;
  total: number;
  by_category: { category: string; passed: number; total: number }[];
  failed: { id: string; category: string; question: string }[];
};
type Claim = { id: string; page: string; text: string; as_of: string | null };
type Fact = { kind: string; note: string; claim: Claim; other?: Claim };
export type HealthData = {
  date: string;
  score: number | null;
  pages: number;
  stale_days: number;
  measures: Measure[];
  by_folder: { folder: string; citing: number; total: number }[];
  uncited: string[];
  stale: { page: string; last: string }[];
  orphans: string[];
  not_in_index: string[];
  broken: { target: string; page: string }[];
  facts?: Fact[];
  more: Record<string, number>;
  history: Point[];
  eval: EvalSummary | null;
};

const SHOWN = 8;
// What a fact finding (F-025, `fathom claims --check`) means, in words.
const FACT_KINDS: Record<string, string> = {
  "no-source": "no source",
  "no-date": "no date",
  old: "old",
  "newer-source": "a newer source may change it",
  conflict: "may contradict another",
  "broken-supersede": "replaced by a missing fact",
  "duplicate-id": "id used twice",
};
const stemOf = (path: string) => path.split("/").pop()!.replace(/\.md$/, "");
const day = (iso: string) => new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });

// The vault folder of a subject page, in the chosen naming style.
const folderLabel = (n: Names, folder: string) =>
  (
    {
      initiatives: n.initiatives,
      platforms: n.platforms,
      communities: n.communities,
      people: n.people,
      meetings: n.meetings,
    } as Record<string, string>
  )[folder] ?? folder.charAt(0).toUpperCase() + folder.slice(1);

function tone(percent: number | null) {
  if (percent === null) return "";
  return percent >= 80 ? "good" : percent >= 50 ? "fair" : "poor";
}

function Meter({ m }: { m: Measure }) {
  const t = tone(m.percent);
  return (
    <div className="hmeter" aria-label={`${m.label}: ${m.percent ?? "no"}%`}>
      <div className="hmeter-head">
        <span>{m.label}</span>
        <b className={t}>{m.percent === null ? "–" : `${m.percent}%`}</b>
      </div>
      <div className="hmeter-track">
        <span className={`hmeter-fill ${t}`} style={{ width: `${m.percent ?? 0}%` }} />
      </div>
      <div className="muted small">
        {m.good} of {m.total}
      </div>
    </div>
  );
}

function List({
  title,
  items,
  more,
  onOpen,
}: {
  title: string;
  items: { key: string; label: string; target: string; note?: string }[];
  more: number;
  onOpen: (target: string) => void;
}) {
  const [all, setAll] = useState(false);
  if (!items.length) return null;
  return (
    <details className="hlist">
      <summary>
        {title} <span className="pill">{items.length + more}</span>
      </summary>
      <ul className="plain">
        {(all ? items : items.slice(0, SHOWN)).map((i) => (
          <li key={i.key}>
            <button className="linkish" onClick={() => onOpen(i.target)}>
              {i.label}
            </button>
            {i.note && <span className="muted"> · {i.note}</span>}
          </li>
        ))}
      </ul>
      {items.length > SHOWN && (
        <button className="linkish" onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${items.length}`}
        </button>
      )}
      {more > 0 && <div className="muted small">and {more} more (see fathom health)</div>}
    </details>
  );
}

export function WikiHealth({ onOpen }: { onOpen: (target: string) => void }) {
  const n = useNames();
  const [data, setData] = useState<HealthData | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api<HealthData>("/wiki-health?weeks=12")
      .then(setData)
      .catch((e) => setError((e as Error).message));
  }, []);
  if (error) return <div className="error">{error}</div>;
  if (!data) return <div className="muted">Measuring the wiki…</div>;
  const hist = data.history;
  const ev = data.eval;
  const items = (xs: string[]) => xs.map((s) => ({ key: s, label: s, target: s }));
  return (
    <div className="wiki-health">
      <h3>Wiki health</h3>
      <p className="muted">
        How well the wiki is kept, measured from the pages themselves (no model). {data.pages} pages on {day(data.date)}.
      </p>
      <GardenNow />
      <div className="tiles">
        <Tile label="Health score" value={data.score === null ? "–" : `${data.score}/100`} sub="mean of the measures" />
        <Tile
          label="Evaluation"
          value={ev ? `${ev.passed}/${ev.total}` : "–"}
          sub={ev ? `questions passed, ${day(ev.started)}` : "not run yet: fathom eval"}
        />
        <Tile label="Pages with no source" value={String(data.uncited.length + (data.more.uncited ?? 0))} />
        <Tile label="Broken links" value={String(data.broken.length + (data.more.broken ?? 0))} />
      </div>
      <div className="hmeters">
        {data.measures.map((m) => (
          <Meter key={m.key} m={m} />
        ))}
      </div>
      {hist.length > 1 && (
        <div className="card">
          <h4>Score by week</h4>
          <LineChart
            label="Wiki health score by week"
            dates={hist.map((p) => p.date)}
            series={[
              { name: "Score", color: "var(--viz-done)", values: hist.map((p) => p.score) },
              { name: "Cited", color: "var(--viz-scope)", values: hist.map((p) => p.citations as number | null) },
            ]}
            height={180}
            unit="%"
          />
        </div>
      )}
      {data.by_folder.length > 0 && (
        <div className="card">
          <h4>Pages that cite a source, by folder</h4>
          <table className="usage-table">
            <tbody>
              {data.by_folder.map((f) => (
                <tr key={f.folder}>
                  <td>{folderLabel(n, f.folder)}</td>
                  <td className="num">
                    {f.citing} of {f.total}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <List title="Pages with no source" items={items(data.uncited)} more={data.more.uncited ?? 0} onOpen={onOpen} />
      <List
        title={`Not updated in ${data.stale_days} days`}
        items={data.stale.map((s) => ({ key: s.page, label: s.page, target: s.page, note: `last ${day(s.last)}` }))}
        more={data.more.stale ?? 0}
        onOpen={onOpen}
      />
      <List title="Pages nothing links to" items={items(data.orphans)} more={data.more.orphans ?? 0} onOpen={onOpen} />
      <List title="Not in the index" items={items(data.not_in_index)} more={data.more.not_in_index ?? 0} onOpen={onOpen} />
      <List
        title="Broken links"
        items={data.broken.map((b) => ({ key: `${b.page}>${b.target}`, label: b.page, target: b.page, note: `links to “${b.target}”` }))}
        more={data.more.broken ?? 0}
        onOpen={onOpen}
      />
      <List
        title="Facts to check"
        items={(data.facts ?? []).map((f, i) => ({
          key: `${i}:${f.claim.page}:${f.claim.id}:${f.kind}`,
          label: `${stemOf(f.claim.page)}: ${f.claim.text}`,
          target: stemOf(f.claim.page),
          note: f.kind === "conflict" && f.other ? `may contradict “${f.other.text}” (${stemOf(f.other.page)})` : `${FACT_KINDS[f.kind] ?? f.kind}: ${f.note.replace(/\[\[([^\]|#]+)[^\]]*\]\]/g, "$1")}`,
        }))}
        more={data.more.facts ?? 0}
        onOpen={onOpen}
      />
      {ev && ev.failed.length > 0 && (
        <details className="hlist">
          <summary>
            Questions the last evaluation failed <span className="pill approval">{ev.failed.length}</span>
          </summary>
          <ul className="plain">
            {ev.failed.map((f) => (
              <li key={f.id}>
                {f.question} <span className="muted">· {f.category}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

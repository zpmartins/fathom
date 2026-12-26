// The Code card on a platform dashboard (F-027): what the bound repositories
// say against the wiki. Read from /api/code/analysis, which works the analysis
// out from the last `fathom code sync` and the wiki now; nothing is written.
import { useEffect, useState } from "react";
import { api } from "../api";
import { lower, type Names } from "../naming";
import { Tile } from "./charts";

type Hotspot = { file: string; module: string; commits: number; lines: number; score: number; authors: number };
type Knowledge = { module: string; commits: number; authors: number; bus_factor: number; top: string; share: number; risk: boolean };
type Trace = { key: string; commits: number; modules: string[]; first: string | null; last: string | null; pages: string[] };
type Shared = { ecosystem: string; name: string; specs: Record<string, string>; differs: boolean };

export type CodeReport = {
  repository: string;
  platform: string | null;
  sha: string;
  url: string | null;
  page: string;
  repo_page: string;
  module_pages: Record<string, string>;
  modules: number;
  hotspots: Hotspot[];
  knowledge: Knowledge[];
  untested: string[];
  tests: string[];
  dependencies: Shared[];
  dependency_count: number;
  history_days: number;
  functional: {
    corpus: string[];
    no_code: { key: string; pages: string[] }[];
    undocumented: { operation: string; file: string }[];
    documented: number;
    trace: Trace[];
    work_items: number;
    keyless_commits: number;
    commits: number;
    keyless_modules: string[];
  };
  drift: {
    technologies_missing: string[];
    unmapped: { repository: string; package: string; platform: string }[];
    cycles: string[][];
  };
};

type Row = { repository: string; platform: string | null; path: string; synced: string | null; report?: CodeReport; error?: string };

const label = (key: string) => key || "(root)";

function Bar({ value, max, title }: { value: number; max: number; title: string }) {
  const pct = max > 0 ? Math.max(3, Math.round((value / max) * 100)) : 0;
  return (
    <div className="pbar" title={title}>
      <div className="pbar-track">
        <span className="seg open" style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

function Repo({ row, n, onOpenPage }: { row: Row; n: Names; onOpenPage: (p: string) => void }) {
  const r = row.report;
  const dir = `wiki/code/${row.repository}`;
  const openModule = (key: string) => {
    const stem = r?.module_pages[key];
    if (stem) onOpenPage(`${dir}/${stem}.md`);
  };
  const Mod = ({ k }: { k: string }) =>
    r?.module_pages[k] ? (
      <button className="linkish" onClick={() => openModule(k)}>{label(k)}</button>
    ) : (
      <code>{label(k)}</code>
    );
  if (!r) {
    return (
      <div className="code-repo">
        <h4>{row.repository}</h4>
        <div className="muted small">{row.error ?? "Not read yet."}</div>
      </div>
    );
  }
  const f = r.functional;
  const d = r.drift;
  const risky = r.knowledge.filter((k) => k.risk);
  const ops = f.undocumented.length + f.documented;
  const codeModules = r.modules - r.tests.length;
  const driftCount = d.technologies_missing.length + d.unmapped.length + d.cycles.length;
  const maxScore = Math.max(1, ...r.hotspots.map((h) => h.score));
  return (
    <div className="code-repo">
      <div className="card-title">
        <h4>{r.repository}</h4>
        <span className="muted small">
          commit <code>{r.sha.slice(0, 12)}</code>
          {row.synced && ` · read ${row.synced.slice(0, 10)}`} · {r.modules} modules · last {r.history_days} days
        </span>
        <span className="spacer" />
        <button onClick={() => onOpenPage(`${dir}/${r.repo_page}.md`)}>Repository</button>
        <button onClick={() => onOpenPage(row.path)}>Open analysis</button>
      </div>
      <div className="tiles code-tiles">
        <Tile label="Asked for, no commit" value={f.no_code.length} sub={`work items named on the ${lower(n.platform)}`} />
        <Tile label="Commits with no work item" value={f.keyless_commits} sub={`of ${f.commits}`} />
        <Tile label="API operations undocumented" value={f.undocumented.length} sub={`of ${ops}`} />
        <Tile label="Single-person modules" value={risky.length} sub={`of ${r.knowledge.length} changed`} />
        <Tile label="Modules no test reaches" value={r.untested.length} sub={`of ${codeModules}`} />
        <Tile label="Drift findings" value={driftCount} sub={`${d.cycles.length} import cycles`} />
      </div>
      <div className="grid-2">
        <section>
          <h5>Hotspots</h5>
          <p className="muted small">Files changed twice or more, by changes times lines: where change keeps landing on a lot of code.</p>
          {r.hotspots.length === 0 && <div className="muted small">No file changed twice or more in the period.</div>}
          <div className="bars">
            {r.hotspots.slice(0, 6).map((h) => (
              <div className="bar-row" key={h.file}>
                <span className="bar-name">
                  <code className="code-file" title={h.file}>{h.file.split("/").slice(-2).join("/")}</code>
                  <span className="bar-meta">{h.commits} changes · {h.lines} lines · {h.authors} {h.authors === 1 ? "person" : "people"}</span>
                </span>
                <Bar value={h.score} max={maxScore} title={`${h.file}: ${h.commits} × ${h.lines}`} />
              </div>
            ))}
          </div>
        </section>
        <section>
          <h5>Knowledge risk</h5>
          <p className="muted small">Share of changes by the person who made the most.</p>
          {r.knowledge.length === 0 && <div className="muted small">No changes in the period.</div>}
          <div className="bars">
            {r.knowledge.slice(0, 6).map((k) => (
              <div className="bar-row" key={k.module}>
                <span className="bar-name">
                  <Mod k={k.module} />
                  <span className="bar-meta">
                    {k.top} · {k.commits} {k.commits === 1 ? "change" : "changes"} (bus factor {k.bus_factor})
                  </span>
                </span>
                <div className={`pbar ${k.risk ? "risk" : ""}`} title={`${Math.round(k.share * 100)}% by ${k.top}`}>
                  <div className="pbar-track">
                    <span className={`seg ${k.risk ? "overdue" : "done"}`} style={{ width: `${Math.round(k.share * 100)}%` }} />
                  </div>
                  <span className="pbar-end">{Math.round(k.share * 100)}%</span>
                </div>
              </div>
            ))}
          </div>
        </section>
      </div>
      <h5>Delivery trace</h5>
      {f.trace.length === 0 ? (
        <div className="muted small">No commit subject names a work item.</div>
      ) : (
        <table className="dtable">
          <thead>
            <tr><th>Work item</th><th>Changes</th><th>Last</th><th>Modules</th><th>Named in</th></tr>
          </thead>
          <tbody>
            {f.trace.slice(0, 8).map((t) => (
              <tr key={t.key}>
                <td><b>{t.key}</b></td>
                <td>{t.commits}</td>
                <td>{t.last ?? "–"}</td>
                <td>{t.modules.map((m, i) => <span key={m}>{i > 0 && ", "}<Mod k={m} /></span>)}</td>
                <td className="muted">{t.pages.slice(0, 3).join(", ") || "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="grid-2 code-lists">
        <section>
          <h5>Specification against implementation</h5>
          {f.no_code.length + f.undocumented.length + f.keyless_modules.length === 0 && <div className="muted small">Nothing to report.</div>}
          <ul className="plain small">
            {f.no_code.slice(0, 8).map((w) => (
              <li key={w.key}><b>{w.key}</b> is named in {w.pages.slice(0, 2).join(", ")} but no commit mentions it.</li>
            ))}
            {f.undocumented.slice(0, 8).map((u) => (
              <li key={u.operation}><code>{u.operation}</code> is in {u.file} but no page documents it.</li>
            ))}
            {f.keyless_modules.length > 0 && (
              <li>Changed only by commits with no work item: {f.keyless_modules.map((m, i) => <span key={m}>{i > 0 && ", "}<Mod k={m} /></span>)}</li>
            )}
          </ul>
        </section>
        <section>
          <h5>Architecture drift and tests</h5>
          <ul className="plain small">
            {d.technologies_missing.map((t) => (
              <li key={t}>{t} is listed on the {lower(n.platform)} page but not found in the code.</li>
            ))}
            {d.unmapped.map((u) => (
              <li key={u.repository}>Depends on <code>{u.package}</code> ({u.platform}), which the map does not connect.</li>
            ))}
            {d.cycles.map((c) => (
              <li key={c.join(">")}>Import cycle: {c.map(label).join(" → ")} → {label(c[0])}</li>
            ))}
            {r.untested.length > 0 && (
              <li>No test reaches: {r.untested.map((m, i) => <span key={m}>{i > 0 && ", "}<Mod k={m} /></span>)}</li>
            )}
            {driftCount === 0 && r.untested.length === 0 && <li className="muted">The code agrees with the {lower(n.platform)} page.</li>}
            {r.dependencies.filter((x) => x.differs).map((x) => (
              <li key={x.name}>{x.name} has different versions: {Object.entries(x.specs).map(([repo, s]) => `${repo} ${s || "any"}`).join("; ")}</li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}

export function CodeCard({ platform, n, onOpenPage }: { platform: string; n: Names; onOpenPage: (p: string) => void }) {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setRows(null);
    api<{ repos: Row[] }>(`/code/analysis?platform=${encodeURIComponent(platform)}`)
      .then((d) => live && (setRows(d.repos), setError(null)))
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [platform]);
  if (error) return <section className="card"><h3>Code</h3><div className="error">{error}</div></section>;
  if (!rows || rows.length === 0) return null; // no repository bound: no card
  return (
    <section className="card code-card">
      <div className="card-title">
        <h3>Code</h3>
        <span className="muted small">
          {rows.length} {rows.length === 1 ? "repository" : "repositories"} read against this {lower(n.platform)}'s pages
        </span>
      </div>
      {rows.map((row) => (
        <Repo key={row.repository} row={row} n={n} onOpenPage={onOpenPage} />
      ))}
    </section>
  );
}

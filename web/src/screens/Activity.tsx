import { Fragment, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { Digest } from "../components/Digest";

type FileChange = { path: string; status: string; added: number | null; removed: number | null; patch: string };
type CommitDetails = {
  sha: string;
  subject: string;
  author: string;
  at: string;
  files: FileChange[];
  more_files: number;
  can_undo: boolean;
  undo_note: string | null;
};

const STATUS: Record<string, string> = { A: "added", M: "changed", D: "removed" };

// One file's diff, without git's header lines; + and - lines coloured.
function Patch({ text }: { text: string }) {
  const all = text.split("\n");
  const start = all.findIndex((l) => l.startsWith("@@"));
  const lines = start < 0 ? [] : all.slice(start); // git's header lines go
  if (!lines.length) return <div className="muted">No text changes (a binary file, or only its mode).</div>;
  return (
    <pre className="diff">
      {lines.map((l, i) => (
        <div key={i} className={l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : l.startsWith("@@") ? "hunk" : ""}>
          {l || " "}
        </div>
      ))}
    </pre>
  );
}

function CommitView({ sha, onUndone }: { sha: string; onUndone: (note: string) => void }) {
  const [data, setData] = useState<CommitDetails | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  useEffect(() => {
    api<CommitDetails>(`/commits/${sha}`)
      .then((d) => {
        setData(d);
        if (d.files.length === 1) setOpen(d.files[0].path);
      })
      .catch((e) => setError((e as Error).message));
  }, [sha]);

  async function undo() {
    if (!data || !window.confirm(`Undo “${data.subject}”? A new commit reverses its changes; sources in raw/ are kept.`)) return;
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ commit: string; warnings: string[] }>(`/commits/${sha}/undo`, { method: "POST" });
      const extra = r.warnings.length ? ` (${r.warnings.join("; ")})` : "";
      onUndone(`Undone as ${r.commit.slice(0, 7)}${extra}.`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (error && !data) return <div className="error">{error}</div>;
  if (!data) return <div className="muted">Loading…</div>;
  return (
    <div className="commit-view">
      <div className="row">
        <span className="muted">
          {data.author} · {data.files.length + data.more_files} file{data.files.length + data.more_files === 1 ? "" : "s"}
        </span>
        <span className="spacer" />
        {data.can_undo ? (
          <button className="danger" disabled={busy} onClick={undo}>
            Undo this change
          </button>
        ) : (
          <span className="muted">Can’t undo: {data.undo_note}</span>
        )}
      </div>
      {error && <div className="error">{error}</div>}
      <ul className="files">
        {data.files.map((f) => (
          <li key={f.path}>
            <button className="srclink" onClick={() => setOpen(open === f.path ? null : f.path)}>
              <span className="mono">{f.path}</span>
            </button>{" "}
            <span className="muted">{STATUS[f.status] ?? f.status}</span>{" "}
            {f.added !== null && <span className="add-n">+{f.added}</span>}{" "}
            {f.removed !== null && <span className="del-n">−{f.removed}</span>}
            {open === f.path && <Patch text={f.patch} />}
          </li>
        ))}
        {data.more_files > 0 && <li className="muted">… and {data.more_files} more</li>}
      </ul>
    </div>
  );
}

type Activity = {
  routine_runs: { at?: string; routine?: string; outcome?: string; thread?: string | null; commit?: string | null }[];
  approvals: Record<string, unknown>[];
  commits: { sha: string; at: string; author: string; subject: string }[];
};

const when = (s?: unknown) => (typeof s === "string" ? new Date(s).toLocaleString() : "");

export function Activity({ onOpenPage }: { onOpenPage: (path: string) => void }) {
  const [data, setData] = useState<Activity | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(() => {
    api<Activity>("/activity").then(setData).catch((e) => setError((e as Error).message));
  }, []);
  useEffect(load, [load]);

  if (error) return <div className="page error">{error}</div>;
  if (!data) return <div className="page muted">Loading…</div>;
  return (
    <div className="page activity">
      <section>
        <h3>What changed</h3>
        <Digest onOpenPage={onOpenPage} />
      </section>
      <section>
        <h3>Routine runs</h3>
        {data.routine_runs.length === 0 && <div className="muted">No routine has run yet.</div>}
        <table>
          <tbody>
            {data.routine_runs.map((r, i) => (
              <tr key={i}>
                <td className="muted">{when(r.at)}</td>
                <td>{r.routine}</td>
                <td>
                  <span className={`pill ${r.outcome}`}>{r.outcome}</span>
                </td>
                <td className="mono muted">{r.commit?.slice(0, 7)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      <section>
        <h3>Vault history</h3>
        <p className="muted">Click a change to see what it did, and undo it if you want.</p>
        {notice && <div className="notice">{notice}</div>}
        <table className="history">
          <tbody>
            {data.commits.map((c) => (
              <Fragment key={c.sha}>
                <tr className={`clickable ${shown === c.sha ? "open" : ""}`} onClick={() => setShown(shown === c.sha ? null : c.sha)}>
                  <td className="muted">{when(c.at)}</td>
                  <td className="mono muted">{c.sha.slice(0, 7)}</td>
                  <td>{c.subject}</td>
                </tr>
                {shown === c.sha && (
                  <tr>
                    <td colSpan={3}>
                      <CommitView
                        sha={c.sha}
                        onUndone={(note) => {
                          setNotice(note);
                          setShown(null);
                          load();
                        }}
                      />
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </section>
      <section>
        <h3>Approval audit</h3>
        {data.approvals.length === 0 && <div className="muted">No decisions recorded yet.</div>}
        <table>
          <tbody>
            {data.approvals.map((a, i) => (
              <tr key={i}>
                <td className="muted">{when(a.ts ?? a.at ?? a.time)}</td>
                <td>
                  <code>{String(a.tool ?? "")}</code>
                </td>
                <td>{String(a.decision ?? a.outcome ?? "")}</td>
                <td className="muted">{String(a.agent ?? "")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}

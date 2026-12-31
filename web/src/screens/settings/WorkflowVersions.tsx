// A workflow's versions (F-043): every save, what changed in it, and a way back.
import { useEffect, useState } from "react";
import { api } from "../../api";
import { Diagram } from "../../components/Diagram";
import { Patch } from "../../components/Patch";
import { useAction } from "./common";
import { when } from "./Schedules";

type Version = { n: number; saved: string; source: string; note: string; changes: string[] };
type Detail = { n: number; text: string; diagram: string; diff: string };

const SOURCE: Record<string, string> = {
  screen: "saved here",
  chat: "built by chat",
  file: "edited in the file",
  command: "saved in a terminal",
};

export function WorkflowVersions({ name, current, onRestored }: { name: string; current: number; onRestored: () => void }) {
  const base = `/workflows/${encodeURIComponent(name)}/versions`;
  const [versions, setVersions] = useState<Version[] | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const { busy, run, status, setMsg, setError } = useAction();
  useEffect(() => {
    let live = true;
    api<{ versions: Version[] }>(base)
      .then((d) => live && setVersions(d.versions))
      .catch((e) => live && setError((e as Error).message));
    return () => {
      live = false;
    };
  }, [base, current, setError]);

  async function restore(n: number) {
    if (!window.confirm(`Use version ${n} again? It is saved as the newest version; the others stay.`)) return;
    const ok = await run(() => api(`${base}/${n}/restore`, { method: "POST" }));
    if (!ok) return;
    setMsg(`Version ${n} is in use again.`);
    setOpen(null);
    onRestored();
  }

  return (
    <div className="wf-versions" data-testid="wf-versions">
      {!versions && !status && <div className="muted">Loading…</div>}
      <ol>
        {versions?.map((v, i) => (
          <li key={v.n}>
            <div className="row small">
              <b>Version {v.n}</b>
              {i === 0 && <span className="pill done">in use</span>}
              <span className="muted">
                {when(v.saved)} · {v.source === "restore" ? `${v.note} again` : (SOURCE[v.source] ?? v.source)}
              </span>
              <span className="spacer" />
              <button aria-expanded={open === v.n} onClick={() => setOpen(open === v.n ? null : v.n)}>
                {open === v.n ? "Close" : "Open"}
              </button>
              {i > 0 && (
                <button disabled={busy} onClick={() => restore(v.n)}>
                  Restore
                </button>
              )}
            </div>
            <div className="small">{v.changes.join("; ")}</div>
            {open === v.n && <VersionDetail path={`${base}/${v.n}`} />}
          </li>
        ))}
      </ol>
      {status}
    </div>
  );
}

function VersionDetail({ path }: { path: string }) {
  const [data, setData] = useState<Detail | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api<Detail>(path)
      .then(setData)
      .catch((e) => setError((e as Error).message));
  }, [path]);
  if (error) return <div className="error">{error}</div>;
  if (!data) return <div className="muted small">Loading…</div>;
  return (
    <div className="wf-version">
      {data.diff ? <Patch text={data.diff} /> : <pre className="wf-message">{data.text}</pre>}
      {data.diagram && <Diagram source={data.diagram} />}
    </div>
  );
}

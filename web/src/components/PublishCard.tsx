// Publish a status page (F-049). "Prepare" shows the exact
// report; "Publish" sends that text and nothing else. Hidden when no
// server is connected for it.
import { useEffect, useState } from "react";
import { api } from "../api";

type Preview = { available: boolean; why: string | null; page: string; title: string; body: string; target: string; ready: boolean };

export function PublishCard({ page }: { page: string }) {
  const [pre, setPre] = useState<Preview | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setPre(null);
    setOpen(false);
    setMsg(null);
    setError(null);
    api<Preview>(`/publish/preview?page=${encodeURIComponent(page)}`)
      .then((p) => active && setPre(p))
      .catch(() => active && setPre(null));
    return () => {
      active = false;
    };
  }, [page]);

  if (!pre?.available) return null;

  async function prepare() {
    setError(null);
    setMsg(null);
    try {
      setPre(await api<Preview>(`/publish/preview?page=${encodeURIComponent(page)}`));
      setOpen(true);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function publish() {
    if (!pre) return;
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ result: string }>("/publish", { method: "POST", body: { page: pre.page, body: pre.body } });
      setMsg(`Done: ${r.result}.`);
      setOpen(false);
      setPre(await api<Preview>(`/publish/preview?page=${encodeURIComponent(page)}`));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card publish-card">
      <h3>Publish status</h3>
      <div className="row">
        <span className="muted small">Publishing {pre.target} through your connected server. Only the status report is sent, never the rest of the page.</span>
        <span className="spacer" />
        {!open && (
          <button onClick={prepare} disabled={busy}>
            Publish status…
          </button>
        )}
      </div>
      {open && (
        <>
          <div className="muted small">This exact text is sent as “{pre.title}”:</div>
          <pre className="publish-preview">{pre.body}</pre>
          <div className="row">
            <button className="primary" onClick={publish} disabled={busy || !pre.ready}>
              {busy ? "Publishing…" : "Publish"}
            </button>
            <button onClick={() => setOpen(false)} disabled={busy}>
              Cancel
            </button>
          </div>
        </>
      )}
      {msg && <div className="notice">{msg}</div>}
      {error && <div className="error">{error}</div>}
    </section>
  );
}

import { useRef, useState } from "react";
import { api, upload, type TurnResult } from "../../api";
import { useAction, useLoad } from "./common";

type Plan = {
  name: string;
  style: "obsidian" | "notion" | "markdown";
  notes: number;
  attachments: number;
  bytes: number;
  skipped: { path: string; reason: string }[];
  sample: string[];
};
type Batch = {
  batch: string;
  source: string;
  style: string;
  at: string | null;
  notes: number;
  done: number;
  pending: number;
  waiting: number;
  next: string[];
};

const STYLE = { obsidian: "Obsidian vault", notion: "Notion export", markdown: "Markdown notes" } as const;
const size = (n: number) => (n < 1e6 ? `${Math.max(1, Math.round(n / 1e3))} KB` : `${(n / 1e6).toFixed(1)} MB`);
const count = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

// Import an existing notes archive (F-017): upload a .zip, check what would be
// copied, import it, then have the librarian ingest the notes one at a time.
export function Import({ onOpenThread }: { onOpenThread?: (id: string) => void }) {
  const { data, error, reload } = useLoad<{ imports: Batch[] }>("/imports");
  const [plan, setPlan] = useState<{ upload: string; plan: Plan } | null>(null);
  const [last, setLast] = useState<(TurnResult & { note: string }) | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const { busy, run, status, setMsg } = useAction();

  async function choose(f: File | undefined) {
    if (!f) return;
    setPlan(null);
    const out = await run(() =>
      upload<{ upload: string; plan: Plan }>(`/imports/upload?name=${encodeURIComponent(f.name)}`, f),
    );
    if (file.current) file.current.value = "";
    if (out) setPlan(out);
  }

  async function discard() {
    if (!plan) return;
    await run(() => api(`/imports/upload/${plan.upload}`, { method: "DELETE" }));
    setPlan(null);
  }

  async function doImport() {
    if (!plan) return;
    const out = await run(() =>
      api<{ batch: string; notes: number; path: string }>("/imports", { method: "POST", body: { upload: plan.upload } }),
    );
    if (out) {
      setPlan(null);
      setMsg(`Imported ${out.notes} notes into ${out.path}. They are searchable now; ingest them to build wiki pages.`);
      reload();
    }
  }

  async function ingestNext(batch: string) {
    setLast(null);
    const out = await run(() =>
      api<TurnResult & { note: string }>("/imports/next", { method: "POST", body: { batch } }),
    );
    if (out) setLast(out);
    reload();
  }

  return (
    <div className="import">
      <h2>Import notes</h2>
      <p className="muted">
        Bring in an Obsidian vault, a Notion export (Markdown &amp; CSV) or any folder of Markdown or text notes, as a
        .zip. The notes are copied into <code>raw/imports/</code> as they are and committed in one commit; symlinks, and notes
        or text files that hold one of your secrets, are left out. Then the librarian turns them into wiki pages, one note per
        conversation. From a terminal: <code>fathom import notes PATH</code>.
      </p>
      <div className="row">
        <input
          ref={file}
          type="file"
          accept=".zip,application/zip"
          aria-label="Notes archive (.zip)"
          disabled={busy}
          onChange={(e) => choose(e.target.files?.[0])}
        />
        {busy && <span className="muted">Working…</span>}
      </div>
      {status}

      {plan && (
        <div className="item open">
          <div className="item-head">
            <span className="name">{plan.plan.name}</span>
            <span className="pill">{STYLE[plan.plan.style]}</span>
            <span className="sub">
              {count(plan.plan.notes, "note")}, {count(plan.plan.attachments, "attachment")}, {size(plan.plan.bytes)}
            </span>
          </div>
          <div className="item-body">
            {plan.plan.sample.length > 0 && (
              <>
                <div className="muted">First notes:</div>
                <ul className="paths">
                  {plan.plan.sample.slice(0, 8).map((p) => (
                    <li key={p} className="mono">{p}</li>
                  ))}
                </ul>
              </>
            )}
            {plan.plan.skipped.length > 0 && (
              <details>
                <summary>{plan.plan.skipped.length} left out</summary>
                <ul className="paths">
                  {plan.plan.skipped.slice(0, 50).map((s) => (
                    <li key={s.path}>
                      <span className="mono">{s.path}</span> <span className="muted">— {s.reason}</span>
                    </li>
                  ))}
                </ul>
              </details>
            )}
            <div className="row">
              <span className="spacer" />
              <button onClick={discard} disabled={busy}>Cancel</button>
              <button className="primary" onClick={doImport} disabled={busy || plan.plan.notes === 0}>
                Import {count(plan.plan.notes, "note")}
              </button>
            </div>
          </div>
        </div>
      )}

      <h3>Imports</h3>
      {error && <div className="error">{error}</div>}
      {data && data.imports.length === 0 && <p className="muted">Nothing imported yet.</p>}
      {data?.imports.map((b) => (
        <div key={b.batch} className="item open">
          <div className="item-head">
            <span className="name">{b.source}</span>
            <span className="pill">{STYLE[b.style as Plan["style"]] ?? b.style}</span>
            <span className="sub">
              {b.done} of {b.notes} ingested{b.waiting ? ` · ${b.waiting} waiting for you` : ""}{b.at ? ` · imported ${new Date(b.at).toLocaleDateString()}` : ""}
            </span>
            <span className="spacer" />
            <progress max={b.notes || 1} value={b.done} aria-label={`${b.done} of ${b.notes} ingested`} />
          </div>
          {b.next.length > 0 && (
            <div className="item-body">
              <div className="row">
                <span className="muted">
                  Next: <span className="mono">{b.next[0].split("/").slice(3).join("/")}</span>
                </span>
                <span className="spacer" />
                <button className="primary" onClick={() => ingestNext(b.batch)} disabled={busy}>
                  {busy ? "Ingesting…" : "Ingest next note"}
                </button>
              </div>
            </div>
          )}
        </div>
      ))}

      {last && (
        <div className="item open">
          <div className="item-head">
            <span className="name mono">{last.note.split("/").slice(3).join("/")}</span>
            <span className={last.interrupt ? "pill waiting" : "pill done"}>
              {last.interrupt ? "waiting for you" : "ingested"}
            </span>
            <span className="spacer" />
            {onOpenThread && <button onClick={() => onOpenThread(last.thread_id)}>Open conversation</button>}
          </div>
          <div className="item-body">
            {last.interrupt ? (
              <p>The librarian has a question about this note. Answer it under Waiting for you; the note counts as ingested once the turn finishes.</p>
            ) : (
              <p className="reply">{last.reply}</p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

import { useRef, useState } from "react";
import { api, upload, type TurnResult } from "../../api";
import { useNames } from "../../naming";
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
type Counts = {
  new: number;
  changed: number;
  same: number;
  yours: number; // files you edited in the vault
  both: number; // merge: you and the archive both changed them
  deleted: number; // merge: you deleted them, so they stay out
  removed: number; // replace: not in the archive any more
};
type Mode = "merge" | "duplicate" | "replace";
type Repeat = {
  batch: string;
  source: string;
  at: string | null;
  match: "name" | "content";
  merge: Counts;
  replace: Counts & { removed_sample: string[] };
};
type Upload = { upload: string; plan: Plan; repeats: Repeat[] };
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

const VERB: Record<Mode, string> = { merge: "Merge", duplicate: "Duplicate", replace: "Replace with" };

type Imported = { mode: Mode | "new"; notes: number; path: string; commit: string | null; to_ingest: number; counts: Counts };

function done(out: Imported): string {
  const c = out.counts;
  if (!out.commit) return `Nothing to change: ${out.path} is up to date.`;
  const next = out.to_ingest ? " Ingest the new and changed notes to update the wiki pages." : "";
  if (out.mode === "merge")
    return `Merged into ${out.path}: ${c.new} new, ${c.changed} changed${c.both ? `, ${c.both} kept in both versions` : ""}.${next}`;
  if (out.mode === "replace")
    return `Replaced ${out.path}: ${c.new} new, ${c.changed} changed, ${c.removed} removed.${next}`;
  return `Imported ${out.notes} notes into ${out.path}. They are searchable now; ingest them to build wiki pages.`;
}

const sentence = (parts: (string | false)[]) => parts.filter(Boolean).join(", ");

// What happens to the earlier import, in the choice's own words.
function mergeHint(c: Counts): string {
  const does = sentence([
    c.new > 0 && `adds ${count(c.new, "new file")}`,
    c.changed > 0 && `updates ${c.changed} that changed`,
    c.both > 0 && `keeps both versions of ${c.both} you also edited`,
  ]);
  const left = c.yours + c.deleted;
  return (
    (does ? `One set of notes: ${does}.` : "Nothing new to add.") +
    (left ? ` ${count(left, "file")} you edited or deleted ${left === 1 ? "stays" : "stay"} as you left ${left === 1 ? "it" : "them"}.` : "") +
    " Nothing is removed."
  );
}

function replaceHint(c: Counts, history: string): string {
  const does = sentence([
    c.new > 0 && `${c.new} new`,
    c.changed > 0 && `${c.changed} changed`,
    c.removed > 0 && `${c.removed} removed`,
  ]);
  return (
    `Makes the earlier import match this one${does ? `: ${does}` : ""}.` +
    (c.yours ? ` Your edits to ${count(c.yours, "file")} are dropped.` : "") +
    ` The old files stay in ${history}.`
  );
}

// Asked when the archive was imported before: merge, duplicate or replace.
function Again({
  repeats,
  into,
  mode,
  onInto,
  onMode,
}: {
  repeats: Repeat[];
  into: string;
  mode: Mode | null;
  onInto: (batch: string) => void;
  onMode: (mode: Mode) => void;
}) {
  const names = useNames();
  const r = repeats.find((x) => x.batch === into) ?? repeats[0];
  const choices: { id: Mode; label: string; hint: string }[] = [
    { id: "merge", label: "Merge", hint: mergeHint(r.merge) },
    { id: "duplicate", label: "Duplicate", hint: "Keeps the earlier import as it is and adds a second copy of every note." },
    { id: "replace", label: "Replace", hint: replaceHint(r.replace, names.activity) },
  ];
  return (
    <div className="again">
      <b>You imported this before. What should happen now?</b>
      <div className="muted">
        {r.match === "content" && "It has another name but mostly the same notes. "}
        Earlier import: <b>{r.source}</b>
        {r.at && `, ${new Date(r.at).toLocaleDateString()}`}, in <code>raw/imports/{r.batch}</code>.
      </div>
      {repeats.length > 1 && (
        <label className="which">
          Merge with or replace
          <select value={r.batch} onChange={(e) => onInto(e.target.value)}>
            {repeats.map((x) => (
              <option key={x.batch} value={x.batch}>
                {x.batch}{x.at ? ` (${new Date(x.at).toLocaleDateString()})` : ""}
              </option>
            ))}
          </select>
        </label>
      )}
      <div className="choices" role="radiogroup" aria-label="What to do with the earlier import">
        {choices.map((c) => (
          <label key={c.id} className={mode === c.id ? "choice on" : "choice"}>
            <input type="radio" name="import-again" checked={mode === c.id} onChange={() => onMode(c.id)} />
            <b>{c.label}</b>
            <small>{c.hint}</small>
          </label>
        ))}
      </div>
      {mode === "replace" && r.replace.removed > 0 && (
        <details>
          <summary>{count(r.replace.removed, "file")} will be removed</summary>
          <ul className="paths">
            {r.replace.removed_sample.map((p) => (
              <li key={p} className="mono">{p}</li>
            ))}
            {r.replace.removed > r.replace.removed_sample.length && (
              <li className="muted">and {r.replace.removed - r.replace.removed_sample.length} more</li>
            )}
          </ul>
        </details>
      )}
    </div>
  );
}

// Import an existing notes archive (F-017): upload a .zip, check what would be
// copied, import it (merged with, beside or in place of an earlier import of the
// same archive), then have the librarian ingest the notes one at a time.
export function Import({ onOpenThread }: { onOpenThread?: (id: string) => void }) {
  const { data, error, reload } = useLoad<{ imports: Batch[] }>("/imports");
  const [plan, setPlan] = useState<Upload | null>(null);
  const [mode, setMode] = useState<Mode | null>(null);
  const [into, setInto] = useState("");
  const [last, setLast] = useState<(TurnResult & { note: string }) | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const { busy, run, status, setMsg } = useAction();

  async function choose(f: File | undefined) {
    if (!f) return;
    setPlan(null);
    setMode(null);
    const out = await run(() =>
      upload<Upload>(`/imports/upload?name=${encodeURIComponent(f.name)}`, f),
    );
    if (file.current) file.current.value = "";
    if (out) {
      setPlan(out);
      setInto(out.repeats[0]?.batch ?? "");
    }
  }

  async function discard() {
    if (!plan) return;
    await run(() => api(`/imports/upload/${plan.upload}`, { method: "DELETE" }));
    setPlan(null);
  }

  async function doImport() {
    if (!plan) return;
    const out = await run(() =>
      api<Imported>("/imports", {
        method: "POST",
        body: { upload: plan.upload, ...(mode && { mode }), ...(mode && mode !== "duplicate" && { into }) },
      }),
    );
    if (out) {
      setPlan(null);
      setMode(null);
      setMsg(done(out));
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
            {plan.repeats.length > 0 && (
              <Again repeats={plan.repeats} into={into} mode={mode} onInto={setInto} onMode={setMode} />
            )}
            <div className="row">
              <span className="spacer" />
              <button onClick={discard} disabled={busy}>Cancel</button>
              <button className="primary" onClick={doImport} disabled={busy || plan.plan.notes === 0 || (plan.repeats.length > 0 && !mode)}>
                {mode ? VERB[mode] : "Import"} {count(plan.plan.notes, "note")}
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

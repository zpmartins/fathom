// Files received about an initiative, a platform or a community (F-020,
// F-023): drop a file (or
// pick one) to keep it with the page; Fathom reads its text so search finds
// it, and can summarise it onto the pages in one agent turn.

import { useCallback, useEffect, useRef, useState } from "react";
import { api, download, upload, type Attached, type FilesData, type ReceivedFile, type TurnResult } from "../api";
import { lower, type Names } from "../naming";

function size(n: number): string {
  if (n < 1024) return `${n} bytes`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

function ext(name: string): string {
  const at = name.lastIndexOf(".");
  return at > 0 ? name.slice(at + 1).toLowerCase().slice(0, 4) : "file";
}

export function Files({
  kind,
  stem,
  title,
  n,
  onOpenPage,
}: {
  kind: "initiative" | "platform" | "community";
  stem: string;
  title: string;
  n: Names;
  onOpenPage: (path: string) => void;
}) {
  const [data, setData] = useState<FilesData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [over, setOver] = useState(false);
  const [sender, setSender] = useState("");
  const [note, setNote] = useState("");
  const input = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try {
      setData(await api<FilesData>(`/files?${kind}=${encodeURIComponent(stem)}`));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [kind, stem]);

  useEffect(() => {
    setData(null);
    setNotice(null);
    void load();
  }, [load]);

  const send = async (files: FileList | File[]) => {
    const list = Array.from(files);
    if (!list.length) return;
    setError(null);
    setNotice(null);
    const done: string[] = [];
    for (const f of list) {
      if (data && f.size > data.max_bytes) {
        setError(`${f.name} is larger than ${size(data.max_bytes)}.`);
        continue;
      }
      setBusy(`up:${f.name}`);
      const q = new URLSearchParams({ name: f.name, [kind]: stem });
      if (sender.trim()) q.set("sender", sender.trim());
      if (note.trim()) q.set("note", note.trim());
      try {
        const r = await upload<Attached>(`/files?${q}`, f);
        done.push(
          r.existing
            ? `${r.filename} was already kept; it is now listed here too.`
            : `${r.filename} kept${r.warnings.length ? ` (${r.warnings.join("; ")})` : ""}.`,
        );
      } catch (e) {
        setError(`${f.name}: ${(e as Error).message}`);
      }
    }
    setBusy(null);
    if (done.length) {
      setNotice(done.join(" "));
      setNote("");
    }
    await load();
  };

  const summarise = async (f: ReceivedFile) => {
    setBusy(`sum:${f.stem}`);
    setError(null);
    setNotice(null);
    try {
      const r = await api<TurnResult>(`/files/${encodeURIComponent(f.stem)}/summarise`, { method: "POST" });
      if (r.interrupt) setNotice(`The summary waits for your answer: see ${n.waiting}.`);
      else if (r.reply) setNotice(r.reply);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const get = async (f: ReceivedFile) => {
    try {
      await download(`/files/${encodeURIComponent(f.stem)}/download`, f.filename);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const files = data?.files ?? [];
  const others = (f: ReceivedFile) =>
    [...f.initiatives, ...f.platforms, ...(f.communities ?? [])].filter((s) => s !== stem);

  return (
    <section
      className={`card files-card${over ? " drop-over" : ""}`}
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes("Files")) {
          e.preventDefault();
          setOver(true);
        }
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        void send(e.dataTransfer.files);
      }}
    >
      <div className="card-title">
        <h3>Files</h3>
        <span className="muted small">{files.length ? `${files.length} kept with ${title}` : ""}</span>
        <span className="spacer" />
        <button onClick={() => input.current?.click()} disabled={busy !== null}>
          {busy?.startsWith("up:") ? `Adding ${busy.slice(3)}…` : "Add files"}
        </button>
        <input
          ref={input}
          type="file"
          multiple
          hidden
          aria-label="Choose files to add"
          onChange={(e) => {
            if (e.target.files) void send(e.target.files);
            e.target.value = "";
          }}
        />
      </div>
      <div className="files-meta">
        <input
          placeholder="From (optional), e.g. Ana Silva"
          aria-label="Who sent the file"
          value={sender}
          maxLength={200}
          onChange={(e) => setSender(e.target.value)}
        />
        <input
          placeholder="Note (optional): what it is"
          aria-label="A note on the file"
          value={note}
          maxLength={2000}
          onChange={(e) => setNote(e.target.value)}
        />
      </div>
      {error && <div className="error">{error}</div>}
      {notice && <div className="notice">{notice}</div>}
      {files.length === 0 ? (
        <div className="drop-hint">
          Drop files you received about this {lower({ initiative: n.initiative, platform: n.platform, community: n.community }[kind])} here:
          a spreadsheet, a deck, a PDF, an email. Fathom keeps the file and reads its text, so search finds what it says.
        </div>
      ) : (
        <ul className="file-list">
          {files.map((f) => (
            <li key={f.stem}>
              <span className="file-ext" aria-hidden>{ext(f.filename)}</span>
              <div className="file-main">
                <button className="linkish file-name" onClick={() => onOpenPage(f.page)} title="Open its page">
                  {f.filename}
                </button>
                <div className="muted small">
                  {size(f.size)}
                  {f.received && <> · received {f.received}</>}
                  {f.sender && <> · from {f.sender}</>}
                  {!f.has_text && <> · no text read</>}
                  {others(f).length > 0 && <> · also {others(f).join(", ")}</>}
                </div>
                {f.note && <div className="small">{f.note}</div>}
              </div>
              <div className="file-actions">
                <button onClick={() => void get(f)}>Download</button>
                <button
                  onClick={() => void summarise(f)}
                  disabled={busy !== null || !f.has_text}
                  title={f.has_text ? "Fathom summarises it and adds what matters to the pages" : "No text was read from this file"}
                >
                  {busy === `sum:${f.stem}` ? "Summarising…" : "Summarise"}
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {files.length > 0 && <div className="drop-hint small">Drop more files here to add them.</div>}
    </section>
  );
}

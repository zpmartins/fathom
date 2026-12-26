import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type Page } from "../api";
import { BlockEditor } from "../components/BlockEditor";
import { Markdown, stripFrontmatter } from "../components/Markdown";
import { WikiHealth } from "../components/WikiHealth";

type FileEntry = { path: string; editable: boolean };

const fold = (s: string) =>
  s.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();
const stem = (p: string) => p.split("/").pop()!.replace(/\.md$/, "");

// A [[link]] target (a page name or title) to a file path, as the graph does.
function resolve(files: FileEntry[], target: string): string | null {
  if (files.some((f) => f.path === target)) return target;
  const t = fold(target);
  const slug = t.replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  const hit =
    files.find((f) => f.path.startsWith("wiki/") && fold(stem(f.path)) === t) ??
    files.find((f) => f.path.startsWith("wiki/") && fold(stem(f.path)) === slug) ??
    files.find((f) => fold(stem(f.path)) === t);
  return hit?.path ?? null;
}

function Tree({
  files,
  current,
  onOpen,
}: {
  files: FileEntry[];
  current: string | null;
  onOpen: (p: string) => void;
}) {
  const groups = useMemo(() => {
    const g = new Map<string, FileEntry[]>();
    for (const f of files) {
      const dir = f.path.split("/").slice(0, -1).join("/");
      if (!g.has(dir)) g.set(dir, []);
      g.get(dir)!.push(f);
    }
    return [...g.entries()];
  }, [files]);
  return (
    <>
      {groups.map(([dir, entries]) => (
        <details key={dir} open={dir.startsWith("wiki") && dir.split("/").length <= 2}>
          <summary>{dir}</summary>
          {entries.map((f) => (
            <button
              key={f.path}
              className={f.path === current ? "file active" : "file"}
              onClick={() => onOpen(f.path)}
            >
              {stem(f.path)}
            </button>
          ))}
        </details>
      ))}
    </>
  );
}

export function Knowledge({ initialPath, visit = 0 }: { initialPath: string | null; visit?: number }) {
  const [files, setFiles] = useState<FileEntry[]>([]);
  const [filter, setFilter] = useState("");
  const [path, setPath] = useState<string | null>(null);
  const [page, setPage] = useState<Page | null>(null);
  // How the page is being edited: block by block (rendered, notebook style)
  // or as the whole markdown source. `blocksKey` restarts the block editor
  // after the source changed under it.
  const [editing, setEditing] = useState<"blocks" | "source" | null>(null);
  const [blocksKey, setBlocksKey] = useState(0);
  const [openDiagram, setOpenDiagram] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Leaving a page with unsaved edits asks first.
  const dirty = useRef(false);
  dirty.current = !!editing && !!page && text !== page.text;
  const go = useCallback((p: string) => {
    if (dirty.current && !window.confirm("Leave this page? Your unsaved edits will be lost.")) return;
    setPath(p);
  }, []);

  const loadTree = useCallback(async () => {
    const t = await api<{ files: FileEntry[] }>("/wiki/tree");
    setFiles(t.files);
    return t.files;
  }, []);

  useEffect(() => {
    loadTree()
      .then((fs) => {
        if (initialPath) {
          const p = resolve(fs, initialPath);
          if (p) go(p);
          else setError(`No page named “${initialPath}”.`);
        }
      })
      .catch((e) => setError((e as Error).message));
  }, [initialPath, visit, loadTree, go]);

  useEffect(() => {
    if (!path) return;
    setEditing(null);
    setNotice(null);
    setError(null);
    api<Page>(`/wiki/page?path=${encodeURIComponent(path)}`)
      .then(setPage)
      .catch((e) => setError((e as Error).message));
  }, [path]);

  function openTarget(target: string) {
    const p = resolve(files, target);
    if (p) go(p);
    else setError(`No page named “${target}”.`);
  }

  async function save() {
    if (!page) return;
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ commit: string | null; etag: string }>("/wiki/page", {
        method: "PUT",
        body: { path: page.path, text, etag: page.etag },
      });
      setPage(await api<Page>(`/wiki/page?path=${encodeURIComponent(page.path)}`));
      setEditing(null);
      setNotice(r.commit ? `Saved as an owner edit (${r.commit.slice(0, 7)}).` : "No changes.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function startEditing(mode: "blocks" | "source", diagram: string | null = null) {
    if (!page) return;
    setText(page.text);
    setOpenDiagram(diagram);
    setBlocksKey((k) => k + 1);
    setEditing(mode);
    setNotice(null);
  }

  function cancel() {
    if (dirty.current && !window.confirm("Discard your unsaved edits?")) return;
    setEditing(null);
  }

  // F-032: the page as a Marp deck, downloaded as Markdown (no model).
  async function downloadSlides() {
    if (!page) return;
    try {
      const r = await api<{ deck: string; name: string }>(`/slides?path=${encodeURIComponent(page.path)}`);
      const url = URL.createObjectURL(new Blob([r.deck], { type: "text/markdown" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = r.name;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const shown = filter
    ? files.filter((f) => fold(f.path).includes(fold(filter)))
    : files;

  return (
    <div className="knowledge">
      <aside className="tree">
        <button
          className={!path ? "file active" : "file"}
          onClick={() => {
            if (dirty.current && !window.confirm("Leave this page? Your unsaved edits will be lost.")) return;
            setPath(null);
            setPage(null);
            setEditing(null);
            setError(null);
          }}
        >
          Wiki health
        </button>
        <input placeholder="Filter pages" value={filter} onChange={(e) => setFilter(e.target.value)} />
        <Tree files={shown} current={path} onOpen={go} />
      </aside>
      <section className="pageview">
        {error && <div className="error">{error}</div>}
        {!page && !path && <WikiHealth onOpen={openTarget} />}
        {page && (
          <>
            <div className="pagebar">
              <code>{page.path}</code>
              {page.editable &&
                (editing ? (
                  <>
                    <div className="seg-control" role="group" aria-label="Editor">
                      <button
                        className={editing === "blocks" ? "on" : ""}
                        aria-pressed={editing === "blocks"}
                        onClick={() => {
                          setOpenDiagram(null);
                          setBlocksKey((k) => k + 1);
                          setEditing("blocks");
                        }}
                      >
                        Blocks
                      </button>
                      <button
                        className={editing === "source" ? "on" : ""}
                        aria-pressed={editing === "source"}
                        onClick={() => setEditing("source")}
                      >
                        Source
                      </button>
                    </div>
                    <button className="primary" disabled={busy} onClick={save}>
                      Save
                    </button>
                    <button disabled={busy} onClick={cancel}>
                      Cancel
                    </button>
                  </>
                ) : (
                  <button onClick={() => startEditing("blocks")}>Edit</button>
                ))}
              {!editing && page.path.startsWith("wiki/") && (
                <button onClick={downloadSlides} title="This page as a Marp slide deck (Markdown)">
                  Slides
                </button>
              )}
              {!page.editable && (
                <span className="muted">
                  {page.redacted
                    ? "Holds a secret value (shown as ***), read only here"
                    : "Source file, read only"}
                </span>
              )}
            </div>
            {notice && <div className="notice">{notice}</div>}
            {editing === "source" ? (
              <textarea
                className="editor mono"
                aria-label="Page markdown"
                value={text}
                onChange={(e) => setText(e.target.value)}
              />
            ) : editing === "blocks" ? (
              <BlockEditor
                key={blocksKey}
                text={text}
                onChange={setText}
                openDiagram={openDiagram}
                onWikiLink={openTarget}
              />
            ) : (
              <Markdown
                text={stripFrontmatter(page.text)}
                onWikiLink={openTarget}
                onEditDiagram={page.editable ? (src) => startEditing("blocks", src) : undefined}
              />
            )}
          </>
        )}
      </section>
      {page && (
        <aside className="meta">
          {Object.keys(page.frontmatter).length > 0 && (
            <>
              <h4>Properties</h4>
              <dl>
                {Object.entries(page.frontmatter).map(([k, v]) => (
                  <div key={k}>
                    <dt>{k}</dt>
                    <dd>{typeof v === "string" ? v : JSON.stringify(v)}</dd>
                  </div>
                ))}
              </dl>
            </>
          )}
          <h4>Backlinks</h4>
          {page.backlinks.length === 0 && <div className="muted">None</div>}
          {page.backlinks.map((b) => (
            <button key={b.id} className="file" disabled={!b.path} onClick={() => b.path && setPath(b.path)}>
              {b.title} <span className="muted">{b.kind}</span>
            </button>
          ))}
          <h4>Links</h4>
          {page.links.length === 0 && <div className="muted">None</div>}
          {page.links.map((b) => (
            <button key={b.id} className="file" disabled={!b.path} onClick={() => b.path && setPath(b.path)}>
              {b.title} <span className="muted">{b.kind}</span>
            </button>
          ))}
        </aside>
      )}
    </div>
  );
}

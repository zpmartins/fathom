import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { DiagramEditor, Diagram } from "./Diagram";
import { Markdown } from "./Markdown";
import { definitions, diagramBlock, diagramOf, joinDoc, resplit, splitDoc, type Doc } from "./blocks";

// The block editor: a notebook-style view of a markdown page. Every block
// (heading, paragraph, list, table, diagram...) shows rendered; click one to
// edit its markdown in place, or its diagram beside a live drawing. Esc or
// Ctrl/Cmd+Enter finishes a block, Shift+Enter moves on to the next. The page
// is saved as plain markdown, joined back from the blocks.

function AutoText({
  value,
  onChange,
  onDone,
  onNext,
}: {
  value: string;
  onChange: (v: string) => void;
  onDone: () => void;
  onNext: () => void;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const t = ref.current;
    if (!t) return;
    t.style.height = "auto";
    t.style.height = `${t.scrollHeight + 2}px`;
  }, [value]);
  useEffect(() => {
    const t = ref.current;
    if (!t) return;
    t.focus();
    t.setSelectionRange(t.value.length, t.value.length);
  }, []);
  return (
    <textarea
      ref={ref}
      className="cell-input mono"
      aria-label="Block markdown"
      rows={1}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === "Escape" || (e.key === "Enter" && (e.metaKey || e.ctrlKey))) {
          e.preventDefault();
          onDone();
        } else if (e.key === "Enter" && e.shiftKey) {
          e.preventDefault();
          onNext();
        }
      }}
    />
  );
}

function Inserter({ onText, onDiagram, always }: { onText: () => void; onDiagram: () => void; always?: boolean }) {
  return (
    <div className={always ? "cell-insert always" : "cell-insert"}>
      <button onClick={onText}>+ Text</button>
      <button onClick={onDiagram}>+ Diagram</button>
    </div>
  );
}

// A block that renders to nothing (an HTML comment, a link definition) is
// still shown, faintly, so it can be found and edited.
function rendersEmpty(text: string): boolean {
  return text.replace(/<!--[\s\S]*?-->/g, "").trim() === "" || /^\[[^\]]+\]:\s/.test(text);
}

export function BlockEditor({
  text,
  onChange,
  openDiagram,
  onWikiLink,
}: {
  text: string;
  onChange: (text: string) => void;
  // Open the first diagram with this source for editing straight away.
  openDiagram?: string | null;
  onWikiLink?: (target: string) => void;
}) {
  const [doc, setDoc] = useState<Doc>(() => splitDoc(text));
  // The Properties text as typed (the frontmatter is rebuilt from it).
  const [props, setProps] = useState<string | null>(null);
  const [active, setActive] = useState<number | "props" | null>(() => {
    if (!openDiagram) return null;
    const want = openDiagram.trim();
    let i = doc.blocks.findIndex((b) => diagramOf(b.text)?.source.trim() === want);
    // A diagram inside a list or a quote: open the block that holds it.
    if (i < 0) i = doc.blocks.findIndex((b) => b.text.includes(want.split("\n")[0]));
    return i >= 0 ? i : null;
  });

  function update(next: Doc) {
    setDoc(next);
    onChange(joinDoc(next));
  }

  // Leaving the open block: drop it if it is now empty (an empty diagram
  // too), and split it if it now holds several elements. Returns the page
  // after that and where block `at` (counted before) is now.
  function settle(at: number | null = null): { next: Doc; to: number | null } {
    let blocks = doc.blocks;
    const d = typeof active === "number" ? diagramOf(blocks[active]?.text ?? "") : null;
    if (d && typeof active === "number") {
      blocks = blocks.slice();
      if (d.source.trim() === "") blocks.splice(active, 1);
      else blocks[active] = { ...blocks[active], text: diagramBlock(d.source, d.fence), edited: true };
    }
    // Properties typed with blank lines at the end: drop them.
    const frontmatter =
      active === "props" && props && /\n$/.test(props) ? `---\n${props.replace(/\n+$/, "")}\n---\n` : doc.frontmatter;
    const next = resplit({ ...doc, frontmatter, blocks });
    let to = at;
    if (to !== null && typeof active === "number" && to > active) to += next.blocks.length - doc.blocks.length;
    return { next, to };
  }

  function finish(then: number | null = null) {
    const { next, to } = settle(then);
    setDoc(next);
    onChange(joinDoc(next));
    setProps(null);
    setActive(to !== null && to >= 0 && to < next.blocks.length ? to : null);
  }

  // Open block i (or the Properties), finishing the open one first.
  function open(i: number | "props") {
    if (i === "props") {
      finish(null);
      setProps(yaml);
      setActive("props");
    } else if (active !== null) finish(i);
    else setActive(i);
  }

  function setBlock(i: number, t: string) {
    const blocks = doc.blocks.slice();
    blocks[i] = { ...blocks[i], text: t, edited: true };
    update({ ...doc, blocks });
  }

  // A new block at `at`; it stays, even while empty, until it is left.
  function insert(at: number, t: string) {
    const { next, to } = settle(at);
    const pos = Math.max(0, Math.min(to ?? at, next.blocks.length));
    next.blocks.splice(pos, 0, { text: t, gap: "\n\n", edited: true });
    setProps(null);
    setDoc(next);
    onChange(joinDoc(next));
    setActive(pos);
  }

  // Moving the open block keeps it open; moving another one finishes the
  // open block first (it may have become empty, or several blocks).
  function move(i: number, by: number) {
    const own = i === active;
    const { next, to } = own ? { next: doc, to: i } : settle(i);
    const a = to ?? i;
    const b = a + by;
    if (b < 0 || b >= next.blocks.length || a < 0 || a >= next.blocks.length) return;
    const blocks = next.blocks.slice();
    [blocks[a], blocks[b]] = [
      { ...blocks[b], edited: true },
      { ...blocks[a], edited: true },
    ];
    update({ ...next, blocks });
    if (!own) setProps(null);
    setActive(own ? b : null);
  }

  function remove(i: number) {
    const own = i === active;
    const { next, to } = own ? { next: doc, to: i } : settle(i);
    const a = to ?? i;
    if (a < 0 || a >= next.blocks.length) return;
    const blocks = next.blocks.slice();
    blocks.splice(a, 1);
    if (blocks[a - 1]) blocks[a - 1] = { ...blocks[a - 1], edited: true };
    update({ ...next, blocks });
    setProps(null);
    setActive(null);
  }

  // Shift+Enter: finish this block and edit the next, or a new one at the end.
  function next(i: number) {
    const { next: after, to } = settle(i + 1);
    const n = to ?? i + 1;
    if (n >= after.blocks.length) after.blocks.push({ text: "", gap: "\n", edited: true });
    setDoc(after);
    onChange(joinDoc(after));
    setActive(Math.min(n, after.blocks.length - 1));
  }

  const yaml = doc.frontmatter.replace(/^---\r?\n/, "").replace(/\r?\n---\r?\n?$/, "");
  const defs = definitions(doc.blocks);

  return (
    <div className="blocks" data-testid="block-editor">
      {(doc.frontmatter || active === "props") && (
        <div className={active === "props" ? "cell active" : "cell"}>
          <div className="cell-kind">Properties</div>
          {active === "props" ? (
            <AutoText
              value={props ?? yaml}
              onChange={(v) => {
                setProps(v);
                update({ ...doc, frontmatter: v.trim() ? `---\n${v}\n---\n` : "" });
              }}
              onDone={() => finish(null)}
              onNext={() => finish(doc.blocks.length ? 0 : null)}
            />
          ) : (
            <pre className="cell-props" onClick={() => open("props")}>
              {yaml}
            </pre>
          )}
        </div>
      )}
      <Inserter
        always={doc.blocks.length === 0}
        onText={() => insert(0, "")}
        onDiagram={() => insert(0, diagramBlock(""))}
      />
      {doc.blocks.map((b, i) => {
        const diagram = diagramOf(b.text);
        const isActive = active === i;
        return (
          <div key={i}>
            <div className={isActive ? "cell active" : "cell"} data-testid="cell">
              <div className="cell-tools">
                <button title="Move up" aria-label="Move block up" disabled={i === 0} onClick={() => move(i, -1)}>
                  ↑
                </button>
                <button
                  title="Move down"
                  aria-label="Move block down"
                  disabled={i === doc.blocks.length - 1}
                  onClick={() => move(i, 1)}
                >
                  ↓
                </button>
                <button title="Delete block" aria-label="Delete block" onClick={() => remove(i)}>
                  ✕
                </button>
              </div>
              {isActive && diagram ? (
                <DiagramEditor
                  source={diagram.source}
                  onChange={(s) => setBlock(i, diagramBlock(s, diagram.fence, false))}
                  onDone={() => finish()}
                />
              ) : isActive ? (
                <AutoText
                  value={b.text}
                  onChange={(v) => setBlock(i, v)}
                  onDone={() => finish()}
                  onNext={() => next(i)}
                />
              ) : (
                <div
                  className="cell-view"
                  role="button"
                  tabIndex={0}
                  title="Click to edit"
                  onClick={(e) => {
                    // Links inside a block still work; anywhere else edits it.
                    if ((e.target as HTMLElement).closest("a")) return;
                    open(i);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && e.target === e.currentTarget) {
                      e.preventDefault();
                      open(i);
                    }
                  }}
                >
                  {diagram ? (
                    <Diagram source={diagram.source} />
                  ) : rendersEmpty(b.text) ? (
                    <pre className="cell-hidden">{b.text}</pre>
                  ) : (
                    <Markdown text={defs ? `${b.text}\n\n${defs}` : b.text} onWikiLink={onWikiLink} />
                  )}
                </div>
              )}
            </div>
            <Inserter
              always={i === doc.blocks.length - 1}
              onText={() => insert(i + 1, "")}
              onDiagram={() => insert(i + 1, diagramBlock(""))}
            />
          </div>
        );
      })}
      {doc.blocks.length === 0 && <div className="muted cell-emptydoc">This page is empty. Add a block to start.</div>}
    </div>
  );
}

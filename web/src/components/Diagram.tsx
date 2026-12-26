import { useEffect, useRef, useState } from "react";
import { usePalette } from "../palette";
import { useDark } from "../theme";
import { cachedDiagram, DIAGRAM_TEMPLATES, renderDiagram, type DiagramResult } from "./mermaidRender";

// Draws `source` as a Mermaid diagram; redraws when it, the theme or the
// palette change. A diagram that will not parse shows its source and why.
export function useDiagram(source: string, delay = 0): DiagramResult | null {
  const [result, setResult] = useState<DiagramResult | null>(() => cachedDiagram(source));
  const dark = useDark();
  const palette = usePalette();
  useEffect(() => {
    let live = true;
    const t = setTimeout(() => {
      renderDiagram(source)
        .then((r) => live && setResult(r))
        .catch((e) => live && setResult({ error: String((e as Error)?.message ?? e) }));
    }, delay);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [source, dark, palette, delay]);
  return result;
}

function Drawing({ result, source }: { result: DiagramResult | null; source: string }) {
  if (!result) return <div className="diagram-loading muted">Drawing diagram…</div>;
  if ("error" in result)
    return (
      <div className="diagram-error">
        <div className="warning">This diagram has a mistake: {result.error.split("\n")[0]}</div>
        <pre>{source}</pre>
      </div>
    );
  // The SVG comes from Mermaid in strict mode and is cleaned by DOMPurify.
  return <div className="diagram-svg" dangerouslySetInnerHTML={{ __html: result.svg }} />;
}

export function Diagram({ source, onEdit }: { source: string; onEdit?: () => void }) {
  // A short wait, so a diagram still being typed (a chat reply streaming in)
  // is not drawn at every keystroke.
  const result = useDiagram(source, 120);
  return (
    <figure className="diagram" data-testid="diagram">
      {onEdit && (
        <button className="diagram-edit" onClick={onEdit} title="Edit this diagram">
          ✎ Edit diagram
        </button>
      )}
      <Drawing result={result} source={source} />
    </figure>
  );
}

// The diagram editor: Mermaid source on the left, the drawing on the right,
// redrawn as you type. A new diagram can start from a template.
export function DiagramEditor({
  source,
  onChange,
  onDone,
  onCancel,
}: {
  source: string;
  onChange: (s: string) => void;
  onDone: () => void;
  onCancel?: () => void;
}) {
  const result = useDiagram(source, 250);
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => ref.current?.focus(), []);
  return (
    <div className="diagram-editor" data-testid="diagram-editor">
      <div className="diagram-editor-bar">
        <strong>Diagram</strong>
        <select
          aria-label="Start from a template"
          value=""
          onChange={(e) => {
            const t = DIAGRAM_TEMPLATES.find((x) => x.label === e.target.value);
            if (t && (!source.trim() || window.confirm("Replace this diagram with the template?")))
              onChange(t.source);
          }}
        >
          <option value="">Start from a template…</option>
          {DIAGRAM_TEMPLATES.map((t) => (
            <option key={t.label}>{t.label}</option>
          ))}
        </select>
        <a href="https://mermaid.js.org/intro/syntax-reference.html" target="_blank" rel="noreferrer noopener">
          Syntax help
        </a>
        <span className="spacer" />
        {onCancel && <button onClick={onCancel}>Cancel</button>}
        <button className="primary" onClick={onDone}>
          Done
        </button>
      </div>
      <div className="diagram-editor-panes">
        <textarea
          ref={ref}
          className="mono"
          spellCheck={false}
          aria-label="Diagram source"
          value={source}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape" || (e.key === "Enter" && (e.metaKey || e.ctrlKey))) {
              e.preventDefault();
              onDone();
            }
          }}
        />
        <div className="diagram-preview">
          {source.trim() ? (
            <Drawing result={result} source={source} />
          ) : (
            <div className="muted">Type Mermaid here, or start from a template.</div>
          )}
        </div>
      </div>
    </div>
  );
}

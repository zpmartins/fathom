import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";

type Hit = { path: string; stem: string; type: string; title: string; snippet: string };
type Result = { query: string; mode: "hybrid" | "keyword"; note: string | null; hits: Hit[] };
type Row = Hit & { kind: "page" | "hit" };

// Cmd/Ctrl+K: page names match as you type (from the page list), and after a
// short pause the wiki is searched by meaning and keyword, like `fathom search`.
export function SearchPalette({ onClose, onOpenPage }: { onClose: () => void; onOpenPage: (path: string) => void }) {
  const [q, setQ] = useState("");
  const [pages, setPages] = useState<string[]>([]);
  const [result, setResult] = useState<Result | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [active, setActive] = useState(0);
  const latest = useRef("");

  useEffect(() => {
    api<{ files: { path: string }[] }>("/wiki/tree")
      .then((t) => setPages(t.files.map((f) => f.path).filter((p) => p.startsWith("wiki/"))))
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    const query = q.trim();
    latest.current = query;
    setError(null);
    if (query.length < 2) {
      setResult(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    const t = window.setTimeout(() => {
      api<Result>(`/search?q=${encodeURIComponent(query)}&limit=15`)
        .then((r) => latest.current === query && setResult(r))
        .catch((e) => latest.current === query && setError((e as Error).message))
        .finally(() => latest.current === query && setLoading(false));
    }, 250);
    return () => window.clearTimeout(t);
  }, [q]);

  const rows: Row[] = useMemo(() => {
    const query = q.trim().toLowerCase();
    if (!query) return [];
    const dashed = query.replace(/\s+/g, "-");
    const byName = pages
      .map((p) => ({ p, stem: p.split("/").pop()!.replace(/\.md$/, "") }))
      .filter(({ stem }) => stem.toLowerCase().includes(dashed) || stem.toLowerCase().includes(query))
      .slice(0, 6)
      .map(({ p, stem }) => {
        const parts = p.split("/");
        const folder = parts.length > 2 ? parts[1] : "";
        return { kind: "page" as const, path: p, stem, type: folder, title: stem, snippet: "" };
      });
    const seen = new Set(byName.map((r) => r.path));
    const hits = (result?.hits ?? []).filter((h) => !seen.has(h.path)).map((h) => ({ ...h, kind: "hit" as const }));
    return [...byName, ...hits];
  }, [q, pages, result]);

  useEffect(() => setActive(0), [q, result]);

  const open = (r: Row | undefined) => {
    if (!r) return;
    onOpenPage(r.path);
    onClose();
  };

  return (
    <div className="palette-back" onMouseDown={onClose}>
      <div className="palette" role="dialog" aria-label="Search" onMouseDown={(e) => e.stopPropagation()}>
        <input
          autoFocus
          value={q}
          placeholder="Search notes by meaning or words…"
          aria-label="Search"
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape") onClose();
            else if (e.key === "ArrowDown") {
              e.preventDefault();
              setActive((a) => Math.max(0, Math.min(a + 1, rows.length - 1)));
            } else if (e.key === "ArrowUp") {
              e.preventDefault();
              setActive((a) => Math.max(a - 1, 0));
            } else if (e.key === "Enter") open(rows[active]);
          }}
        />
        <div className="palette-results">
          {rows.map((r, i) => (
            <button
              key={`${r.kind}-${r.path}`}
              className={i === active ? "palette-row active" : "palette-row"}
              onMouseEnter={() => setActive(i)}
              onClick={() => open(r)}
            >
              <div className="palette-title">
                <span>{r.title || r.stem}</span>
                {r.type && <span className="pill">{r.type}</span>}
                {r.kind === "page" && <span className="muted small">name match</span>}
              </div>
              {r.snippet && <div className="palette-snippet">{r.snippet}</div>}
              <div className="palette-path mono muted">{r.path}</div>
            </button>
          ))}
          {q.trim().length >= 2 && !loading && rows.length === 0 && !error && <div className="empty">No results.</div>}
          {error && <div className="error">{error}</div>}
        </div>
        <div className="palette-foot muted">
          {loading ? "Searching…" : result?.mode === "keyword" ? `Matching words only${result.note ? ` (${result.note.replace(/; keyword search used$/, "")})` : ""}` : result ? "Search by meaning and keyword" : "↑↓ to move, Enter to open, Esc to close"}
        </div>
      </div>
    </div>
  );
}

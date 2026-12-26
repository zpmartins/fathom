// Themes (F-030): what runs across the wiki, read from the graph of its pages.
// Shown beside the graph; a theme centres the graph on its page, whose links are
// its pages.
import { useEffect, useState } from "react";
import { api } from "../api";

export type ThemeInfo = {
  slug: string;
  title: string;
  path: string;
  pages: number;
  central: string[];
  last: string | null;
  open_todos: number;
  new: boolean;
};

export function Themes({ onShow, onOpenPage }: { onShow: (slug: string) => void; onOpenPage: (path: string) => void }) {
  const [themes, setThemes] = useState<ThemeInfo[] | null>(null);
  useEffect(() => {
    api<{ themes?: ThemeInfo[] }>("/themes")
      .then((r) => setThemes(Array.isArray(r?.themes) ? r.themes : []))
      .catch(() => setThemes([]));
  }, []);
  if (!themes || themes.length === 0) return null;
  return (
    <section className="themes">
      <h4>Themes</h4>
      <p className="muted small">Groups of pages that link to each other more than to the rest.</p>
      <ul className="plain">
        {themes.map((t) => (
          <li key={t.slug} className="theme-item">
            <button className="linkish" onClick={() => onShow(t.slug)} title="Centre the graph on this theme">
              {t.title}
            </button>
            <div className="muted small">
              {t.pages} pages{t.open_todos ? ` · ${t.open_todos} open to-dos` : ""}
              {t.last ? ` · last ${t.last}` : ""}
              {t.new ? " · not saved yet" : ""}
            </div>
            {!t.new && (
              <button className="linkish small" onClick={() => onOpenPage(t.path)}>
                Open the page
              </button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

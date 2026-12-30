// Mermaid diagrams, drawn in the browser from ```mermaid blocks.
//
// Mermaid is large, so it is loaded only when a page first shows a diagram
// (Vite puts it in its own chunks, served from /assets like the rest of the
// app: nothing comes from another site, which the CSP forbids anyway). It
// runs with securityLevel "strict" (labels are escaped, click handlers and
// scripts are off) and its SVG goes through DOMPurify before it reaches the
// page (labels are plain SVG text), because vault pages can hold text from email and the web.

import type { Mermaid } from "mermaid";
import { isDark } from "../theme";

let loading: Promise<Mermaid> | null = null;
function load(): Promise<Mermaid> {
  loading ??= import("mermaid").then((m) => m.default);
  return loading;
}

// The app's own colours (palette and light or dark), resolved to rgb() by a
// probe element because the palettes are written as light-dark() pairs.
function colours(): Record<string, string> {
  const probe = document.createElement("span");
  probe.style.display = "none";
  document.body.appendChild(probe);
  const get = (v: string, fallback: string) => {
    probe.style.color = `var(${v}, ${fallback})`;
    return getComputedStyle(probe).color || fallback;
  };
  const c = {
    ink: get("--ink", "#14202e"),
    muted: get("--muted", "#66727f"),
    line: get("--line", "#dde3e8"),
    card: get("--card", "#ffffff"),
    tide: get("--tide", "#1f6f8b"),
    soft: get("--tide-soft", "#e3f0f4"),
    amberSoft: get("--amber-soft", "#fbf1df"),
    side: get("--side", "#eef1f2"),
  };
  probe.remove();
  return c;
}

function themeConfig() {
  const c = colours();
  // By name, not "inherit": Mermaid measures labels in this font to size the boxes.
  const fontFamily = getComputedStyle(document.body).fontFamily || "sans-serif";
  return {
    theme: "base" as const,
    fontFamily,
    darkMode: isDark(),
    themeVariables: {
      darkMode: isDark(),
      fontFamily,
      background: c.card,
      primaryColor: c.soft,
      primaryBorderColor: c.tide,
      primaryTextColor: c.ink,
      secondaryColor: c.side,
      tertiaryColor: c.amberSoft,
      lineColor: c.muted,
      textColor: c.ink,
      noteBkgColor: c.amberSoft,
      noteTextColor: c.ink,
      mainBkg: c.soft,
      nodeBorder: c.tide,
      clusterBkg: c.side,
      clusterBorder: c.line,
      edgeLabelBackground: c.card,
    },
  };
}

// Drawings already made, by theme and source, so a page that renders again
// (a chat reply streaming in, a block left after editing) shows them at once.
const cache = new Map<string, DiagramResult>();
const cacheKey = (source: string) =>
  `${isDark() ? "d" : "l"}:${document.documentElement.dataset.palette ?? ""}:${source}`;
export function cachedDiagram(source: string): DiagramResult | null {
  return cache.get(cacheKey(source)) ?? null;
}

let counter = 0;
let queue: Promise<unknown> = Promise.resolve();

export type DiagramResult = { svg: string } | { error: string };

// Draw one diagram. Calls run one at a time, because Mermaid's settings are
// global; each uses the theme that was on screen when it was asked for, and
// is cached under that theme.
export function renderDiagram(source: string): Promise<DiagramResult> {
  const key = cacheKey(source);
  const hit = cache.get(key);
  if (hit) return Promise.resolve(hit);
  const theme = themeConfig();
  const run = async (): Promise<DiagramResult> => {
    const id = `fathom-diagram-${++counter}`;
    try {
      let mermaid: Mermaid;
      try {
        mermaid = await load();
      } catch (e) {
        loading = null; // try again next time (a dropped connection, a new build)
        return { error: `the diagram drawer could not load (${(e as Error)?.message ?? e})` };
      }
      // Labels are plain SVG text (Mermaid 13 draws HTML labels only with a
      // plugin Fathom doesn't add), so they survive DOMPurify's SVG profile.
      // Wider text before a label wraps, so a name like partner-research stays whole.
      mermaid.initialize({ startOnLoad: false, securityLevel: "strict", flowchart: { wrappingWidth: 280 }, ...theme });
      // parse first: a bad diagram then fails without leaving an error
      // drawing in the page.
      await mermaid.parse(source);
      const { svg } = await mermaid.render(id, source);
      const { default: DOMPurify } = await import("dompurify");
      const result = { svg: DOMPurify.sanitize(svg, { USE_PROFILES: { svg: true, svgFilters: true } }) };
      if (cache.size > 200) cache.clear();
      cache.set(key, result);
      return result;
    } catch (e) {
      return { error: (e as Error)?.message || String(e) };
    } finally {
      document.getElementById(id)?.remove();
      document.getElementById(`d${id}`)?.remove();
    }
  };
  const next = queue.then(run, run);
  queue = next.catch(() => undefined);
  return next;
}

// Starting points for a new diagram, by kind.
export const DIAGRAM_TEMPLATES: { label: string; source: string }[] = [
  {
    label: "Flowchart",
    source: "flowchart LR\n  A[Idea] --> B{Worth doing?}\n  B -- yes --> C[Plan it]\n  B -- no --> D[Park it]",
  },
  {
    label: "Sequence",
    source: "sequenceDiagram\n  participant Me\n  participant Team\n  Me->>Team: Proposal\n  Team-->>Me: Feedback",
  },
  {
    label: "Timeline",
    source: "timeline\n  title Project\n  January : Kick-off\n  March : First release\n  June : Review",
  },
  {
    label: "Gantt",
    source:
      "gantt\n  title Plan\n  dateFormat YYYY-MM-DD\n  section Build\n  Design :a1, 2026-01-05, 10d\n  Build  :after a1, 20d",
  },
  {
    label: "Mind map",
    source: "mindmap\n  root((Goal))\n    People\n    Systems\n    Risks",
  },
  {
    label: "State",
    source: "stateDiagram-v2\n  [*] --> Draft\n  Draft --> Review\n  Review --> Done\n  Review --> Draft",
  },
  {
    label: "Class",
    source: "classDiagram\n  class Platform {\n    +name\n    +owner\n  }\n  Platform <|-- Service",
  },
  {
    label: "Entity relationship",
    source: "erDiagram\n  TEAM ||--o{ PERSON : has\n  PERSON ||--o{ TODO : owns",
  },
  { label: "Pie", source: 'pie title Time spent\n  "Meetings" : 40\n  "Deep work" : 45\n  "Email" : 15' },
];

import { useMemo, useRef } from "react";
import ReactMarkdown, { defaultUrlTransform, type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { Diagram } from "./Diagram";

// Vault pages can hold text from emails and the web: raw HTML is never
// rendered (react-markdown's default) and only safe link schemes survive.
// Images are never loaded, only linked. [[Wiki links]] become links that open
// the page inside the app. ```mermaid blocks are drawn as diagrams.

export function stripFrontmatter(text: string): string {
  return text.replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n?/, "");
}

// Outside fenced code blocks only: a diagram's `A[[Step]]` is Mermaid, not a link.
function wikiLinks(text: string): string {
  let fence: string | null = null;
  return text
    .split("\n")
    .map((line) => {
      const m = line.match(/^ {0,3}(`{3,}|~{3,})/);
      if (fence) {
        if (m && m[1][0] === fence[0] && m[1].length >= fence.length && /^ {0,3}[`~]+\s*$/.test(line)) fence = null;
        return line;
      }
      if (m) {
        fence = m[1];
        return line;
      }
      return wikiLinksIn(line);
    })
    .join("\n");
}

function wikiLinksIn(text: string): string {
  return text.replace(/\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g, (_m, target: string, label?: string) => {
    const t = target.trim();
    return `[${(label ?? t).replace(/[[\]]/g, "")}](wiki:${encodeURIComponent(t)})`;
  });
}

// The text of a fenced code block if it is a Mermaid diagram, else null.
type HastNode = { type: string; tagName?: string; value?: string; properties?: { className?: unknown }; children?: HastNode[] };
export function mermaidSource(pre: HastNode | undefined): string | null {
  const code = pre?.children?.find((c) => c.type === "element");
  if (!code || code.tagName !== "code") return null;
  const cls = code.properties?.className;
  if (!Array.isArray(cls) || !cls.includes("language-mermaid")) return null;
  const text = (code.children ?? []).map((c) => c.value ?? "").join("");
  return text.replace(/\n$/, "");
}

export function Markdown({
  text,
  onWikiLink,
  onEditDiagram,
}: {
  text: string;
  onWikiLink?: (target: string) => void;
  // Shown on each diagram as an Edit button, with the diagram's source.
  onEditDiagram?: (source: string) => void;
}) {
  // The components stay the same between renders (the callbacks are read
  // through refs), so a diagram is not torn down and drawn again each time.
  const wikiRef = useRef(onWikiLink);
  wikiRef.current = onWikiLink;
  const editRef = useRef(onEditDiagram);
  editRef.current = onEditDiagram;
  const canEdit = !!onEditDiagram;
  const components = useMemo<Components>(
    () => ({
      pre: ({ node, children }) => {
        const source = mermaidSource(node as HastNode | undefined);
        if (source === null) return <pre>{children}</pre>;
        return <Diagram source={source} onEdit={canEdit ? () => editRef.current?.(source) : undefined} />;
      },
      // A remote image would load by itself and could carry data out in
      // its URL (the server's CSP blocks it too): show it as a link.
      img: ({ src, alt }) =>
        typeof src === "string" && src ? (
          <a href={src} target="_blank" rel="noreferrer noopener">
            [image{alt ? `: ${alt}` : ""}]
          </a>
        ) : (
          <span>[image{alt ? `: ${alt}` : ""}]</span>
        ),
      a: ({ href, children }) => {
        if (href?.startsWith("wiki:")) {
          const target = decodeURIComponent(href.slice(5));
          return (
            <a
              href="#"
              className="wikilink"
              onClick={(e) => {
                e.preventDefault();
                wikiRef.current?.(target);
              }}
            >
              {children}
            </a>
          );
        }
        return (
          <a href={href} target="_blank" rel="noreferrer noopener">
            {children}
          </a>
        );
      },
    }),
    [canEdit],
  );
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        urlTransform={(url) => (url.startsWith("wiki:") ? url : defaultUrlTransform(url))}
        components={components}
      >
        {wikiLinks(text.replace(/<!--[\s\S]*?-->/g, ""))}
      </ReactMarkdown>
    </div>
  );
}

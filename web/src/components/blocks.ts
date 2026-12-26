// A markdown page as a list of blocks (cells), for the block editor.
//
// Each block is the exact text of one top-level markdown element (a heading,
// a paragraph, a list, a table, a code block, a diagram...) plus the blank
// lines after it, so joining the blocks back gives the page byte for byte:
// untouched blocks never change, and the file stays plain markdown that
// Obsidian and any other editor read the same way.

import remarkGfm from "remark-gfm";
import remarkParse from "remark-parse";
import { unified } from "unified";

// edited marks a block the owner changed or added in this session.
export type Block = { text: string; gap: string; edited?: boolean };
export type Doc = { frontmatter: string; lead: string; blocks: Block[] };

const FRONTMATTER = /^---\r?\n[\s\S]*?\r?\n---\r?\n?/;
const parser = unified().use(remarkParse).use(remarkGfm);

function splitBody(body: string): { lead: string; blocks: Block[] } {
  const tree = parser.parse(body);
  const starts = tree.children
    .map((n) => n.position?.start.offset)
    .filter((o): o is number => typeof o === "number");
  if (starts.length === 0) return { lead: body, blocks: [] };
  const blocks: Block[] = starts.map((start, i) => {
    const chunk = body.slice(start, i + 1 < starts.length ? starts[i + 1] : body.length);
    const text = chunk.replace(/\s+$/, "");
    return { text, gap: chunk.slice(text.length) };
  });
  return { lead: body.slice(0, starts[0]), blocks };
}

export function splitDoc(page: string): Doc {
  const fm = page.match(FRONTMATTER)?.[0] ?? "";
  return { frontmatter: fm, ...splitBody(page.slice(fm.length)) };
}

export function joinDoc(doc: Doc): string {
  const blocks = doc.blocks.filter((b) => b.text.trim() !== "");
  let out = doc.frontmatter + doc.lead;
  blocks.forEach((b, i) => {
    // Untouched neighbours keep their exact gap. Next to an edited or new
    // block there must be a blank line, or the two could run together (a
    // paragraph followed by text joins it).
    const next = blocks[i + 1];
    let gap = b.gap;
    if (next && (b.edited || next.edited) && !/\n[ \t]*\n/.test(gap)) gap = "\n\n";
    if (!next && b.edited) gap = "\n";
    out += b.text + gap;
  });
  return out;
}

// After a block is edited its text may hold several elements (the owner
// typed a blank line): split the whole page again so each is its own block.
export function resplit(doc: Doc): Doc {
  return splitDoc(joinDoc(doc));
}

// ```mermaid fences: the diagram source of a block, or null if it isn't one.
// As CommonMark: the closing fence is the same character, at least as long,
// and a fence left open runs to the end. The language must be exactly
// "mermaid", as the page view draws.
const FENCE = /^(([`~])\2{2,})[ \t]*mermaid(?=[ \t\n])[^\n]*\n([\s\S]*?)(?:\n?\1\2*[ \t]*)?$/;
export function diagramOf(text: string): { fence: string; source: string } | null {
  const m = text.match(FENCE);
  if (!m || (m[2] === "`" && /`/.test(text.split("\n")[0].replace(/^`+/, "")))) return null;
  return { fence: m[1], source: m[3] };
}

// The block for a diagram. While it is being typed its trailing newlines are
// kept (so Enter at the end works); `trim` tidies it when the block is left.
export function diagramBlock(source: string, fence = "```", trim = true): string {
  // A longer fence if the source itself holds one.
  while (source.includes(fence)) fence += fence[0];
  const body = trim ? source.replace(/\n+$/, "") : source;
  return `${fence}mermaid\n${body}\n${fence}`;
}

// Link and footnote definitions ([x]: url, [^1]: text): a block that uses
// one renders with them, though they live in another block.
export function definitions(blocks: Block[]): string {
  return blocks
    .map((b) => b.text)
    .filter((t) => /^\[[^\]]+\]:\s/.test(t))
    .join("\n\n");
}

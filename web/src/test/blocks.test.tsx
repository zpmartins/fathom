import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

// Mermaid needs a real layout engine; the tests check the wiring only.
vi.mock("../components/mermaidRender", () => ({
  renderDiagram: vi.fn(async (src: string) =>
    src.includes("bad") ? { error: "Parse error on line 1" } : { svg: `<svg data-src="${src.length}"><text>drawn</text></svg>` },
  ),
  cachedDiagram: () => null,
  DIAGRAM_TEMPLATES: [{ label: "Flowchart", source: "flowchart LR\n  A --> B" }],
}));

import { BlockEditor } from "../components/BlockEditor";
import { Markdown } from "../components/Markdown";
import { diagramBlock, diagramOf, joinDoc, resplit, splitDoc } from "../components/blocks";

afterEach(cleanup);

const PAGE = `---
title: Atlas
tags: [platform]
---
# Atlas

Atlas is the data platform.
Owned by [[Ravi]].

- one
- two

\`\`\`mermaid
flowchart LR
  A --> B
\`\`\`

<!-- fathom:verified -->
| a | b |
|---|---|
| 1 | 2 |
`;

describe("blocks", () => {
  it("splits a page into blocks and joins it back byte for byte", () => {
    const doc = splitDoc(PAGE);
    expect(doc.frontmatter).toContain("title: Atlas");
    expect(doc.blocks.map((b) => b.text.split("\n")[0])).toEqual([
      "# Atlas",
      "Atlas is the data platform.",
      "- one",
      "```mermaid",
      "<!-- fathom:verified -->",
      "| a | b |",
    ]);
    expect(joinDoc(doc)).toBe(PAGE);
    for (const odd of ["", "no newline at end", "\n\n# lead blank\ntext right under\n", "a\r\n\r\nb\r\n"]) {
      expect(joinDoc(splitDoc(odd))).toBe(odd);
    }
  });

  it("keeps a blank line next to an edited block and splits it when it grows", () => {
    const doc = splitDoc("# H\ntext\n");
    doc.blocks[1] = { ...doc.blocks[1], text: "new text\n\nsecond", edited: true };
    expect(joinDoc(doc)).toBe("# H\n\nnew text\n\nsecond\n");
    expect(resplit(doc).blocks.map((b) => b.text)).toEqual(["# H", "new text", "second"]);
  });

  it("finds diagram blocks and writes them with a safe fence", () => {
    expect(diagramOf("```mermaid\ngraph LR\n  A-->B\n```")).toEqual({ fence: "```", source: "graph LR\n  A-->B" });
    expect(diagramOf("~~~~ mermaid\nx\n~~~~")?.source).toBe("x");
    expect(diagramOf("```python\nx\n```")).toBeNull();
    expect(diagramBlock("A\n```\n")).toBe("````mermaid\nA\n```\n````");
    // CommonMark fences: a longer close, an unclosed fence, the exact language.
    expect(diagramOf("```mermaid\nx\n`````")?.source).toBe("x");
    expect(diagramOf("```mermaid\nx\ny")?.source).toBe("x\ny");
    expect(diagramOf("```mermaid-js\nx\n```")).toBeNull();
    // Typing keeps a trailing newline until the block is left.
    const typed = diagramBlock("graph LR\n", "```", false);
    expect(diagramOf(typed)?.source).toBe("graph LR\n");
  });
});

describe("diagrams in pages", () => {
  it("draws mermaid blocks and offers to edit them", async () => {
    const edit = vi.fn();
    render(<Markdown text={"```mermaid\nflowchart LR\n  A --> B\n```\n\n```js\nx\n```"} onEditDiagram={edit} />);
    expect(await screen.findByText("drawn")).toBeTruthy();
    expect(screen.getAllByTestId("diagram")).toHaveLength(1);
    fireEvent.click(screen.getByText("✎ Edit diagram"));
    expect(edit).toHaveBeenCalledWith("flowchart LR\n  A --> B");
  });

  it("leaves [[...]] inside a diagram alone", async () => {
    const edit = vi.fn();
    render(<Markdown text={"See [[Atlas]].\n\n```mermaid\nflowchart LR\n  A[[Sub]] --> B\n```"} onEditDiagram={edit} />);
    expect(screen.getByText("Atlas").getAttribute("class")).toBe("wikilink");
    await screen.findByText("drawn");
    fireEvent.click(screen.getByText("✎ Edit diagram"));
    expect(edit).toHaveBeenCalledWith("flowchart LR\n  A[[Sub]] --> B");
  });

  it("shows the source and the reason when a diagram has a mistake", async () => {
    render(<Markdown text={"```mermaid\nbad diagram\n```"} />);
    expect(await screen.findByText(/This diagram has a mistake: Parse error/)).toBeTruthy();
    expect(screen.getByText("bad diagram")).toBeTruthy();
  });
});

describe("BlockEditor", () => {
  it("edits one block in place and keeps the rest of the page as it was", () => {
    const onChange = vi.fn();
    render(<BlockEditor text={PAGE} onChange={onChange} />);
    fireEvent.click(screen.getByText("Atlas is the data platform.", { exact: false }));
    const box = screen.getByLabelText("Block markdown") as HTMLTextAreaElement;
    expect(box.value).toBe("Atlas is the data platform.\nOwned by [[Ravi]].");
    fireEvent.change(box, { target: { value: "Atlas is **the** data platform." } });
    fireEvent.keyDown(box, { key: "Escape" });
    const out = onChange.mock.calls.at(-1)![0] as string;
    expect(out).toBe(PAGE.replace("Atlas is the data platform.\nOwned by [[Ravi]].", "Atlas is **the** data platform."));
    expect(screen.queryByLabelText("Block markdown")).toBeNull();
  });

  it("adds a diagram with the diagram editor and drops an empty new block", async () => {
    const onChange = vi.fn();
    render(<BlockEditor text={"# Plan\n"} onChange={onChange} />);
    const adds = screen.getAllByText("+ Diagram");
    fireEvent.click(adds[adds.length - 1]);
    const src = screen.getByLabelText("Diagram source");
    fireEvent.change(src, { target: { value: "flowchart LR\n  A --> B" } });
    expect(await screen.findByText("drawn")).toBeTruthy();
    fireEvent.click(screen.getByText("Done"));
    expect(onChange.mock.calls.at(-1)![0]).toBe("# Plan\n\n```mermaid\nflowchart LR\n  A --> B\n```\n");

    const texts = screen.getAllByText("+ Text");
    fireEvent.click(texts[texts.length - 1]);
    fireEvent.keyDown(screen.getByLabelText("Block markdown"), { key: "Escape" });
    expect(onChange.mock.calls.at(-1)![0]).toBe("# Plan\n\n```mermaid\nflowchart LR\n  A --> B\n```\n");
    expect(screen.getAllByTestId("cell")).toHaveLength(2);
  });

  it("opens the diagram it was asked for and moves and deletes blocks", () => {
    const onChange = vi.fn();
    render(<BlockEditor text={PAGE} onChange={onChange} openDiagram={"flowchart LR\n  A --> B"} />);
    expect((screen.getByLabelText("Diagram source") as HTMLTextAreaElement).value).toBe("flowchart LR\n  A --> B");
    fireEvent.click(screen.getByText("Done"));
    fireEvent.click(screen.getAllByLabelText("Delete block")[0]);
    expect(onChange.mock.calls.at(-1)![0]).not.toContain("# Atlas");
    fireEvent.click(screen.getAllByLabelText("Move block down")[0]);
    const out = onChange.mock.calls.at(-1)![0] as string;
    expect(out.indexOf("- one")).toBeLessThan(out.indexOf("Atlas is the data platform."));
    expect(out.startsWith("---\ntitle: Atlas")).toBe(true);
  });

  it("lets Enter at the end of a diagram start a new line", () => {
    const onChange = vi.fn();
    render(<BlockEditor text={"```mermaid\nflowchart LR\n```\n"} onChange={onChange} openDiagram="flowchart LR" />);
    const src = screen.getByLabelText("Diagram source") as HTMLTextAreaElement;
    fireEvent.change(src, { target: { value: "flowchart LR\n" } });
    expect(src.value).toBe("flowchart LR\n");
    fireEvent.change(src, { target: { value: "flowchart LR\n  A --> B\n\n" } });
    fireEvent.click(screen.getByText("Done"));
    expect(onChange.mock.calls.at(-1)![0]).toBe("```mermaid\nflowchart LR\n  A --> B\n```\n");
  });

  it("drops an empty new diagram when another block is deleted, and keeps Properties while emptied", () => {
    const onChange = vi.fn();
    render(<BlockEditor text={"---\na: 1\n---\none\n\ntwo\n"} onChange={onChange} />);
    const adds = screen.getAllByText("+ Diagram");
    fireEvent.click(adds[adds.length - 1]);
    fireEvent.click(screen.getAllByLabelText("Delete block")[0]);
    expect(onChange.mock.calls.at(-1)![0]).toBe("---\na: 1\n---\ntwo\n");
    fireEvent.click(screen.getByText("a: 1"));
    const props = screen.getByLabelText("Block markdown") as HTMLTextAreaElement;
    fireEvent.change(props, { target: { value: "" } });
    expect(screen.getByLabelText("Block markdown")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Block markdown"), { target: { value: "a: 2\n" } });
    expect((screen.getByLabelText("Block markdown") as HTMLTextAreaElement).value).toBe("a: 2\n");
    fireEvent.keyDown(screen.getByLabelText("Block markdown"), { key: "Escape" });
    expect(onChange.mock.calls.at(-1)![0]).toBe("---\na: 2\n---\ntwo\n");
  });

  it("renders a reference link with its definition from another block", () => {
    render(<BlockEditor text={"See [the spec][s].\n\n[s]: https://example.test/spec\n"} onChange={() => {}} />);
    expect(screen.getByText("the spec").closest("a")?.getAttribute("href")).toBe("https://example.test/spec");
  });

  it("Shift+Enter moves on to the next block", () => {
    render(<BlockEditor text={"one\n\ntwo\n"} onChange={() => {}} />);
    fireEvent.click(screen.getByText("one"));
    fireEvent.keyDown(screen.getByLabelText("Block markdown"), { key: "Enter", shiftKey: true });
    expect((screen.getByLabelText("Block markdown") as HTMLTextAreaElement).value).toBe("two");
  });
});

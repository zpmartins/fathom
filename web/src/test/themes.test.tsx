import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Themes } from "../components/Themes";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const theme = (over: object) => ({
  slug: "project-atlas",
  title: "Project Atlas and Tidepool",
  path: "wiki/themes/project-atlas.md",
  pages: 15,
  central: ["atlas", "tidepool"],
  last: "2026-12-13",
  open_todos: 8,
  new: false,
  ...over,
});

function serve(themes: unknown) {
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ themes, faded: [] }), { status: 200 }));
}

describe("Themes", () => {
  it("lists themes, centres the graph and opens a saved page", async () => {
    serve([theme({}), theme({ slug: "kelp", title: "Kelp and FinOps", new: true, open_todos: 0 })]);
    const show = vi.fn();
    const open = vi.fn();
    render(<Themes onShow={show} onOpenPage={open} />);
    fireEvent.click(await screen.findByText("Project Atlas and Tidepool"));
    expect(show).toHaveBeenCalledWith("project-atlas");
    expect(screen.getByText("15 pages · 8 open to-dos · last 2026-12-13")).toBeTruthy();
    expect(screen.getByText(/not saved yet/)).toBeTruthy();
    const opens = screen.getAllByText("Open the page");
    expect(opens.length).toBe(1);
    fireEvent.click(opens[0]);
    expect(open).toHaveBeenCalledWith("wiki/themes/project-atlas.md");
  });

  it("shows nothing without themes", async () => {
    serve([]);
    const { container } = render(<Themes onShow={() => {}} onOpenPage={() => {}} />);
    await new Promise((r) => setTimeout(r, 10));
    expect(container.textContent).toBe("");
  });
});

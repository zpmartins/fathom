import { cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Markdown, stripFrontmatter } from "../components/Markdown";

afterEach(cleanup);

describe("Markdown", () => {
  it("never renders raw HTML or loads images", () => {
    const { container } = render(
      <Markdown text={'<script>alert(1)</script><img src="x" onerror="alert(1)">\n\n![chart](https://evil.test/p.png?d=1)'} />,
    );
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    const link = container.querySelector('a[href="https://evil.test/p.png?d=1"]');
    expect(link?.textContent).toBe("[image: chart]");
    expect(link?.getAttribute("rel")).toContain("noopener");
  });

  it("drops unsafe link schemes", () => {
    const { container } = render(<Markdown text="[x](javascript:alert(1))" />);
    expect(container.innerHTML).not.toContain("javascript:");
  });

  it("opens wiki links inside the app", () => {
    const open = vi.fn();
    const { getByText } = render(<Markdown text="See [[Atlas Platform|Atlas]]." onWikiLink={open} />);
    fireEvent.click(getByText("Atlas"));
    expect(open).toHaveBeenCalledWith("Atlas Platform");
  });

  it("hides HTML comments and renders tables", () => {
    const { container } = render(<Markdown text={"<!-- hidden -->\n| a | b |\n|---|---|\n| 1 | 2 |"} />);
    expect(container.textContent).not.toContain("hidden");
    expect(container.querySelectorAll("td")).toHaveLength(2);
  });
});

describe("stripFrontmatter", () => {
  it("removes only a leading YAML block", () => {
    expect(stripFrontmatter("---\ntype: person\n---\n# Ana\n---\n")).toBe("# Ana\n---\n");
    expect(stripFrontmatter("# No front matter")).toBe("# No front matter");
  });
});

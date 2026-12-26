import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PublishCard } from "../components/PublishCard";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const pre = {
  available: true,
  why: null,
  page: "wiki/initiatives/kelp.md",
  title: "Kelp: status",
  body: "# Kelp: status\n\n**Status:** Red\n",
  target: "creates a page in ENG",
  ready: true,
};

describe("PublishCard", () => {
  it("shows the exact text, then publishes it", async () => {
    const posts: unknown[] = [];
    vi.stubGlobal("fetch", async (_url: string, init: RequestInit) => {
      if (init.method === "POST") {
        posts.push(JSON.parse(String(init.body)));
        return new Response(JSON.stringify({ result: "created page 4242" }), { status: 200 });
      }
      return new Response(JSON.stringify(pre), { status: 200 });
    });
    render(<PublishCard page="wiki/initiatives/kelp.md" />);
    fireEvent.click(await screen.findByText("Publish status…"));
    expect(await screen.findByText(/\*\*Status:\*\* Red/)).toBeTruthy();
    fireEvent.click(screen.getByText("Publish"));
    expect(await screen.findByText("Done: created page 4242.")).toBeTruthy();
    expect(posts[0]).toEqual({ page: "wiki/initiatives/kelp.md", body: pre.body });
  });

  it("is hidden without a connection", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ ...pre, available: false }), { status: 200 }));
    const { container } = render(<PublishCard page="wiki/initiatives/kelp.md" />);
    await waitFor(() => expect(container.innerHTML).toBe(""));
  });
});

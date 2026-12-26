import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { WaitingOn } from "../components/WaitingOn";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const people = [
  {
    owner: "Bob Lee",
    page: "wiki/people/bob-lee.md",
    overdue: 1,
    nudge: "Hi Bob, any news on Send the plan? Thanks!",
    items: [{ id: "0002", text: "Send the plan", due: "2026-12-01", overdue: true, path: "wiki/meetings/2026-11-02-sync.md", since: "2026-11-02" }],
  },
  {
    owner: "Carla",
    page: null,
    overdue: 0,
    nudge: "Hi Carla, any news on Book the room? Thanks!",
    items: [{ id: "0004", text: "Book the room", due: null, overdue: false, path: "wiki/inbox.md", since: null }],
  },
];

describe("WaitingOn", () => {
  it("asks who you are, saves it and lists what others owe you", async () => {
    let me: string[] = [];
    const calls: { url: string; body: unknown }[] = [];
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      const body = init.body ? JSON.parse(String(init.body)) : undefined;
      calls.push({ url, body });
      if (url === "/api/me") me = body.names;
      return new Response(JSON.stringify(url === "/api/me" ? { me } : { me, people: me.length ? people : [] }), { status: 200 });
    });
    const writeText = vi.fn(async () => {});
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    const pages: string[] = [];
    render(<WaitingOn onOpenPage={(p) => pages.push(p)} filter="" />);
    fireEvent.change(await screen.findByLabelText("Your names"), { target: { value: "Ana Silva, Ana" } });
    fireEvent.click(screen.getByText("Save"));
    expect(await screen.findByText("Send the plan")).toBeTruthy();
    expect(calls.find((c) => c.url === "/api/me")!.body).toEqual({ names: ["Ana Silva", "Ana"] });
    expect(screen.getByText(/asked 2026-11-02/)).toBeTruthy();
    fireEvent.click(screen.getAllByText("Copy a nudge")[0]);
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("Hi Bob, any news on Send the plan? Thanks!"));
    expect(screen.getByText("Copied")).toBeTruthy();
    fireEvent.click(screen.getByText("Bob Lee"));
    expect(pages).toEqual(["wiki/people/bob-lee.md"]);
  });

  it("filters by text", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ me: ["Ana"], people }), { status: 200 }));
    render(<WaitingOn onOpenPage={() => {}} filter="room" />);
    expect(await screen.findByText("Book the room")).toBeTruthy();
    expect(screen.queryByText("Send the plan")).toBeNull();
  });
});

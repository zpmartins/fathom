import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Logged, WorklogData, WorklogEntry } from "../api";
import { CaptureBox } from "../components/CaptureBox";
import { WorklogCard } from "../components/worklog";
import { NAMES } from "../naming";
import { Worklog } from "../screens/Worklog";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const written: WorklogEntry = {
  kind: "note",
  day: "2026-12-10",
  time: "09:30",
  at: "2026-12-10T09:30:00",
  minutes: 45,
  id: "ab12",
  sha: null,
  thread: null,
  path: "wiki/worklog/2026-12-10.md",
  parts: [
    { text: "Checked the rollout with " },
    { text: "Ana", path: "wiki/people/ana-silva.md", type: "person" },
    { text: " of the project " },
    { text: "billing", path: "wiki/platforms/billing.md", type: "platform" },
  ],
  text: "Checked the rollout with Ana of the project billing",
  people: ["ana-silva"],
  initiatives: [],
  platforms: ["billing"],
};
const chat: WorklogEntry = {
  ...written,
  kind: "chat",
  time: "11:02",
  at: "2026-12-10T11:02:00",
  minutes: null,
  id: null,
  thread: "t-1",
  path: null,
  parts: [{ text: "Asked Fathom: what changed on Atlas?" }],
  text: "Asked Fathom: what changed on Atlas?",
};

function data(entries: WorklogEntry[]): WorklogData {
  return {
    start: "2026-12-07",
    end: "2026-12-13",
    today: "2026-12-11",
    entries,
    days: ["07", "08", "09", "10", "11", "12", "13"].map((d) => ({
      day: `2026-12-${d}`,
      entries: d === "10" ? entries.length : 0,
      written: d === "10" ? 1 : 0,
      minutes: d === "10" ? 45 : 0,
    })),
  };
}

const pages = {
  people: [{ stem: "ana-silva", title: "Ana Silva", path: "wiki/people/ana-silva.md" }],
  initiatives: [],
  platforms: [{ stem: "billing", title: "billing", path: "wiki/platforms/billing.md" }],
};

describe("Worklog", () => {
  it("shows the week, opens pages and chats, filters and removes a written line", async () => {
    const calls: { url: string; method: string }[] = [];
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      calls.push({ url, method: init.method ?? "GET" });
      if (url.startsWith("/api/worklog/pages")) return new Response(JSON.stringify(pages));
      if (init.method === "DELETE") return new Response(JSON.stringify({ removed: "ab12", commit: "x" }));
      return new Response(JSON.stringify(data([written, chat])));
    });
    const opened: string[] = [];
    const threads: string[] = [];
    render(<Worklog onOpenPage={(p) => opened.push(p)} onOpenThread={(t) => threads.push(t)} />);
    expect(await screen.findByText("Ana")).toBeTruthy();
    expect(screen.getByText("Asked Fathom: what changed on Atlas?")).toBeTruthy();
    expect(screen.getAllByText("45m").length).toBeGreaterThan(0);
    fireEvent.click(screen.getByText("Ana"));
    expect(opened).toEqual(["wiki/people/ana-silva.md"]);
    fireEvent.click(screen.getByText("open chat"));
    expect(threads).toEqual(["t-1"]);

    await screen.findByRole("option", { name: "Ana Silva" });
    fireEvent.change(screen.getByLabelText("Person"), { target: { value: "ana-silva" } });
    await waitFor(() => expect(calls.some((c) => c.url.includes("person=ana-silva"))).toBe(true));

    fireEvent.click(screen.getByText("remove"));
    fireEvent.click(screen.getByText("remove it"));
    await waitFor(() =>
      expect(calls).toContainEqual({ url: "/api/worklog/2026-12-10/ab12", method: "DELETE" }),
    );
  });

  it("starts from the filter it is opened with", async () => {
    const urls: string[] = [];
    vi.stubGlobal("fetch", async (url: string) => {
      urls.push(url);
      if (url.startsWith("/api/worklog/pages")) return new Response(JSON.stringify(pages));
      return new Response(JSON.stringify(data([])));
    });
    render(<Worklog initialFilter={{ platform: "billing" }} onOpenPage={() => {}} onOpenThread={() => {}} />);
    expect(await screen.findByText(/Nothing logged about this/)).toBeTruthy();
    expect(urls.some((u) => u.includes("platform=billing"))).toBe(true);
  });
});

describe("WorklogCard", () => {
  it("lists the newest entries first and opens the worklog with its filter", async () => {
    vi.stubGlobal("fetch", async (url: string) => {
      expect(url).toContain("initiative=atlas");
      return new Response(JSON.stringify(data([written, chat])));
    });
    const opened: unknown[] = [];
    render(
      <WorklogCard
        filter={{ initiative: "atlas" }}
        title="Atlas"
        n={NAMES.plain}
        onOpenPage={() => {}}
        onOpenWorklog={(f) => opened.push(f)}
      />,
    );
    await screen.findByText("Asked Fathom: what changed on Atlas?");
    const items = screen.getAllByRole("listitem");
    expect(items[0].textContent).toContain("Asked Fathom");
    expect(items[1].textContent).toContain("Checked the rollout");
    fireEvent.click(screen.getByText("Open worklog"));
    expect(opened).toEqual([{ initiative: "atlas" }]);
  });
});

describe("CaptureBox worklog", () => {
  it("previews the names a line links, then logs it", async () => {
    const bodies: { url: string; body: unknown }[] = [];
    const logged: Logged = {
      id: "cd34",
      day: "2026-12-10",
      time: null,
      minutes: 60,
      path: "wiki/worklog/2026-12-10.md",
      commit: "abc",
      parts: [{ text: "Checked billing" }],
      linked: [{ path: "wiki/people/ana-silva.md", stem: "ana-silva", title: "Ana Silva", type: "person" }],
      unknown: [{ kind: "platform", name: "Zephyr" }],
    };
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      const body = JSON.parse(String(init.body));
      bodies.push({ url, body });
      if (url === "/api/worklog/preview") return new Response(JSON.stringify(logged));
      return new Response(
        JSON.stringify({ kind: "log", text: "Checked with Ana", owner: null, due: null, id: "cd34", log: logged }),
      );
    });
    render(<CaptureBox onClose={() => {}} />);
    fireEvent.click(screen.getByText("Worklog"));
    const box = screen.getByLabelText("What to capture");
    fireEvent.change(box, { target: { value: "checked with Ana of the project Zephyr yesterday for 1h" } });
    expect(await screen.findByText("Ana Silva", {}, { timeout: 2000 })).toBeTruthy();
    expect(screen.getByText(/Zephyr\?/)).toBeTruthy();
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await screen.findByText(/Worklog: Checked with Ana/)).toBeTruthy();
    expect(bodies.at(-1)).toEqual({
      url: "/api/capture",
      body: { text: "checked with Ana of the project Zephyr yesterday for 1h", kind: "log" },
    });
  });
});

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { NAMES, setNaming } from "../naming";
import { Dashboard } from "../screens/Dashboard";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  setNaming("plain");
});

const guild = {
  stem: "architecture-guild",
  title: "Architecture guild",
  path: "wiki/communities/architecture-guild.md",
  purpose: "Share and agree architecture practice across the teams",
  phase: "active",
  format: "Community of practice",
  cadence: "Every other Thursday, 15:00",
  members: [
    { person: "Ana Silva", role: "host, Sponsor", host: true },
    { person: "Bob Lee", role: "Note taker" },
  ],
  topics: ["ADRs"],
  channels: ["Chat: #arch-guild"],
  last_met: "2026-12-03",
  meetings: [{ stem: "2026-12-03-architecture-guild", date: "2026-12-03", title: "Guild, December" }],
  open_tasks: 1,
  tasks: {
    done: [],
    open: [
      {
        id: "ar01",
        text: "Draft the ADR template",
        done: false,
        owner: "Bob Lee",
        due: "2026-12-01",
        path: "wiki/communities/architecture-guild.md",
        initiatives: [],
        platforms: [],
        communities: ["architecture-guild"],
      },
    ],
  },
};

const dash = {
  today: "2026-12-10",
  initiatives: [],
  platforms: [],
  communities: [guild],
  history: { dates: [], overall: [], initiatives: {}, platforms: {} },
};

function stub() {
  vi.stubGlobal("fetch", async (url: string) => {
    if (url.startsWith("/api/dashboard")) return new Response(JSON.stringify(dash));
    if (url.startsWith("/api/files")) return new Response(JSON.stringify({ files: [], max_bytes: 1, readable: [] }));
    return new Response(JSON.stringify({ start: "", end: "", today: "", entries: [], days: [] }));
  });
}

describe("naming", () => {
  it("calls communities groups, communities or guilds", () => {
    expect([NAMES.plain.communities, NAMES.formal.communities, NAMES.nautical.communities]).toEqual([
      "Groups",
      "Communities",
      "Guilds",
    ]);
  });
});

describe("communities on the dashboard", () => {
  it("lists them on the overview, even with no initiatives, and opens one", async () => {
    setNaming("nautical");
    stub();
    const opened: string[] = [];
    render(<Dashboard onOpenPage={(p) => opened.push(p)} />);
    expect(await screen.findByRole("heading", { name: "Guilds" })).toBeTruthy();
    expect(screen.getByText("Gathers: Every other Thursday, 15:00")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Architecture guild/ }));
    expect(await screen.findByText("Share and agree architecture practice across the teams")).toBeTruthy();
    expect(screen.getByText(/Guildmaster: Ana Silva/)).toBeTruthy();
    expect(screen.getByText("Guildmaster, Sponsor")).toBeTruthy();
    expect(screen.getByText("Draft the ADR template")).toBeTruthy();
    expect(screen.getByText(/1 overdue/)).toBeTruthy();
    fireEvent.click(screen.getByText("Guild, December"));
    expect(opened).toEqual(["wiki/meetings/2026-12-03-architecture-guild.md"]);
  });
});

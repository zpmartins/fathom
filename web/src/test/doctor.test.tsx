import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Doctor, groups, verdict, type DoctorData } from "../screens/settings/Doctor";

const offline: DoctorData = {
  connect: false,
  summary: { ok: 1, warn: 1, fail: 1, info: 0, ready: false },
  checks: [
    { id: "vault", group: "Setup", title: "Vault", status: "ok", detail: "~/Knowledge, 40 pages", fix: "" },
    {
      id: "model:main",
      group: "Models",
      title: "Model main",
      status: "fail",
      detail: "its key ANTHROPIC_API_KEY is not set",
      fix: "fathom secret set ANTHROPIC_API_KEY",
    },
    { id: "budget", group: "Models", title: "Monthly budget", status: "warn", detail: "no monthly cap", fix: "Settings → Usage" },
  ],
};
const connected: DoctorData = {
  connect: true,
  summary: { ok: 2, warn: 0, fail: 0, info: 0, ready: true },
  checks: [
    { id: "vault", group: "Setup", title: "Vault", status: "ok", detail: "", fix: "" },
    { id: "connect:main", group: "Connections", title: "Model main answers", status: "ok", detail: "key accepted", fix: "" },
  ],
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Setup check", () => {
  it("groups checks in order and words the verdict", () => {
    expect(groups(offline.checks).map(([g, cs]) => [g, cs.length])).toEqual([
      ["Setup", 1],
      ["Models", 2],
    ]);
    expect(verdict(offline.summary)).toEqual({ level: "fail", text: "Not ready: 1 thing needs fixing first." });
    expect(verdict({ ...offline.summary, fail: 0, ready: true }).text).toBe("Ready, with 1 warning.");
    expect(verdict(connected.summary).text).toBe("Ready for a real run.");
    expect(verdict({ ...connected.summary, dummy: true }).text).toMatch(/^Ready to try in dummy mode/);
  });

  it("shows fixes, and checks connections only when asked", async () => {
    const urls: string[] = [];
    vi.stubGlobal("fetch", async (url: string) => {
      urls.push(url);
      return new Response(JSON.stringify(url.includes("connect=true") ? connected : offline), { status: 200 });
    });
    render(<Doctor />);
    expect(await screen.findByText("Not ready: 1 thing needs fixing first.")).toBeTruthy();
    expect(screen.getByText("→ fathom secret set ANTHROPIC_API_KEY")).toBeTruthy();
    expect(urls).toEqual(["/api/doctor"]);
    fireEvent.click(screen.getByRole("button", { name: "Check connections too" }));
    expect(await screen.findByText("Ready for a real run.")).toBeTruthy();
    expect(screen.getByText("Model main answers")).toBeTruthy();
    expect(urls).toEqual(["/api/doctor", "/api/doctor?connect=true"]);
  });
});

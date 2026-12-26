import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CaptureReview } from "../components/CaptureReview";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const item = {
  id: "c-1a2b3c4d",
  text: "Ask Ana about the budget @Ana by friday",
  subject: "[fathom] Ask Ana about the budget @Ana by friday",
  sender: "zm@brightwater.example",
  written: "2026-12-18T08:30:00",
  created: "2026-12-18T08:40:00+00:00",
  status: "pending",
  result: null,
  edited: false,
  preview: { kind: "todo", text: "Ask Ana about the budget", owner: "Ana", due: "2026-12-18" },
};

function serve(pending: unknown[], answer: unknown) {
  const calls: { url: string; method: string; body: unknown }[] = [];
  let left = [...pending];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init.method ?? "GET";
    calls.push({ url, method, body: init.body ? JSON.parse(String(init.body)) : undefined });
    if (method === "POST") {
      left = [];
      return new Response(JSON.stringify(answer), { status: 200 });
    }
    return new Response(JSON.stringify({ pending: left }), { status: 200 });
  });
  return calls;
}

describe("CaptureReview", () => {
  it("shows nothing when nothing waits", async () => {
    serve([], {});
    const { container } = render(<CaptureReview />);
    await waitFor(() => expect(container.innerHTML).toBe(""));
  });

  it("lists a waiting capture and accepts it", async () => {
    const calls = serve([item], { ...item, status: "accepted", result: "to-do: Ask Ana about the budget" });
    const changed = vi.fn();
    render(<CaptureReview onChanged={changed} />);
    expect(await screen.findByText("Ask Ana about the budget")).toBeTruthy();
    expect(screen.getByText("To-do")).toBeTruthy();
    expect(screen.getByText(/owner Ana/)).toBeTruthy();
    fireEvent.click(screen.getByText("Accept"));
    expect(await screen.findByText("Filed to-do: Ask Ana about the budget")).toBeTruthy();
    const post = calls.find((c) => c.method === "POST");
    expect(post?.url).toContain("/capture/review/c-1a2b3c4d");
    expect(post?.body).toEqual({ decision: "accept" });
    await waitFor(() => expect(changed).toHaveBeenCalled());
  });

  it("names the files a capture holds", async () => {
    serve([{ ...item, files: ["quote.pdf", "plan.xlsx"] }], {});
    render(<CaptureReview />);
    expect(await screen.findByText(/quote.pdf, plan.xlsx/)).toBeTruthy();
    expect(screen.getByText(/kept in the vault if you accept, deleted if you reject/)).toBeTruthy();
  });

  it("shows an event with when, and adds it to the calendar", async () => {
    const ev = { ...item, text: "event: Lunch with Ana friday 12:30", preview: { kind: "event", text: "Lunch with Ana", when: "Fri 2026-12-25 12:30–13:00" } };
    const calls = serve([ev], { ...ev, status: "accepted", result: "event: Lunch with Ana, Fri 2026-12-25 12:30–13:00; added to the calendar (calendar)" });
    render(<CaptureReview />);
    expect(await screen.findByText("Event")).toBeTruthy();
    expect(screen.getByText(/Fri 2026-12-25 12:30–13:00 · added to your calendar only when you press Add to calendar/)).toBeTruthy();
    fireEvent.click(screen.getByText("Add to calendar"));
    expect(await screen.findByText(/added to the calendar \(calendar\)/)).toBeTruthy();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ decision: "accept" });
  });

  it("says why an event cannot be added yet", async () => {
    serve([{ ...item, text: "event: Birthday friday", preview: { kind: "event", text: "Birthday friday", problem: "say when it starts" } }], {});
    render(<CaptureReview />);
    expect(await screen.findByText(/Cannot add it yet: say when it starts/)).toBeTruthy();
  });

  it("accepts an edited text", async () => {
    const calls = serve([item], { ...item, status: "accepted", edited: true, result: "note: budget idea" });
    render(<CaptureReview />);
    fireEvent.click(await screen.findByText("Edit"));
    const box = screen.getByLabelText("Edit c-1a2b3c4d") as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: "note: budget idea" } });
    fireEvent.click(screen.getByText("Accept edited"));
    expect(await screen.findByText("Filed note: budget idea")).toBeTruthy();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ decision: "accept", text: "note: budget idea" });
  });

  it("rejects one", async () => {
    const calls = serve([item], { ...item, status: "rejected", result: "Not filed." });
    render(<CaptureReview />);
    fireEvent.click(await screen.findByText("Reject"));
    expect(await screen.findByText(`Rejected: ${item.subject}`)).toBeTruthy();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ decision: "reject" });
  });
});

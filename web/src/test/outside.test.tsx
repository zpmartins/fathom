import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { InterruptSummary } from "../components/AnswerForm";
import type { Interrupt } from "../api";

afterEach(cleanup);

const intr = (payload: Record<string, unknown>): Interrupt => ({
  thread_id: "t1",
  id: "i1",
  kind: "approval",
  payload: { tool: "send_mail", args: { to: "x@example.com" }, ...payload },
});

describe("outside-content notice", () => {
  it("names the outside sources the conversation read", () => {
    render(<InterruptSummary intr={intr({ always: false, outside: ["MCP server mail", "system desk"] })} />);
    expect(screen.getByRole("note").textContent).toContain("Outside content was read in this conversation");
    expect(screen.getByText("MCP server mail")).toBeTruthy();
    expect(screen.getByText("system desk")).toBeTruthy();
  });

  it("shows nothing when no outside content was read", () => {
    render(<InterruptSummary intr={intr({ always: true })} />);
    expect(screen.queryByRole("note")).toBeNull();
  });
});

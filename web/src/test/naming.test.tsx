import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getNaming, setNaming, setOwnStyles, useNames, type NamesData, type OwnStyle } from "../naming";
import { NamingStyles } from "../screens/settings/NamingStyles";

let state: NamesData;
let sent: { method: string; url: string; body: Record<string, unknown> | null }[];

function Shown() {
  return <output>{useNames().platforms}</output>;
}

beforeEach(() => {
  localStorage.clear();
  setOwnStyles([]);
  state = { styles: [], errors: [], folder: "/home/me/.fathom/names" };
  sent = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init.method ?? "GET";
    const body = init.body ? JSON.parse(init.body as string) : null;
    sent.push({ method, url, body });
    let out: unknown = state;
    if (method === "POST") {
      const made: OwnStyle = { hint: "", picture: null, ...body, id: "space" };
      state = { ...state, styles: [...state.styles, made] };
      out = made;
    } else if (method === "PUT") {
      const saved = { ...body, id: "space" } as OwnStyle;
      state = { ...state, styles: [saved] };
      out = saved;
    } else if (method === "DELETE") {
      state = { ...state, styles: [] };
      out = { deleted: "space" };
    }
    return new Response(JSON.stringify(out), { status: 200 });
  });
});

afterEach(() => {
  cleanup();
  setOwnStyles([]);
  setNaming("plain");
  vi.unstubAllGlobals();
});

describe("own naming styles", () => {
  it("makes one from the style on screen and uses it at once", async () => {
    render(<><NamingStyles /><Shown /></>);
    fireEvent.click(await screen.findByRole("button", { name: "New style" }));
    fireEvent.change(screen.getByLabelText(/Style name/), { target: { value: "Space" } });
    const platforms = screen.getByLabelText("Platforms") as HTMLInputElement;
    expect(platforms.placeholder).toBe("Projects"); // what it is if left empty
    fireEvent.change(platforms, { target: { value: " Stations " } });
    fireEvent.change(screen.getByLabelText("Health: Off track"), { target: { value: "Lost" } });
    fireEvent.click(screen.getByRole("button", { name: "Save and use" }));
    await waitFor(() => expect(getNaming()).toBe("space"));
    expect(sent.find((s) => s.method === "POST")?.body).toEqual({
      title: "Space", hint: "", base: "plain", picture: null, words: { platforms: "Stations", status: { red: "Lost" } },
    });
    expect(screen.getByRole("status").textContent).toBe("Stations");
  });

  it("edits one, emptying a word to go back to the base", async () => {
    state.styles = [{ id: "space", title: "Space", hint: "", base: "plain", picture: null, words: { platforms: "Stations", task: "Step" } }];
    render(<NamingStyles />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Space" }));
    fireEvent.change(screen.getByLabelText("Task"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent.find((s) => s.method === "PUT")?.body?.words).toEqual({ platforms: "Stations" }));
  });

  it("deleting the one in use goes back to plain", async () => {
    state.styles = [{ id: "space", title: "Space", hint: "", base: "plain", picture: null, words: { platforms: "Stations" } }];
    vi.stubGlobal("confirm", () => true);
    render(<><NamingStyles /><Shown /></>);
    fireEvent.click(await screen.findByRole("button", { name: /^Space/ }));
    expect(screen.getByRole("status").textContent).toBe("Stations");
    fireEvent.click(screen.getByRole("button", { name: "Delete Space" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Edit Space" })).toBeNull());
    expect(screen.getByRole("status").textContent).toBe("Projects");
    expect(localStorage.getItem("fathom-naming")).toBeNull();
  });

  it("names a file that does not work, with the reason", async () => {
    state.errors = [{ file: "bad.yaml", error: "the style needs a title" }];
    render(<NamingStyles />);
    const box = (await screen.findByText("bad.yaml")).closest(".error") as HTMLElement;
    expect(within(box).getByText(/is not used: the style needs a title/)).toBeTruthy();
  });
});

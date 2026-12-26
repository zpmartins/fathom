import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { applyPalette, getPalette, PALETTES, PALETTE_INFO, setPalette } from "../palette";
import { getTheme, isDark, setTheme, toggleDark } from "../theme";

const root = document.documentElement;

beforeEach(() => {
  localStorage.clear();
  root.removeAttribute("data-palette");
  root.removeAttribute("data-theme");
});
afterEach(() => vi.unstubAllGlobals());

describe("colour themes", () => {
  it("defaults to ocean with no attribute", () => {
    expect(getPalette()).toBe("ocean");
    applyPalette();
    expect(root.hasAttribute("data-palette")).toBe(false);
  });

  it("saves the choice and sets it on <html>", () => {
    setPalette("forest");
    expect(localStorage.getItem("fathom-palette")).toBe("forest");
    expect(root.getAttribute("data-palette")).toBe("forest");
    setPalette("ocean");
    expect(localStorage.getItem("fathom-palette")).toBeNull();
    expect(root.hasAttribute("data-palette")).toBe(false);
  });

  it("ignores an unknown saved value", () => {
    localStorage.setItem("fathom-palette", "neon");
    expect(getPalette()).toBe("ocean");
  });

  it("has a block in palettes.css for every theme but ocean, with light and dark values", () => {
    const css = readFileSync(join(process.cwd(), "src/palettes.css"), "utf8");
    for (const p of PALETTES) {
      expect(PALETTE_INFO[p].light).toHaveLength(3);
      expect(PALETTE_INFO[p].dark).toHaveLength(3);
      if (p === "ocean") continue;
      const block = css.match(new RegExp(`data-palette="${p}"\\]\\s*\\{([^}]*)\\}`))?.[1] ?? "";
      expect(block, p).toContain("--tide: light-dark(");
      // the card swatches match the CSS: top bar, accent, page
      expect(block).toContain(`--deep: light-dark(${PALETTE_INFO[p].light[0]}, ${PALETTE_INFO[p].dark[0]})`);
      expect(block).toContain(`--tide: light-dark(${PALETTE_INFO[p].light[1]}, ${PALETTE_INFO[p].dark[1]})`);
      expect(block).toContain(`--paper: light-dark(${PALETTE_INFO[p].light[2]}, ${PALETTE_INFO[p].dark[2]})`);
      // every value names both modes
      for (const line of block.split(";").map((l) => l.trim()).filter(Boolean)) {
        expect(line, `${p}: ${line}`).toMatch(/^--[\w-]+: light-dark\(#[0-9a-f]{6}, #[0-9a-f]{6}\)$/);
      }
    }
  });
});

describe("quick light/dark switch", () => {
  const system = (dark: boolean) =>
    vi.stubGlobal("matchMedia", (q: string) => ({
      matches: dark && q.includes("dark"),
      addEventListener() {},
      removeEventListener() {},
    }));

  it("flips light and dark", () => {
    setTheme("light");
    toggleDark();
    expect(getTheme()).toBe("dark");
    expect(root.getAttribute("data-theme")).toBe("dark");
    toggleDark();
    expect(getTheme()).toBe("light");
  });

  it("from system, picks the opposite of what the system shows", () => {
    system(true);
    expect(isDark("system")).toBe(true);
    toggleDark();
    expect(getTheme()).toBe("light");
    setTheme("system");
    system(false);
    toggleDark();
    expect(getTheme()).toBe("dark");
  });
});

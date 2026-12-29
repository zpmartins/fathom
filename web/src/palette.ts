// Colour themes: the accent and tints laid over light or dark mode. Kept in
// localStorage and applied as <html data-palette="...">; with no attribute the
// default (Ocean) colours in style.css apply. palettes.css holds the colours,
// each written once with light-dark() so it follows the light/dark choice.

import { useSyncExternalStore } from "react";

export type Palette = "ocean" | "forest" | "sunset" | "twilight" | "graphite" | "starfield" | "old-map" | "black-flag";
const KEY = "fathom-palette";
export const PALETTES: Palette[] = ["ocean", "forest", "sunset", "twilight", "graphite", "starfield", "old-map", "black-flag"];

// Label, hint and three swatches (top bar, accent, page) for light and dark,
// shown on the cards in Settings → Appearance. Keep in step with palettes.css.
export const PALETTE_INFO: Record<Palette, { label: string; hint: string; light: string[]; dark: string[] }> = {
  ocean: {
    label: "Ocean",
    hint: "Deep navy and sea blue (the default)",
    light: ["#0f2a43", "#1f6f8b", "#f6f4ef"],
    dark: ["#07111c", "#5bb8d6", "#0d1621"],
  },
  forest: {
    label: "Forest",
    hint: "Pine green and moss",
    light: ["#1c3324", "#4a7424", "#f3f4ec"],
    dark: ["#09130c", "#a5cf6a", "#0c150f"],
  },
  sunset: {
    label: "Sunset",
    hint: "Dusky plum and rose",
    light: ["#3b1d33", "#b13f6a", "#faf3ee"],
    dark: ["#150a12", "#f08db0", "#170f15"],
  },
  twilight: {
    label: "Twilight",
    hint: "Indigo and violet",
    light: ["#231c45", "#6a4fc0", "#f4f3f8"],
    dark: ["#0c0a1a", "#b4a2f2", "#100e1d"],
  },
  graphite: {
    label: "Graphite",
    hint: "Quiet greys, no colour cast",
    light: ["#25292e", "#4a5563", "#f4f4f3"],
    dark: ["#0b0c0e", "#c3cad3", "#111214"],
  },
  starfield: {
    label: "Starfield",
    hint: "Black space and yellow; goes with the Galaxy names",
    light: ["#15161c", "#7a5c00", "#f5f5f2"],
    dark: ["#000000", "#ffd23f", "#08090d"],
  },
  "old-map": {
    label: "Old map",
    hint: "Parchment and russet ink; goes with the Epic quest names",
    light: ["#3a2a1a", "#8a4a1c", "#f4ead3"],
    dark: ["#110c06", "#e2a56c", "#19130b"],
  },
  "black-flag": {
    label: "Black flag",
    hint: "Lagoon, sand and black sails; goes with the Pirates names",
    light: ["#1c1a1a", "#0b6e6a", "#f7f1e2"],
    dark: ["#0a0909", "#4fd0c5", "#100f0e"],
  },
};

export function getPalette(): Palette {
  const p = localStorage.getItem(KEY) as Palette | null;
  return p && PALETTES.includes(p) ? p : "ocean";
}

export function applyPalette(p: Palette = getPalette()): void {
  if (p === "ocean") document.documentElement.removeAttribute("data-palette");
  else document.documentElement.setAttribute("data-palette", p);
}

const listeners = new Set<() => void>();

export function setPalette(p: Palette): void {
  if (p === "ocean") localStorage.removeItem(KEY);
  else localStorage.setItem(KEY, p);
  applyPalette(p);
  listeners.forEach((l) => l());
}

// The current colour theme, shared by every component that shows or changes it.
export function usePalette(): Palette {
  return useSyncExternalStore((l) => {
    listeners.add(l);
    return () => listeners.delete(l);
  }, getPalette);
}

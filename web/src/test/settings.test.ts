import { beforeEach, describe, expect, it } from "vitest";
import { getNaming, lower, NAMES, namesOf, NAMING_STYLES, setNaming, setOwnStyles, type OwnStyle } from "../naming";
import { sceneOf } from "../components/mapscenes";
import { WORD_GROUPS } from "../screens/settings/NamingStyles";
import { describeCron } from "../screens/settings/Schedules";

describe("describeCron", () => {
  it.each([
    ["0 7 * * 1-5", "at 07:00 on weekdays"],
    ["30 6 * * *", "at 06:30 every day"],
    ["0 16 * * 5", "at 16:00 on Fridays"],
    ["0 9 * * 0", "at 09:00 on Sundays"],
    ["0 9 * * 7", "at 09:00 on Sundays"],
    ["*/30 * * * *", "every 30 minutes, every day"],
    ["0 9-18 * * 1-5", "hourly from 9:00 to 18:00, on weekdays"],
    ["0 10 * * 0,6", "at 10:00 at weekends"],
  ])("%s reads as %s", (cron, text) => {
    expect(describeCron(cron)).toBe(text);
  });

  it("gives up on shapes it does not know", () => {
    expect(describeCron("0 0 1 * *")).toBeNull();
    expect(describeCron("0 7 * * 1,3")).toBeNull();
    expect(describeCron("nonsense")).toBeNull();
  });
});

describe("naming", () => {
  beforeEach(() => localStorage.clear());

  it("every style names everything", () => {
    const keys = (o: object): string[] =>
      Object.entries(o).flatMap(([k, v]) => (typeof v === "object" ? keys(v).map((s) => `${k}.${s}`) : [k]));
    const formal = keys(NAMES.formal).sort();
    for (const style of NAMING_STYLES) {
      expect(keys(NAMES[style]).sort()).toEqual(formal);
      for (const k of formal) {
        const value = k.split(".").reduce<unknown>((o, p) => (o as Record<string, unknown>)[p], NAMES[style]);
        expect(value, `${style}.${k}`).toMatch(/\S/);
      }
    }
  });

  it("plain is the default and an unknown value falls back to it", () => {
    expect(getNaming()).toBe("plain");
    setNaming("nautical");
    expect(getNaming()).toBe("nautical");
    localStorage.setItem("fathom-naming", "pirate");
    expect(getNaming()).toBe("plain");
    setNaming("plain");
    expect(localStorage.getItem("fathom-naming")).toBeNull();
  });

  it("the editor offers every word", () => {
    const { title: _t, hint: _h, picture: _p, ...words } = NAMES.formal;
    const all = Object.entries(words).flatMap(([k, v]) =>
      typeof v === "string" ? [k] : Object.keys(v).map((sub) => `${k}.${sub}`),
    );
    expect(WORD_GROUPS.flatMap((g) => g.keys as string[]).sort()).toEqual(all.sort());
  });

  const space: OwnStyle = {
    id: "space", title: "Space", hint: "", base: "nautical", picture: null,
    words: { platform: "Station", status: { red: "Mayday" } },
  };

  it("an own style takes the words it leaves out, and the picture, from its base", () => {
    const n = namesOf(space);
    expect([n.platform, n.platforms, n.status.red, n.status.green]).toEqual(["Station", "Ships", "Mayday", "Fair winds"]);
    expect(n.picture).toBe("fleet-map");
    expect(namesOf({ ...space, picture: "none" }).picture).toBe("none");
  });

  it("falls back to plain while an own style is missing, and picks it up again", () => {
    setOwnStyles([space]);
    setNaming("space");
    expect(getNaming()).toBe("space");
    setOwnStyles([]);
    expect(getNaming()).toBe("plain");
    setOwnStyles([space]);
    expect(getNaming()).toBe("space");
    setOwnStyles([]);
  });

  it("every map but the fleet map is the picture of one built-in style, and any style can use it", () => {
    const pictures = NAMING_STYLES.map((s) => NAMES[s].picture).filter((p) => p !== "none");
    expect(pictures).toEqual(["fleet-map", "star-map", "quest-map", "treasure-map"]);
    expect(new Set(pictures.map((p) => sceneOf(p).heading)).size).toBe(4);
    expect(namesOf({ ...space, base: "epic-quest", words: {} }).picture).toBe("quest-map");
  });

  it("lower keeps acronyms", () => {
    expect(["Next key date", "OKRs", "Team OKR", "Édition"].map(lower)).toEqual(["next key date", "OKRs", "team OKR", "édition"]);
  });
});

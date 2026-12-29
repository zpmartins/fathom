// What the screens call things: a naming style, picked in Settings → Appearance.
// Six are built in: plain (everyday words, the default), formal (the words
// the vault and the docs use), nautical (Fathom's sea theme), and three for
// fun: Galaxy, Epic quest and Pirates. Their words
// are in src/fathom/resources/names/*.yaml, read when the app is built. The
// owner's own styles (F-050) are files in the Fathom home, from GET /api/names,
// each a built-in style with some words changed. Only labels change: pages,
// tags and the API keep their names. The choice is kept in localStorage, like
// the theme, with a copy of the owner's styles so the first paint has them.

import { useSyncExternalStore } from "react";
import formal from "../../src/fathom/resources/names/formal.yaml";
import epicQuest from "../../src/fathom/resources/names/epic-quest.yaml";
import nautical from "../../src/fathom/resources/names/nautical.yaml";
import pirates from "../../src/fathom/resources/names/pirates.yaml";
import plain from "../../src/fathom/resources/names/plain.yaml";
import galaxy from "../../src/fathom/resources/names/galaxy.yaml";

export type BuiltinStyle = "formal" | "plain" | "nautical" | "galaxy" | "epic-quest" | "pirates";
export type Picture = "none" | "fleet-map" | "star-map" | "quest-map" | "treasure-map";
const KEY = "fathom-naming";
const OWN_KEY = "fathom-naming-own";
export const NAMING_STYLES: BuiltinStyle[] = ["plain", "formal", "nautical", "galaxy", "epic-quest", "pirates"];

export type Names = {
  title: string;
  hint: string;
  picture: Picture; // the picture an initiative's dashboard draws
  // top bar
  today: string;
  chat: string;
  knowledge: string;
  dashboard: string;
  activity: string;
  worklog: string;
  settings: string;
  waiting: string;
  meetings: string;
  meeting: string;
  decisions: string;
  // agent workflows (F-043) and their stops that wait for the owner
  workflows: string;
  approval_stop: string;
  // an agent other tools (Claude Code, another agent) can ask through Fathom's MCP server (F-012)
  offer_to_tools: string;
  people: string;
  graph: string;
  // dashboards
  initiative: string;
  initiatives: string;
  platform: string;
  platforms: string;
  // communities of practice, guilds, recurring cross-team forums (F-023)
  community: string;
  communities: string;
  communities_hint: string;
  host: string;
  members: string;
  cadence: string;
  last_met: string;
  task: string;
  tasks: string;
  milestones: string;
  next_milestone: string;
  overview: string;
  goal: string;
  team: string;
  role: string;
  owner: string;
  contacts: string;
  // status words, keyed by the vault's status values
  status: Record<"green" | "amber" | "red", string>;
  state: Record<"not-started" | "in-progress" | "closed", string>;
  phase: Record<"planned" | "active" | "closed", string>;
};

export const NAMES = {
  formal, plain, nautical, galaxy, "epic-quest": epicQuest, pirates,
} as Record<BuiltinStyle, Names>;

type Groups = "status" | "state" | "phase";
export type WordKey = Exclude<keyof Names, Groups | "title" | "hint" | "picture">;
export type OwnWords = Partial<Record<WordKey, string>> & Partial<Record<Groups, Record<string, string>>>;

// A style of the owner's: only the words it changes from its base.
export type OwnStyle = {
  id: string;
  title: string;
  hint: string;
  base: BuiltinStyle;
  picture: Picture | null; // null: the base's
  words: OwnWords;
  ignored?: string[]; // keys in the file that Fathom does not know
};
export type NamesData = { styles: OwnStyle[]; errors: { file: string; error: string }[]; folder: string };

export function namesOf(s: Omit<OwnStyle, "id">): Names {
  const base = NAMES[s.base] ?? NAMES.plain;
  return {
    ...base,
    ...s.words,
    status: { ...base.status, ...s.words.status },
    state: { ...base.state, ...s.words.state },
    phase: { ...base.phase, ...s.words.phase },
    title: s.title,
    hint: s.hint || `From ${base.title}`,
    picture: s.picture ?? base.picture,
  };
}

function cached(): OwnStyle[] {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(OWN_KEY) ?? "[]");
    return Array.isArray(v) ? v.filter((s) => s && typeof s.id === "string" && typeof s.words === "object" && s.words) : [];
  } catch {
    return [];
  }
}

// A name inside a sentence: "Next key date" → "next key date", but an acronym
// of the owner's stays as it is ("OKRs", "Team OKR" → "team OKR").
export const lower = (name: string): string =>
  name.replace(/\S+/g, (w) => (/\p{Lu}/u.test(w.slice(1)) ? w : w.toLowerCase()));

const listeners = new Set<() => void>();
let own = new Map<string, Names>(cached().map((s) => [s.id, namesOf(s)]));

// The owner's styles as the server lists them.
export function setOwnStyles(styles: OwnStyle[]): void {
  own = new Map(styles.map((s) => [s.id, namesOf(s)]));
  if (styles.length) localStorage.setItem(OWN_KEY, JSON.stringify(styles));
  else localStorage.removeItem(OWN_KEY);
  listeners.forEach((l) => l());
}

const builtin = (id: string): id is BuiltinStyle => (NAMING_STYLES as string[]).includes(id);

// The id of the chosen style; plain when it is gone (a deleted or broken file).
export function getNaming(): string {
  const v = localStorage.getItem(KEY);
  return v && (builtin(v) || own.has(v)) ? v : "plain";
}

export function setNaming(id: string): void {
  if (id === "plain") localStorage.removeItem(KEY);
  else localStorage.setItem(KEY, id);
  listeners.forEach((l) => l());
}

const getNames = (): Names => {
  const id = getNaming();
  return builtin(id) ? NAMES[id] : own.get(id)!;
};

function subscribe(l: () => void): () => void {
  listeners.add(l);
  return () => listeners.delete(l);
}

export function useNaming(): string {
  return useSyncExternalStore(subscribe, getNaming);
}

export function useNames(): Names {
  return useSyncExternalStore(subscribe, getNames);
}

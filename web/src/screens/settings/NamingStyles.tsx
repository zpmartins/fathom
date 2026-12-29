import { useEffect, useRef, useState } from "react";
import { api } from "../../api";
import {
  NAMES,
  NAMING_STYLES,
  namesOf,
  setNaming,
  setOwnStyles,
  useNaming,
  type BuiltinStyle,
  type Names,
  type NamesData,
  type OwnStyle,
  type OwnWords,
  type Picture,
  type WordKey,
} from "../../naming";
import { del, Field, useAction, useLoad } from "./common";

type Group = "status" | "state" | "phase";
type Key = WordKey | `${Group}.${string}`;

// Every word a style can set, as the editor shows them. A test checks none is missing.
export const WORD_GROUPS: { title: string; keys: Key[] }[] = [
  {
    title: "Work",
    keys: [
      "initiative", "initiatives", "platform", "platforms", "task", "tasks", "goal", "milestones", "next_milestone",
      "team", "role", "owner", "contacts",
    ],
  },
  { title: "Communities", keys: ["community", "communities", "host", "members", "cadence", "last_met", "communities_hint"] },
  {
    title: "Screens and buttons",
    keys: [
      "today", "chat", "meetings", "meeting", "knowledge", "people", "graph", "dashboard", "overview", "worklog",
      "activity", "settings", "waiting", "decisions", "workflows", "approval_stop", "offer_to_tools",
    ],
  },
  {
    title: "Status words",
    keys: [
      "status.green", "status.amber", "status.red", "state.not-started", "state.in-progress", "state.closed",
      "phase.planned", "phase.active", "phase.closed",
    ],
  },
];

const GROUP_LABEL: Record<Group, string> = { status: "Health", state: "Progress", phase: "Phase" };
const PICTURE_LABEL: Record<Picture, string> = {
  none: "No picture",
  "fleet-map": "Fleet map (a sea chart)",
  "star-map": "Star map (starships between planets)",
  "quest-map": "Quest map (travellers on a long road)",
  "treasure-map": "Treasure map (pirate galleons)",
};

const split = (key: Key) => key.split(".") as [Group, string] | [WordKey];

function wordOf(n: Names, key: Key): string {
  const [a, b] = split(key);
  return b === undefined ? (n[a as WordKey] as string) : (n[a as Group] as Record<string, string>)[b];
}

function labelOf(key: Key): string {
  const [a, b] = split(key);
  return b === undefined ? wordOf(NAMES.formal, key) : `${GROUP_LABEL[a as Group]}: ${wordOf(NAMES.formal, key)}`;
}

function flat(words: OwnWords): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(words)) {
    if (typeof v === "string") out[k] = v;
    else for (const [sub, word] of Object.entries(v ?? {})) out[`${k}.${sub}`] = word;
  }
  return out;
}

function nested(typed: Record<string, string>): OwnWords {
  const out: Record<string, string | Record<string, string>> = {};
  for (const [key, value] of Object.entries(typed)) {
    if (!value.trim()) continue;
    const [a, b] = split(key as Key);
    if (b === undefined) out[a] = value.trim();
    else out[a] = { ...((out[a] as Record<string, string>) ?? {}), [b]: value.trim() };
  }
  return out as OwnWords;
}

type Draft = Omit<OwnStyle, "id" | "ignored"> & { id: string | null }; // null: not saved yet

function Editor({ draft, onSaved, onCancel }: { draft: Draft; onSaved: (s: OwnStyle, isNew: boolean) => void; onCancel: () => void }) {
  const [d, setD] = useState(draft);
  const [typed, setTyped] = useState(() => flat(draft.words));
  const { busy, run, status } = useAction();
  const base = NAMES[d.base];
  const set = (patch: Partial<Draft>) => setD({ ...d, ...patch });

  async function save() {
    const body = { title: d.title.trim(), hint: d.hint.trim(), base: d.base, picture: d.picture, words: nested(typed) };
    const out = await run(() =>
      d.id === null
        ? api<OwnStyle>("/names", { method: "POST", body })
        : api<OwnStyle>(`/names/${d.id}`, { method: "PUT", body }),
    );
    if (out) onSaved(out, d.id === null);
  }

  return (
    <form
      className="newform naming-edit"
      aria-label={d.id === null ? "New naming style" : `Edit ${draft.title}`}
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <div className="grid2">
        <Field label="Style name">
          <input value={d.title} maxLength={40} required autoFocus onChange={(e) => set({ title: e.target.value })} />
        </Field>
        <Field label="Description" hint="Shown on its card; may be empty.">
          <input value={d.hint} maxLength={160} onChange={(e) => set({ hint: e.target.value })} />
        </Field>
        <Field label="Start from" hint="Words you leave empty come from this style.">
          <select value={d.base} onChange={(e) => set({ base: e.target.value as BuiltinStyle })}>
            {NAMING_STYLES.map((s) => (
              <option key={s} value={s}>{NAMES[s].title}</option>
            ))}
          </select>
        </Field>
        <Field label="Picture" hint={`On the page of one ${NAMES.formal.initiative.toLowerCase()}, in place of the bars.`}>
          <select value={d.picture ?? ""} onChange={(e) => set({ picture: (e.target.value || null) as Picture | null })}>
            <option value="">Same as {base.title} ({PICTURE_LABEL[base.picture].toLowerCase()})</option>
            {(Object.keys(PICTURE_LABEL) as Picture[]).map((p) => (
              <option key={p} value={p}>{PICTURE_LABEL[p]}</option>
            ))}
          </select>
        </Field>
      </div>
      <p className="muted small">Each box is named with the formal word. The grey text is what you get if you leave it empty.</p>
      {WORD_GROUPS.map((g, i) => (
        <details key={g.title} open={i === 0}>
          <summary>{g.title}</summary>
          <div className="naming-words">
            {g.keys.map((key) => (
              <div key={key} className={key === "communities_hint" ? "wide" : undefined}>
                <Field label={key === "communities_hint" ? "What communities are" : labelOf(key)}>
                  <input
                    value={typed[key] ?? ""}
                    placeholder={wordOf(base, key)}
                    maxLength={key === "communities_hint" ? 160 : 40}
                    onChange={(e) => setTyped({ ...typed, [key]: e.target.value })}
                  />
                </Field>
              </div>
            ))}
          </div>
        </details>
      ))}
      <div className="row">
        <button className="primary" type="submit" disabled={busy || !d.title.trim()}>
          {d.id === null ? "Save and use" : "Save"}
        </button>
        <button type="button" onClick={onCancel} disabled={busy}>Cancel</button>
      </div>
      {status}
    </form>
  );
}

const ROWS: [string, (n: Names) => string][] = [
  ["Initiative", (n) => n.initiative],
  ["Platform", (n) => n.platform],
  ["Community (of practice)", (n) => n.community],
  ["Team / role", (n) => `${n.team} / ${n.role}`],
  ["Goal", (n) => n.goal],
  ["Milestones", (n) => n.milestones],
  ["Task", (n) => n.task],
  ["Status green / amber / red", (n) => `${n.status.green} / ${n.status.amber} / ${n.status.red}`],
  ["Screens", (n) => [n.chat, n.knowledge, n.people, n.graph, n.dashboard, n.activity, n.settings].join(" · ")],
];

// Hands text to the browser as a file.
function saveFile(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "application/yaml" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

// Pick a naming style, make your own, share one as a file (F-050).
export function NamingStyles() {
  const chosen = useNaming();
  const { data, error, reload } = useLoad<NamesData>("/names");
  const [draft, setDraft] = useState<Draft | null>(null);
  const { busy, run, status, setMsg } = useAction();
  const file = useRef<HTMLInputElement>(null);
  const own = data?.styles ?? [];
  useEffect(() => {
    if (Array.isArray(data?.styles)) setOwnStyles(data.styles);
  }, [data]);

  // Known here before the reload answers, so a new style can be chosen at once.
  const keep = (s: OwnStyle) => setOwnStyles([...own.filter((o) => o.id !== s.id), s]);

  async function importFile(f: File | undefined) {
    if (!f) return;
    const out = await run(async () => api<OwnStyle>("/names/import", { method: "POST", body: { text: await f.text() } }));
    if (file.current) file.current.value = "";
    if (!out) return;
    keep(out);
    setMsg(`Added ${out.title}.`);
    reload();
  }

  async function exportStyle(s: OwnStyle) {
    const out = await run(() => api<{ name: string; text: string }>(`/names/${s.id}/file`));
    if (out) saveFile(out.name, out.text);
  }

  async function remove(s: OwnStyle) {
    if (!window.confirm(`Delete the naming style ${s.title}? Its file is removed.`)) return;
    const out = await run(() => del(`/names/${s.id}`));
    if (!out) return;
    if (chosen === s.id) setNaming("plain");
    reload();
  }

  const card = (id: string, n: Names) => (
    <button
      key={id}
      className={chosen === id ? "naming-card on" : "naming-card"}
      onClick={() => setNaming(id)}
      aria-pressed={chosen === id}
    >
      <b>{n.title}</b>
      <span className="muted small">{n.hint}</span>
    </button>
  );
  const mine = own.find((s) => s.id === chosen);
  const columns: [string, Names][] = [
    ...NAMING_STYLES.map((s): [string, Names] => [s, NAMES[s]]),
    ...(mine ? [[mine.id, namesOf(mine)] as [string, Names]] : []),
  ];

  return (
    <>
      <h4>Names</h4>
      <div className="naming-cards">
        {NAMING_STYLES.map((s) => card(s, NAMES[s]))}
        {own.map((s) => (
          <div key={s.id} className="naming-own">
            {card(s.id, namesOf(s))}
            <div className="row-actions">
              <button className="small" aria-label={`Edit ${s.title}`} disabled={!!draft} onClick={() => setDraft({ ...s })}>
                Edit
              </button>
              <button className="small" aria-label={`Export ${s.title}`} disabled={busy} onClick={() => void exportStyle(s)}>
                Export
              </button>
              <button className="small" aria-label={`Delete ${s.title}`} disabled={busy || !!draft} onClick={() => void remove(s)}>
                Delete
              </button>
            </div>
            {(s.ignored?.length ?? 0) > 0 && (
              <span className="muted small">Not used, unknown to this Fathom: {s.ignored!.join(", ")}</span>
            )}
          </div>
        ))}
      </div>
      {error && <div className="error">{error}</div>}
      {data?.errors?.map((e) => (
        <div key={e.file} className="error">
          <code>{e.file}</code> is not used: {e.error}.
        </div>
      ))}
      {draft ? (
        <Editor
          key={draft.id ?? "new"}
          draft={draft}
          onCancel={() => setDraft(null)}
          onSaved={(s, isNew) => {
            keep(s);
            if (isNew) setNaming(s.id);
            setDraft(null);
            setMsg(isNew ? `Saved ${s.title}, now in use.` : `Saved ${s.title}.`);
            reload();
          }}
        />
      ) : (
        <div className="row">
          <button
            onClick={() => {
              setMsg(null);
              // from the style on screen: a built-in one, or a copy of your own
              setDraft(
                mine
                  ? { ...mine, id: null, title: `${mine.title} copy`.slice(0, 40) }
                  : { id: null, title: "", hint: "", base: chosen as BuiltinStyle, picture: null, words: {} },
              );
            }}
          >
            New style
          </button>
          <button disabled={busy} onClick={() => file.current?.click()}>Import a file</button>
          <input
            ref={file}
            type="file"
            accept=".yaml,.yml"
            aria-label="Naming style file (.yaml)"
            hidden
            onChange={(e) => void importFile(e.target.files?.[0])}
          />
          {data?.folder && (
            <span className="muted small">
              Your styles are files in <code>{data.folder}</code>.
            </span>
          )}
        </div>
      )}
      {status}
      <div className="naming-scroll">
        <table className="dtable naming-table">
          <thead>
            <tr>
              <th />
              {columns.map(([id, n]) => (
                <th key={id} className={chosen === id ? "on" : ""}>{n.title}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {ROWS.map(([label, get]) => (
              <tr key={label}>
                <td className="muted">{label}</td>
                {columns.map(([id, n]) => (
                  <td key={id} className={chosen === id ? "on" : ""}>{get(n)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

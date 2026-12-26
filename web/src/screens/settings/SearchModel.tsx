import { useEffect, useState } from "react";
import { api } from "../../api";
import { Field, useAction, useLoad } from "./common";
import type { ModelProfile } from "./Models";
import { ModelSetup, type Choice } from "./ModelSetup";

type SearchData = {
  profile: string | null;
  choices: Choice[];
  index: { state: "off" | "problem" | "empty" | "outdated" | "ready"; pages: number; note: string; building: boolean };
};

const OFF = ""; // the select's value for "words only"

function indexText({ state, pages, note }: SearchData["index"]): string {
  const n = `${pages} ${pages === 1 ? "document" : "documents"}`;
  switch (state) {
    case "ready":
      return `The search index fits this model (${n}). Search works by meaning and by words.`;
    case "outdated":
      return "The search index was built with another model. Until it is built again, search matches words only.";
    case "empty":
      return "The search index is not built yet. Until then, search matches words only.";
    case "problem":
      return `The search model cannot be used: ${note}. Search matches words only.`;
    default:
      return "Search matches words only.";
  }
}

// The embedding model search uses (config.yaml `search.embedding_profile`),
// chosen apart from the chat models, and the state of the index built with it.
export function SearchModel({ models, onChanged }: { models: ModelProfile[]; onChanged: () => void }) {
  const search = useLoad<SearchData>("/settings/search");
  const { reload } = search;
  useEffect(() => reload(), [models, reload]); // a profile or a key changed
  const elsewhere = search.data?.index?.building ?? false;
  useEffect(() => {
    if (!elsewhere) return;
    const t = window.setInterval(reload, 3000); // until that build ends
    return () => window.clearInterval(t);
  }, [elsewhere, reload]);
  const [wizard, setWizard] = useState(false);
  const { busy, run, status, setMsg } = useAction();
  const [building, setBuilding] = useState(false);
  const data = search.data;
  if (search.error) return <div className="error">{search.error}</div>;
  if (!data?.index) return null;
  const embedding = models.filter((m) => m.kind === "embedding");
  const current = models.find((m) => m.name === data.profile);
  const { state } = data.index;

  async function choose(name: string) {
    const ok = await run(
      () => api("/settings/search", { method: "PUT", body: { name: name || null } }),
      name ? `Search model: ${name}.` : "Search matches words only.",
    );
    if (ok) onChanged();
  }

  async function build() {
    setBuilding(true);
    await run(() => api("/settings/search/reindex", { method: "POST" }), "The search index is built.");
    setBuilding(false);
    reload();
  }

  return (
    <section aria-label="Search model">
      <div className="section-head" style={{ marginTop: 32 }}>
        <h2>Search model</h2>
        <button onClick={() => setWizard(true)} disabled={wizard}>
          Set up the search model
        </button>
      </div>
      <p className="muted">
        Search by meaning needs an embedding model. It is separate from the chat models above: it can run on this
        computer while they run on a server, or the other way round.
      </p>
      {wizard && (
        <ModelSetup
          search
          choices={data.choices}
          current={current}
          onCancel={() => setWizard(false)}
          onDone={(message) => {
            setWizard(false);
            setMsg(message);
            onChanged();
          }}
        />
      )}
      <div className="row default-model">
        <Field label="Search with">
          <select value={data.profile ?? OFF} disabled={busy} onChange={(e) => choose(e.target.value)}>
            <option value={OFF}>Words only (no model)</option>
            {data.profile && !embedding.some((m) => m.name === data.profile) && (
              <option value={data.profile}>{data.profile} (not an embedding model)</option>
            )}
            {embedding.map((m) => (
              <option key={m.name} value={m.name}>
                {m.name} — {m.provider}:{m.model}
              </option>
            ))}
          </select>
        </Field>
      </div>
      {state !== "off" && (
        <div className="row index-state">
          <span className={state === "ready" ? "muted small" : "small"} role="status">
            {building || data.index.building
              ? "Building the search index. This can take minutes; you can go on working."
              : indexText(data.index)}
            {state === "outdated" || state === "empty" ? " Fathom also builds it at your next message." : ""}
          </span>
          {(state === "outdated" || state === "empty") && (
            <button onClick={build} disabled={busy || data.index.building}>
              Build the index now
            </button>
          )}
        </div>
      )}
      {status}
    </section>
  );
}

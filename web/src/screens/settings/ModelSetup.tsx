import { useState } from "react";
import { api } from "../../api";
import { Field, useAction } from "./common";

export type Choice = {
  id: string;
  label: string;
  hint: string;
  provider: string;
  base_url: string;
  ask_url: boolean;
  key: "needed" | "optional" | "none";
  key_url: string;
  example: string;
};
type Listing = { ok: boolean; message: string; models: string[]; suggested?: string[] };
type Saved = { name: string; key_env: string | null; key_set: boolean; removed: string[]; price_removed: boolean };

// What to tell the owner after a save, in one line.
export function savedText(s: Saved, model: string, search = false): string {
  return [
    `The ${search ? "search" : "default"} model (${s.name}) is now ${model}.`,
    s.key_env && !s.key_set && `Its key is still to add: ${s.key_env}.`,
    s.price_removed && "The old model's price was removed; set the new one in Usage.",
    s.removed.length > 0 && `Removed unused example models: ${s.removed.join(", ")}.`,
  ]
    .filter(Boolean)
    .join(" ");
}

// Does text sent there stay on this computer? (core/models.py is_this_computer;
// a .local name is mostly another machine.)
function isLocal(url: string): boolean {
  try {
    const host = new URL(url.trim()).hostname;
    return host === "localhost" || host === "[::1]" || /^127\./.test(host);
  } catch {
    return false;
  }
}

// `fathom setup` in the web UI: where the model runs, its address and key,
// then one of the models the server lists. No model is called. With `search`
// it sets up the embedding model search uses, and leaves the chat model alone.
export function ModelSetup({
  choices,
  current,
  search = false,
  onDone,
  onCancel,
}: {
  choices: Choice[];
  current?: { name: string; model: string }; // the default model it replaces, if one is set up
  search?: boolean;
  onDone: (message: string) => void;
  onCancel?: () => void;
}) {
  const [picked, setPicked] = useState<Choice | null>(null);
  const [url, setUrl] = useState("");
  const [key, setKey] = useState("");
  const [model, setModel] = useState("");
  const [listing, setListing] = useState<Listing | null>(null);
  const { busy, run, status } = useAction();

  function pick(c: Choice) {
    setPicked(c);
    setUrl(c.base_url);
    setKey("");
    setModel("");
    setListing(null);
  }

  const server = (c: Choice) => ({
    provider: c.provider,
    base_url: c.ask_url ? url.trim() : null,
    api_key: key.trim() || null,
    ...(search && { kind: "embedding" }),
  });
  const id = search ? "search-model" : "model";
  const title = search ? "Set up the search model" : "Set up a model";
  const where = search ? "Where does your search model run?" : "Where does your model run?";
  const local = !!picked?.ask_url && isLocal(url);
  const chips = listing?.suggested?.length ? listing.suggested : (listing?.models ?? []);
  const askable = picked && (!picked.ask_url || url.trim());

  async function check() {
    if (!picked) return;
    setListing(null);
    const got = await run(() => api<Listing>("/settings/models/check", { method: "POST", body: server(picked) }));
    if (got) setListing(got);
  }

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!picked || !model.trim()) return;
    const out = await run(() =>
      api<{ saved: Saved }>("/settings/models/setup", { method: "POST", body: { ...server(picked), model: model.trim(), key_needed: picked.key === "needed" } }),
    );
    if (out) onDone(savedText(out.saved, model.trim(), search));
  }

  return (
    <form className="newform model-setup" onSubmit={save} aria-label={title}>
      <div>
        <b>1. {where}</b>
        {current && (
          <div className="muted small">
            {search
              ? `This replaces the search model, ${current.name} (${current.model}). The chat model stays as it is.`
              : `This replaces the default model, ${current.name} (${current.model}). To add a second one, use Add model.`}
          </div>
        )}
      </div>
      <div className="choices" role="radiogroup" aria-label={where}>
        {choices.map((c) => (
          <label key={c.id} className={picked?.id === c.id ? "choice on" : "choice"}>
            <input type="radio" name={`${id}-server`} checked={picked?.id === c.id} onChange={() => pick(c)} />
            <b>{c.label}</b>
            <small>{c.hint}</small>
          </label>
        ))}
      </div>
      {picked && (
        <>
          <b>
            2. {picked.ask_url && picked.key !== "none" ? "Its address and key" : picked.ask_url ? "Its address" : "Your key"}
          </b>
          <div className="grid2">
            {picked.ask_url && (
              <Field label="Server address" hint="It usually ends in /v1.">
                <input
                  className="mono"
                  value={url}
                  onChange={(e) => {
                    setUrl(e.target.value);
                    setListing(null);
                  }}
                  placeholder="https://llm.example.com/v1"
                />
              </Field>
            )}
            {picked.key !== "none" && (
              <Field
                label="API key"
                hint={
                  <>
                    Stored in <code>.env</code>, never shown again.{" "}
                    {picked.key === "optional" && "Leave it empty if the server needs none. "}
                    Empty keeps a key already stored for this server.{" "}
                    {picked.key_url && (
                      <a href={picked.key_url} target="_blank" rel="noreferrer">
                        Get a key
                      </a>
                    )}
                  </>
                }
              >
                <input
                  type="password"
                  autoComplete="new-password"
                  value={key}
                  onChange={(e) => {
                    setKey(e.target.value);
                    setListing(null);
                  }}
                />
              </Field>
            )}
          </div>
          <div className="row">
            <button type="button" onClick={check} disabled={busy || !askable}>
              {busy ? "Working…" : "Check and list its models"}
            </button>
            <span className="muted small">Asks the server which models it has. No tokens are spent.</span>
          </div>
          {listing && (
            <div className={listing.ok ? "notice" : "error"} role="status">
              {listing.message}
            </div>
          )}
          <b>3. Which model?</b>
          <Field
            label="Model"
            hint={listing?.models.length ? "Pick one from the list, or type a name." : "Check the server to pick from its list, or type the name."}
          >
            <input
              className="mono"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              list={`${id}-names`}
              placeholder={picked.example}
            />
          </Field>
          <datalist id={`${id}-names`}>
            {listing?.models.map((m) => (
              <option key={m} value={m} />
            ))}
          </datalist>
          {chips.length > 0 && chips.length <= 12 && (
            <div className="chips">
              {chips.map((m) => (
                <button type="button" key={m} className={m === model ? "chip on" : "chip"} onClick={() => setModel(m)}>
                  {m}
                </button>
              ))}
            </div>
          )}
          {search && (
            <p className="muted small">
              {local
                ? "The text of your pages stays on this computer."
                : "To build the search index, Fathom sends this server the text of your pages and of the sources you added, and later each change and each search. The server may charge for it."}
            </p>
          )}
        </>
      )}
      <div className="row">
        <span className="spacer" />
        {onCancel && (
          <button type="button" onClick={onCancel}>
            Cancel
          </button>
        )}
        <button className="primary" disabled={busy || !askable || !model.trim()}>
          Save and use it
        </button>
      </div>
      {status}
    </form>
  );
}

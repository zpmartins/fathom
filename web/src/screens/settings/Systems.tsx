import { useState } from "react";
import { api, ApiError } from "../../api";
import { Field, useAction, useLoad } from "./common";

type System = {
  name: string;
  title: string;
  kind: "api" | "web" | "mcp";
  base_url: string;
  auth_env: string | null;
  auth_set: boolean;
  hosts: string[];
  paths: string[];
  methods: string[];
  safe_actions: string[];
  max_requests: number;
  max_pages: number;
  explore_mode: string;
  over_limit: string;
  mcp_server: string | null;
  path: string;
  proposed_rules: Record<string, string>[];
};
type SystemsData = { systems: System[]; errors: { path: string; error: string }[]; mcp_servers: string[] };

const KINDS = [
  ["api", "API", "A REST API Fathom calls with a key (http_request)."],
  ["web", "Web portal", "A site you log in to yourself in Chrome; Fathom reads and clicks through the chrome-devtools MCP server."],
  ["mcp", "MCP server", "A system reached through one of your MCP servers."],
] as const;

const RULES_TEXT: Record<string, string> = {
  api: "GET requests run without asking; any other method asks.",
  web: "Reading and moving between pages runs without asking; clicks on the page's safe actions run; any other click or typing asks.",
  mcp: "No rules are proposed: the MCP server's own rules apply.",
};

function NewSystem({ servers, onDone, onCancel }: { servers: string[]; onDone: (msg: string) => void; onCancel: () => void }) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"api" | "web" | "mcp">("api");
  const [url, setUrl] = useState("");
  const [description, setDescription] = useState("");
  const [authEnv, setAuthEnv] = useState("");
  const [server, setServer] = useState(servers[0] ?? "");
  const [saveRules, setSaveRules] = useState(true);
  const [unsetNote, setUnsetNote] = useState<string | null>(null);
  const [confirmUnset, setConfirmUnset] = useState(false);
  const { busy, run, status } = useAction();

  async function submit() {
    const body = {
      name: name.trim(),
      kind,
      url: url.trim(),
      description,
      auth_env: kind === "api" ? authEnv.trim() || null : null,
      mcp_server: kind === "mcp" ? server : null,
      confirm_unset: confirmUnset,
      save_rules: saveRules,
    };
    const ok = await run(async () => {
      try {
        return await api<{ name: string; rules_saved: number; note: string | null }>("/settings/systems", { method: "POST", body });
      } catch (e) {
        // The secret name is not set yet: ask the owner before going on.
        if (e instanceof ApiError && e.status === 409) {
          setUnsetNote(e.message);
          return undefined;
        }
        throw e;
      }
    });
    if (ok)
      onDone(
        `Registered ${ok.name} (wiki/systems/${ok.name}.md)` +
          (ok.rules_saved ? ` and saved ${ok.rules_saved} approval rules.` : ".") +
          (ok.note ? ` Note: ${ok.note}` : ""),
      );
  }

  const valid = /^[a-z][a-z0-9-]{0,63}$/.test(name.trim()) && /^https?:\/\//.test(url.trim()) && (kind !== "mcp" || server);
  return (
    <form
      className="newform"
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      <h3>Connect a system</h3>
      <div className="choices">
        {KINDS.map(([k, label, hint]) => (
          <label key={k} className={kind === k ? "choice on" : "choice"}>
            <input
              type="radio"
              name="kind"
              checked={kind === k}
              onChange={() => {
                setKind(k);
                setUnsetNote(null);
                setConfirmUnset(false);
              }}
            />
            <b>{label}</b>
            <small>{hint}</small>
          </label>
        ))}
      </div>
      <div className="grid2">
        <Field label="Name" hint="Lowercase letters, digits, hyphens. The page is wiki/systems/<name>.md.">
          <input className="mono" value={name} onChange={(e) => setName(e.target.value)} placeholder="crm" />
        </Field>
        <Field label="Address" hint="Fathom stays on this host (and the paths you set on the page).">
          <input className="mono" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://crm.example.com/api" />
        </Field>
      </div>
      <Field label="What it holds and how to search it" hint="The agents read this to decide when and how to use the system.">
        <textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={4} />
      </Field>
      {kind === "api" && (
        <Field
          label="Secret that holds the API key"
          hint="The secret's name, such as CRM_TOKEN, never the key itself. Store the key under Keys & models first."
        >
          <input
            className="mono"
            value={authEnv}
            autoComplete="off"
            spellCheck={false}
            onChange={(e) => {
              setAuthEnv(e.target.value);
              setUnsetNote(null);
              setConfirmUnset(false);
            }}
            placeholder="CRM_TOKEN"
          />
        </Field>
      )}
      {kind === "mcp" && (
        <Field label="MCP server">
          {servers.length ? (
            <select value={server} onChange={(e) => setServer(e.target.value)}>
              {servers.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          ) : (
            <div className="warning">Add the MCP server first (Settings → MCP servers).</div>
          )}
        </Field>
      )}
      {unsetNote && (
        <label className="confirm warning">
          <input type="checkbox" checked={confirmUnset} onChange={(e) => setConfirmUnset(e.target.checked)} />
          {unsetNote}
        </label>
      )}
      {kind !== "mcp" && (
        <label className="confirm">
          <input type="checkbox" checked={saveRules} onChange={(e) => setSaveRules(e.target.checked)} />
          Save the suggested approval rules: {RULES_TEXT[kind]}
        </label>
      )}
      <div className="row">
        <span className="spacer" />
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
        <button className="primary" disabled={busy || !valid || (!!unsetNote && !confirmUnset)}>
          Connect
        </button>
      </div>
      {status}
    </form>
  );
}

export function Systems() {
  const { data, error, reload } = useLoad<SystemsData>("/settings/systems");
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const { status, setMsg } = useAction();
  return (
    <div className="page">
      <div className="section-head">
        <h2>Systems</h2>
        <button className="primary" onClick={() => setAdding(true)} disabled={adding}>
          Connect a system
        </button>
      </div>
      <p className="muted">
        Corporate systems Fathom may look things up in, each described by a page under <code>wiki/systems/</code>. Limits
        (hosts, paths, methods, requests and pages per question, safe buttons) are set on that page; open it in Notes to
        change them. Keys stay in secrets and are never written on a page.
      </p>
      {error && <div className="error">{error}</div>}
      {status}
      {adding && data && (
        <NewSystem
          servers={data.mcp_servers}
          onCancel={() => setAdding(false)}
          onDone={(msg) => {
            setAdding(false);
            setMsg(msg);
            reload();
          }}
        />
      )}
      {data?.errors.map((e) => (
        <div className="error" key={e.path}>
          <b>{e.path}</b> is not used: {e.error}
        </div>
      ))}
      {data && data.systems.length === 0 && !adding && <div className="empty">No systems yet.</div>}
      <div className="list">
        {data?.systems.map((s) => (
          <div key={s.name} className={`item ${open === s.name ? "open" : ""}`}>
            <div className="item-head" onClick={() => setOpen(open === s.name ? null : s.name)}>
              <span className="name mono">{s.name}</span>
              <span className="pill">{s.kind}</span>
              <span className="sub mono">{s.base_url}</span>
              {s.auth_env && (
                <span className={s.auth_set ? "pill done" : "pill error"} title={s.auth_env}>
                  {s.auth_set ? "key set" : "key missing"}
                </span>
              )}
            </div>
            {open === s.name && (
              <div className="item-body">
                <dl className="facts">
                  <dt>Page</dt>
                  <dd className="mono">{s.path}</dd>
                  {s.auth_env && (
                    <>
                      <dt>Key</dt>
                      <dd>
                        <span className="mono">{s.auth_env}</span> {s.auth_set ? "is set" : "is not set: add it under Keys & models"}
                      </dd>
                    </>
                  )}
                  {s.mcp_server && (
                    <>
                      <dt>MCP server</dt>
                      <dd className="mono">{s.mcp_server}</dd>
                    </>
                  )}
                  <dt>Hosts</dt>
                  <dd className="mono">{s.hosts.join(", ") || "—"}</dd>
                  <dt>Paths</dt>
                  <dd className="mono">{s.paths.join(" ") || "all"}</dd>
                  <dt>Methods</dt>
                  <dd className="mono">{s.methods.join(", ")}</dd>
                  <dt>Per question</dt>
                  <dd>
                    {s.max_requests} requests, {s.max_pages} pages; over the limit: {s.over_limit}
                  </dd>
                  <dt>Exploring</dt>
                  <dd>{s.explore_mode}</dd>
                  {s.safe_actions.length > 0 && (
                    <>
                      <dt>Safe buttons</dt>
                      <dd>{s.safe_actions.join(", ")}</dd>
                    </>
                  )}
                </dl>
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

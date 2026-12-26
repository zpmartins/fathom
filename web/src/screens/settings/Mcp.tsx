import { useEffect, useState } from "react";
import { api } from "../../api";
import { del, Field, Switch, useAction, useLoad } from "./common";
import { ToolSettings, type ToolRow } from "./McpTools";

type Server = {
  name: string;
  transport: "stdio" | "streamable_http" | "sse";
  command: string | null;
  args: string[];
  env: Record<string, string | null>;
  cwd: string | null;
  url: string | null;
  headers: Record<string, string | null>;
  disabled: boolean;
  error: string | null;
  tools_count?: number;
  tools_unset?: number;
};
type Row = { key: string; value: string | null };
type TestResult = { ok: boolean; error: string | null; tools: ToolRow[] };

const toRows = (o: Record<string, string | null>): Row[] => Object.entries(o).map(([key, value]) => ({ key, value }));
const fromRows = (rows: Row[]) => Object.fromEntries(rows.filter((r) => r.key.trim()).map((r) => [r.key.trim(), r.value]));

const EMPTY: Server = {
  name: "",
  transport: "stdio",
  command: "",
  args: [],
  env: {},
  cwd: null,
  url: "",
  headers: {},
  disabled: false,
  error: null,
};

// Pairs of name / value. A hidden value (null) is a stored literal the UI was
// never sent: it is kept unless replaced.
function Pairs({ label, rows, onChange, hint }: { label: string; rows: Row[]; onChange: (r: Row[]) => void; hint: string }) {
  return (
    <div className="field">
      <span>{label}</span>
      {rows.map((r, i) => (
        <div className="kvrow" key={i}>
          <input className="mono" placeholder="NAME" value={r.key} onChange={(e) => onChange(rows.map((x, j) => (j === i ? { ...x, key: e.target.value } : x)))} />
          <input
            className="mono"
            placeholder={r.value === null ? "•••••• stored value kept (type to replace)" : "value or ${SECRET_NAME}"}
            value={r.value ?? ""}
            onChange={(e) => onChange(rows.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)))}
          />
          <button type="button" onClick={() => onChange(rows.filter((_, j) => j !== i))} title="Remove">
            ✕
          </button>
        </div>
      ))}
      <div>
        <button type="button" onClick={() => onChange([...rows, { key: "", value: "" }])}>
          + Add
        </button>
      </div>
      <small>{hint}</small>
    </div>
  );
}

function ServerEditor({
  server,
  isNew,
  onSaved,
  onCancel,
  onToolsChanged,
}: {
  server: Server;
  isNew: boolean;
  onSaved: (name: string) => void;
  onCancel?: () => void;
  onToolsChanged?: () => void;
}) {
  const [s, setS] = useState(server);
  const [env, setEnv] = useState<Row[]>(toRows(server.env));
  const [headers, setHeaders] = useState<Row[]>(toRows(server.headers));
  const [argsText, setArgsText] = useState(server.args.join("\n"));
  const [test, setTest] = useState<TestResult | null>(null);
  const [listed, setListed] = useState(0);
  const { busy, run, status } = useAction();
  // Reset the form only when the saved server changes: a reload after a
  // tool setting changes the counts alone and must keep unsaved edits.
  const { tools_count: _count, tools_unset: _unset, ...saved } = server;
  const savedKey = JSON.stringify(saved);
  useEffect(() => {
    const fresh = JSON.parse(savedKey) as Server;
    setS(fresh);
    setEnv(toRows(fresh.env));
    setHeaders(toRows(fresh.headers));
    setArgsText(fresh.args.join("\n"));
  }, [savedKey]);
  const stdio = s.transport === "stdio";

  async function save() {
    const body = {
      ...(isNew ? { name: s.name.trim() } : {}),
      transport: s.transport,
      command: s.command,
      args: argsText.split("\n").map((a) => a.trim()).filter(Boolean),
      env: stdio ? fromRows(env) : {},
      cwd: s.cwd || null,
      url: s.url,
      headers: stdio ? {} : fromRows(headers),
      disabled: s.disabled,
    };
    const ok = await run(
      () => (isNew ? api("/settings/mcp", { method: "POST", body }) : api(`/settings/mcp/${server.name}`, { method: "PUT", body })),
      "Saved. Agents that list this server pick it up on the next message.",
    );
    if (ok) onSaved(s.name.trim());
  }

  return (
    <div className={isNew ? "newform" : "item-body"}>
      {isNew && <h3>New MCP server</h3>}
      <div className="grid2">
        {isNew && (
          <Field label="Name" hint="Agents refer to it as mcp:<name>.">
            <input className="mono" value={s.name} onChange={(e) => setS({ ...s, name: e.target.value })} placeholder="github" />
          </Field>
        )}
        <Field label="Transport">
          <select value={s.transport} onChange={(e) => setS({ ...s, transport: e.target.value as Server["transport"] })}>
            <option value="stdio">stdio (a local command)</option>
            <option value="streamable_http">streamable HTTP (a URL)</option>
            <option value="sse">SSE (a URL)</option>
          </select>
        </Field>
      </div>
      {stdio ? (
        <>
          <div className="grid2">
            <Field label="Command">
              <input className="mono" value={s.command ?? ""} onChange={(e) => setS({ ...s, command: e.target.value })} placeholder="npx" />
            </Field>
            <Field label="Working folder (optional)">
              <input className="mono" value={s.cwd ?? ""} onChange={(e) => setS({ ...s, cwd: e.target.value })} />
            </Field>
          </div>
          <Field label="Arguments" hint="One per line.">
            <textarea className="mono" rows={3} value={argsText} onChange={(e) => setArgsText(e.target.value)} placeholder={"-y\n@modelcontextprotocol/server-github"} />
          </Field>
          <Pairs
            label="Environment"
            rows={env}
            onChange={setEnv}
            hint="Put credentials in Keys and refer to them as ${NAME}; they are filled in when the server starts and never written here."
          />
        </>
      ) : (
        <>
          <Field label="URL">
            <input className="mono" value={s.url ?? ""} onChange={(e) => setS({ ...s, url: e.target.value })} placeholder="https://example.com/mcp" />
          </Field>
          <Pairs label="Headers" rows={headers} onChange={setHeaders} hint="For example Authorization = Bearer ${MY_TOKEN}, with MY_TOKEN set in Keys." />
        </>
      )}
      <div className="row">
        <Switch checked={!s.disabled} onChange={(on) => setS({ ...s, disabled: !on })} label="Enabled" />
        <span className="spacer" />
        {!isNew && (
          <>
            <button
              className="danger"
              disabled={busy}
              onClick={async () => {
                if (!window.confirm(`Remove the MCP server ${server.name} from mcp.json?`)) return;
                const ok = await run(() => del(`/settings/mcp/${server.name}`));
                if (ok) onSaved("");
              }}
            >
              Remove
            </button>
            <button
              disabled={busy || server.disabled}
              title={server.disabled ? "Turn it on and save first" : "Start it and record the tools it offers"}
              onClick={async () => {
                setTest(null);
                const r = await run(() => api<TestResult>(`/settings/mcp/${server.name}/test`, { method: "POST" }));
                if (r) {
                  setTest(r);
                  setListed((n) => n + 1);
                  onToolsChanged?.();
                }
              }}
            >
              {busy ? "Working…" : "Test"}
            </button>
          </>
        )}
        {onCancel && (
          <button type="button" onClick={onCancel}>
            Cancel
          </button>
        )}
        <button className="primary" onClick={save} disabled={busy || (isNew && !/^[a-z][a-z0-9-]*$/.test(s.name.trim()))}>
          {isNew ? "Add server" : "Save"}
        </button>
      </div>
      {status}
      {test && (test.ok ? <div className="notice">Started. It offers {test.tools.length} tools, recorded below.</div> : <div className="error">Could not start: {test.error}</div>)}
      {!isNew && <ToolSettings server={server.name} refreshKey={listed} onChanged={onToolsChanged} />}
    </div>
  );
}

export function McpServers() {
  const { data, error, reload } = useLoad<{ servers: Server[] }>("/settings/mcp");
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  return (
    <div className="page">
      <div className="section-head">
        <h2>MCP servers</h2>
        <button className="primary" onClick={() => setAdding(true)} disabled={adding}>
          Add server
        </button>
      </div>
      <p className="muted">
        Tools from other apps (mail, calendar, GitHub, a browser…), kept in <code>mcp.json</code>. An agent uses a
        server when its tools list <code>mcp:&lt;name&gt;</code>. Fathom records every tool a server offers; open a
        server to choose, tool by tool, whether it runs, asks you first or is blocked. A tool you have not set always asks.
      </p>
      {error && <div className="error">{error}</div>}
      {adding && (
        <ServerEditor
          server={EMPTY}
          isNew
          onCancel={() => setAdding(false)}
          onSaved={(n) => {
            setAdding(false);
            setOpen(n);
            reload();
          }}
        />
      )}
      {data && data.servers.length === 0 && !adding && <div className="empty">No MCP servers yet.</div>}
      <div className="list">
        {data?.servers.map((s) => (
          <div key={s.name} className={`item ${open === s.name ? "open" : ""} ${s.disabled ? "off" : ""}`}>
            <div className="item-head" onClick={() => setOpen(open === s.name ? null : s.name)}>
              <span className="name mono">{s.name}</span>
              <span className="pill">{s.transport === "stdio" ? "stdio" : "http"}</span>
              <span className="sub mono">{s.transport === "stdio" ? [s.command, ...s.args].join(" ") : s.url}</span>
              {s.disabled && <span className="pill error">off</span>}
              {s.error && <span className="pill error">invalid</span>}
              {!!s.tools_unset && (
                <span className="pill amber" title="Tools with no setting ask you each time">
                  {s.tools_unset} of {s.tools_count} tools not set
                </span>
              )}
            </div>
            {open === s.name && <ServerEditor server={s} isNew={false} onSaved={() => reload()} onToolsChanged={reload} />}
          </div>
        ))}
      </div>
    </div>
  );
}

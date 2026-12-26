// Which MCP server does which job (ADR-0018). Fathom names no outside
// service: for each job the owner picks any connected server, the tool that
// does it, its arguments, and where the answer is in the tool's reply.
import { useState } from "react";
import { api } from "../../api";
import { Field, useAction, useLoad } from "./common";

type FieldSpec = { key: string; label: string; hint: string; optional: boolean };
type Part = { name: string; label: string; values: string; optional: boolean; fields: FieldSpec[] };
type Json = Record<string, unknown>;
type Job = { id: string; title: string; about: string; parts: Part[]; fields: FieldSpec[]; value: Json | null };
export type Server = { name: string; tools: string[] };
type Download = { server: string; tool: string; arg: string; content: string; about: string };
type ConnectionsState = {
  servers: Server[];
  jobs: Job[];
  downloads: Download[];
  drafts: { mail_server: string; chat_server: string };
};
type Save = (body: Json, done: string) => Promise<boolean>;

const text = (v: unknown) => (Array.isArray(v) ? v.join(", ") : v === undefined || v === null ? "" : String(v));
// A job with a single tool keeps it at the top level (part name "").
const partOf = (value: Json | null, p: Part) => ((p.name ? value?.[p.name] : value) ?? {}) as Json;

export function parseArgs(source: string): Json {
  const out: unknown = source.trim() ? JSON.parse(source) : {};
  if (typeof out !== "object" || out === null || Array.isArray(out)) throw new Error("not an object");
  return out as Json;
}

export function ServerPicker({ servers, value, onChange, label = "MCP server" }: { servers: Server[]; value: string; onChange: (v: string) => void; label?: string }) {
  const missing = value && !servers.some((s) => s.name === value);
  return (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">Pick a server</option>
      {missing && <option value={value}>{value} (not set up)</option>}
      {servers.map((s) => (
        <option key={s.name}>{s.name}</option>
      ))}
    </select>
  );
}

function JobForm({ job, servers, busy, save }: { job: Job; servers: Server[]; busy: boolean; save: Save }) {
  const [server, setServer] = useState(text(job.value?.server));
  // Every input by "part.key" ("part.tool", "part.args", "get.status").
  const [values, setValues] = useState<Record<string, string>>(() => {
    const out: Record<string, string> = {};
    for (const p of job.parts) {
      const v = partOf(job.value, p);
      out[`${p.name}.tool`] = text(v.tool);
      out[`${p.name}.args`] = v.args ? JSON.stringify(v.args) : "";
      for (const f of p.fields) out[`${p.name}.${f.key}`] = text(v[f.key]);
    }
    for (const f of job.fields) out[`:${f.key}`] = text(job.value?.[f.key]);
    return out;
  });
  const [problem, setProblem] = useState<string | null>(null);
  const set = (key: string, v: string) => setValues({ ...values, [key]: v });
  const tools = servers.find((s) => s.name === server)?.tools ?? [];

  const submit = async () => {
    const body: Json = { server };
    for (const p of job.parts) {
      const tool = values[`${p.name}.tool`].trim();
      if (!tool && p.optional) continue;
      if (!tool) return setProblem(`${p.label}: pick the tool.`);
      const part: Json = { tool };
      try {
        part.args = parseArgs(values[`${p.name}.args`]);
      } catch {
        return setProblem(`${p.label}: the arguments must be a JSON object, like {"id": "{key}"}.`);
      }
      for (const f of p.fields) {
        const v = values[`${p.name}.${f.key}`].trim();
        if (v) part[f.key] = v;
      }
      if (p.name) body[p.name] = part;
      else Object.assign(body, part);
    }
    for (const f of job.fields) {
      const v = values[`:${f.key}`].trim();
      if (!v) continue;
      body[f.key] = f.key === "done" ? v.split(",").map((s) => s.trim()).filter(Boolean) : v;
    }
    setProblem(null);
    await save({ job: job.id, value: body }, `${job.title}: saved.`);
  };

  return (
    <div className="plugin-body">
      <Field label="MCP server" hint="Any server under MCP servers.">
        <ServerPicker servers={servers} value={server} onChange={setServer} />
      </Field>
      <datalist id={`tools-${job.id}`}>
        {tools.map((t) => (
          <option key={t} value={t} />
        ))}
      </datalist>
      {job.parts.map((p) => (
        <fieldset key={p.name} className="connection-part">
          <legend>
            {p.label}
            {p.optional && <span className="muted"> (optional)</span>}
          </legend>
          <div className="connection-grid">
            <Field label="Tool" hint={tools.length ? undefined : "Test the server under MCP servers to list its tools."}>
              <input aria-label={`${p.label}: tool`} className="mono" list={`tools-${job.id}`} value={values[`${p.name}.tool`]} onChange={(e) => set(`${p.name}.tool`, e.target.value)} />
            </Field>
            <Field label="Arguments (JSON)" hint={`Fathom fills in ${p.values}.`}>
              <input aria-label={`${p.label}: arguments`} className="mono" value={values[`${p.name}.args`]} onChange={(e) => set(`${p.name}.args`, e.target.value)} />
            </Field>
            {p.fields.map((f) => (
              <Field key={f.key} label={f.label + (f.optional ? " (optional)" : "")} hint={f.hint || "Where it is in the reply."}>
                <input aria-label={`${p.label}: ${f.label}`} className="mono" value={values[`${p.name}.${f.key}`]} onChange={(e) => set(`${p.name}.${f.key}`, e.target.value)} />
              </Field>
            ))}
          </div>
        </fieldset>
      ))}
      {job.fields.map((f) => (
        <Field key={f.key} label={f.label + (f.optional ? " (optional)" : "")} hint={f.hint}>
          <input aria-label={f.label} value={values[`:${f.key}`]} onChange={(e) => set(`:${f.key}`, e.target.value)} />
        </Field>
      ))}
      {problem && <div className="error">{problem}</div>}
      <div className="row">
        <span className="muted small">Where a field is in a reply is a dotted path, such as <code>issue.status.name</code>.</span>
        <span className="spacer" />
        {job.value && (
          <button disabled={busy} onClick={() => save({ job: job.id, value: null }, `${job.title}: disconnected.`)}>
            Disconnect
          </button>
        )}
        <button className="primary" disabled={busy || !server} onClick={submit}>
          Save
        </button>
      </div>
    </div>
  );
}

const NEW: Download = { server: "", tool: "", arg: "", content: "", about: "" };
const DOWNLOAD_FIELDS: { key: keyof Download; label: string; hint: string }[] = [
  { key: "tool", label: "Tool", hint: "Returns the file's bytes in base64." },
  { key: "arg", label: "Argument", hint: "The one that names the file." },
  { key: "content", label: "Bytes", hint: "The reply's field with the bytes." },
  { key: "about", label: "What to pass", hint: "Told to the agents, e.g. the attachment's id." },
];

function DownloadsForm({ saved, servers, busy, save }: { saved: Download[]; servers: Server[]; busy: boolean; save: Save }) {
  const [rows, setRows] = useState<Download[]>(saved.length ? saved : [NEW]);
  const set = (i: number, change: Partial<Download>) => setRows(rows.map((r, n) => (n === i ? { ...r, ...change } : r)));
  return (
    <div className="plugin-body">
      <p className="muted small">
        Fathom calls this tool itself, so a file's bytes never pass through a model. Set the tool to Block under MCP servers to keep
        agents from calling it directly; Fathom still can.
      </p>
      {rows.map((r, i) => (
        <fieldset key={i} className="connection-part">
          <legend>{r.server || "New server"}</legend>
          <div className="connection-grid">
            <Field label="MCP server">
              <ServerPicker servers={servers} value={r.server} onChange={(server) => set(i, { server })} />
            </Field>
            {DOWNLOAD_FIELDS.map((f) => (
              <Field key={f.key} label={f.label} hint={f.hint}>
                <input aria-label={`File ${f.label.toLowerCase()}`} className="mono" value={r[f.key]} onChange={(e) => set(i, { [f.key]: e.target.value })} />
              </Field>
            ))}
          </div>
          <button disabled={busy} onClick={() => setRows(rows.filter((_, n) => n !== i))}>
            Remove
          </button>
        </fieldset>
      ))}
      <div className="row">
        <button disabled={busy} onClick={() => setRows([...rows, NEW])}>
          Add a server
        </button>
        <span className="spacer" />
        <button className="primary" disabled={busy || rows.some((r) => !r.server || !r.tool || !r.arg || !r.content)} onClick={() => save({ downloads: rows }, "Received files: saved.")}>
          Save
        </button>
      </div>
    </div>
  );
}

function RepliesForm({ saved, servers, busy, save }: { saved: ConnectionsState["drafts"]; servers: Server[]; busy: boolean; save: Save }) {
  const [drafts, setDrafts] = useState(saved);
  return (
    <div className="plugin-body">
      <div className="connection-grid">
        <Field label="Email replies" hint="The server that sends your mail.">
          <ServerPicker label="Mail server" servers={servers} value={drafts.mail_server} onChange={(v) => setDrafts({ ...drafts, mail_server: v })} />
        </Field>
        <Field label="Chat replies" hint="The server that posts in your chats.">
          <ServerPicker label="Chat server" servers={servers} value={drafts.chat_server} onChange={(v) => setDrafts({ ...drafts, chat_server: v })} />
        </Field>
      </div>
      <div className="row">
        <span className="spacer" />
        <button className="primary" disabled={busy || !drafts.mail_server || !drafts.chat_server} onClick={() => save({ drafts }, "Drafted replies: saved.")}>
          Save
        </button>
      </div>
    </div>
  );
}

export function ConnectionsCard({ onChanged }: { onChanged?: () => void }) {
  const { data, error, reload } = useLoad<ConnectionsState>("/settings/connections");
  const { busy, run, status } = useAction();
  const [open, setOpen] = useState<string | null>(null);
  // Not loaded, or not this endpoint's answer (an older server): leave it out.
  if (!data || !Array.isArray(data.jobs)) return error ? <div className="error">{error}</div> : null;

  const save: Save = async (body, done) => {
    const ok = await run(() => api<ConnectionsState>("/settings/connections", { method: "PUT", body }), done);
    if (!ok) return false;
    setOpen(null);
    reload();
    onChanged?.();
    return true;
  };
  const shared = { servers: data.servers, busy, save };
  const known = (n: string) => data.servers.some((s) => s.name === n);
  const rows = [
    ...data.jobs.map((j) => ({
      id: j.id,
      title: j.title,
      about: j.about,
      via: j.value ? text(j.value.server) : "",
      form: <JobForm job={j} {...shared} />,
    })),
    {
      id: "files",
      title: "Received files",
      about: "Fetches the files that come with a mail or a chat message, so they can be kept with your pages.",
      via: data.downloads.map((d) => d.server).join(", "),
      form: <DownloadsForm saved={data.downloads} {...shared} />,
    },
    {
      id: "replies",
      title: "Drafted replies",
      about: "Sends the replies you reviewed; each send still asks you.",
      via: [data.drafts.mail_server, data.drafts.chat_server].filter(known).join(", "),
      form: <RepliesForm saved={data.drafts} {...shared} />,
    },
  ];

  return (
    <section className="card connections">
      <div className="card-title">
        <span>Connections</span>
      </div>
      <p className="muted small">
        Which of your MCP servers does which job. Fathom works with any server: add it under MCP servers, then pick it and its tools
        here.
      </p>
      {status}
      {rows.map((r) => (
        <div key={r.id} className="connection" data-job={r.id}>
          <div className="row">
            <b>{r.title}</b>
            {r.via ? <span className="pill done">{r.via}</span> : <span className="pill">not connected</span>}
            <span className="spacer" />
            <button aria-expanded={open === r.id} aria-label={`${open === r.id ? "Close" : r.via ? "Change" : "Connect"} ${r.title}`} onClick={() => setOpen(open === r.id ? null : r.id)}>
              {open === r.id ? "Close" : r.via ? "Change" : "Connect"}
            </button>
          </div>
          <div className="muted small">{r.about}</div>
          {open === r.id && r.form}
        </div>
      ))}
    </section>
  );
}

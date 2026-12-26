import { useState } from "react";
import { api } from "../../api";
import { useNames } from "../../naming";
import { Field, Switch, useAction, useLoad } from "./common";
import { parseArgs } from "./Connections";

type Outcome = { status: "captured" | "queued" | "skipped" | "failed"; subject: string; detail: string; kind: string | null; at: string };
type Source = {
  server: string;
  tool: string;
  args: Record<string, unknown>;
  items: string;
  id: string;
  subject: string;
  from: string;
  received: string;
  body: string;
  has_attachments?: string | null;
  attachments?: Record<string, unknown> | null;
};
type MailCaptureState = {
  dummy: boolean;
  dummy_mails: number;
  dummy_sender: string;
  custom_source: Source | null;
  servers: string[];
  enabled: boolean;
  tag: string;
  typed_tags: { task: string; idea: string; note: string; log: string; event?: string } | null;
  safe_senders: string[];
  review?: boolean; // F-039: captures wait in Waiting for you first
  waiting?: number;
  attachments?: boolean; // F-041: keep a captured mail's files
  attachment_max_mb?: number;
  attachment_types?: string[];
  schedule: string;
  source: string | null;
  next_run: string | null;
  last_check: string | null;
  results: Outcome[];
  rescheduled?: boolean;
};
type Checked = { captured: number; queued?: number; skipped: number; failed: number };

const when = (iso: string | null | undefined) =>
  iso
    ? new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })
    : "never";

const senderList = (text: string) =>
  text
    .split(/[\s,;]+/)
    .map((s) => s.trim().toLowerCase())
    .filter(Boolean);

const FIELDS: { key: keyof Source; label: string; hint: string }[] = [
  { key: "items", label: "List of mails", hint: "Where the list is in the reply (\".\" if the reply is the list)." },
  { key: "id", label: "Id", hint: "A mail's id." },
  { key: "subject", label: "Subject", hint: "" },
  { key: "from", label: "From", hint: "An address, or “Name <address>”." },
  { key: "received", label: "Received", hint: "An ISO date and time; may be empty." },
  { key: "body", label: "Body", hint: "Text or HTML; may be empty." },
];
const EMPTY: Omit<Source, "server" | "tool" | "args"> = { items: "", id: "", subject: "", from: "", received: "", body: "" };
const NEEDED: (keyof Source)[] = ["server", "tool", "items", "id", "subject", "from"];

// Any MCP server that lists mail: the tool, its arguments and where each
// field is in its JSON reply. Saved as mail_capture.source.
function SourceForm({
  data,
  busy,
  save,
}: {
  data: MailCaptureState;
  busy: boolean;
  save: (body: Record<string, unknown>) => Promise<void>;
}) {
  const start = data.custom_source ?? { server: data.servers[0] ?? "", tool: "", args: {}, ...EMPTY };
  const [src, setSrc] = useState<Source>(start);
  const [args, setArgs] = useState(JSON.stringify(start.args, null, 0));
  const [files, setFiles] = useState(start.attachments ? JSON.stringify(start.attachments) : "");
  const [argsError, setArgsError] = useState<string | null>(null);
  const submit = () => {
    let parsed: Record<string, unknown>;
    let attachments: Record<string, unknown> | null;
    try {
      parsed = parseArgs(args);
    } catch {
      setArgsError("Arguments must be a JSON object, like {\"query\": \"subject:{word}\"}.");
      return;
    }
    try {
      attachments = files.trim() ? parseArgs(files) : null;
    } catch {
      setArgsError("Files must be a JSON object, like {\"tool\": \"list_files\", \"args\": {\"message\": \"{id}\"}, \"items\": \"files\"}.");
      return;
    }
    setArgsError(null);
    save({ source: { ...src, args: parsed, attachments, has_attachments: src.has_attachments?.trim() || null } });
  };
  return (
    <div className="mail-source">
      <div className="grid3">
        <Field label="MCP server" hint="Any server under MCP servers that reads your mail.">
          {data.servers.length ? (
            <select aria-label="MCP server" value={src.server} onChange={(e) => setSrc({ ...src, server: e.target.value })}>
              {data.servers.map((n) => (
                <option key={n}>{n}</option>
              ))}
            </select>
          ) : (
            <input aria-label="MCP server" className="mono" value={src.server} onChange={(e) => setSrc({ ...src, server: e.target.value })} />
          )}
        </Field>
        <Field label="Tool that lists mail" hint="As MCP servers → Test lists it.">
          <input aria-label="Tool" className="mono" value={src.tool} onChange={(e) => setSrc({ ...src, tool: e.target.value })} placeholder="search_emails" />
        </Field>
        <Field label="Arguments (JSON)" hint="{word} is the tag's word; {since}, {since_slash}, {since_iso} the day to look back to.">
          <input aria-label="Arguments" className="mono" value={args} onChange={(e) => setArgs(e.target.value)} placeholder='{"query": "subject:{word} after:{since_slash}"}' />
        </Field>
      </div>
      <div className="grid3">
        {FIELDS.map((f) => (
          <Field key={f.key} label={f.label} hint={f.hint || undefined}>
            <input aria-label={f.label} className="mono" value={String(src[f.key])} onChange={(e) => setSrc({ ...src, [f.key]: e.target.value })} />
          </Field>
        ))}
      </div>
      <div className="grid3">
        <Field label="Files (JSON, optional)" hint="For Keep attachments: the tool that lists a mail's files, its args ({id}), and where items, id, name, size and inline are; download is what the file's download tool needs ({id}, {attachment}).">
          <input aria-label="Files" className="mono" value={files} onChange={(e) => setFiles(e.target.value)} />
        </Field>
        <Field label="Has files (optional)" hint="A yes/no field on each mail.">
          <input aria-label="Has files" className="mono" value={src.has_attachments ?? ""} onChange={(e) => setSrc({ ...src, has_attachments: e.target.value })} />
        </Field>
      </div>
      {argsError && <div className="error">{argsError}</div>}
      <div className="row">
        <span className="muted small">Where each field is in the tool's JSON reply, as a dotted path.</span>
        <span className="spacer" />
        {data.custom_source && (
          <button disabled={busy} onClick={() => save({ source: null })}>
            Disconnect
          </button>
        )}
        <button className="primary" disabled={busy || NEEDED.some((k) => !String(src[k] ?? "").trim())} onClick={submit}>
          Use this server
        </button>
      </div>
    </div>
  );
}

// Dummy mode: put a test mail in the pretend mailbox, then Check now.
function DummyMailbox({ data, onSent }: { data: MailCaptureState; onSent: () => void }) {
  const [subject, setSubject] = useState(`${data.tag} Ask Ana about the budget @Ana by friday`);
  const [sender, setSender] = useState(data.dummy_sender);
  const { busy, run, status } = useAction();
  const send = async () => {
    const ok = await run(
      () => api("/mail-capture/dummy", { method: "POST", body: { subject, sender, body: "" } }),
      "In the dummy mailbox. Press Check now.",
    );
    if (ok) onSent();
  };
  return (
    <div className="mail-dummy">
      <div className="small">
        <b>Dummy mailbox</b> <span className="muted">· dummy mode reads this instead of a mail server ({data.dummy_mails} mails in it). It always trusts {data.dummy_sender}, as well as your safe senders.</span>
      </div>
      <div className="row">
        <input aria-label="Test subject" className="mono grow" value={subject} onChange={(e) => setSubject(e.target.value)} />
        <input aria-label="Test sender" className="mono" value={sender} onChange={(e) => setSender(e.target.value)} placeholder="you@work.example" />
        <button disabled={busy || !subject.trim() || !sender.trim()} onClick={send}>
          Send test mail
        </button>
      </div>
      {status}
    </div>
  );
}

// Capture from email (F-037): mail yourself "[fathom] ..." and it lands in
// the inbox page as a to-do, note, idea or worklog line. Only mails from the
// safe senders are taken, and no model reads them.
export function MailCaptureCard({ describe }: { describe?: (cron: string) => string | null }) {
  const names = useNames();
  const { data, error, reload } = useLoad<MailCaptureState>("/mail-capture");
  const [tag, setTag] = useState("");
  const [senders, setSenders] = useState("");
  const [schedule, setSchedule] = useState("");
  const { busy, run, status, setMsg } = useAction();
  const [picking, setPicking] = useState(false);
  const [shown, setShown] = useState<MailCaptureState | null>(null);
  if (data && data !== shown) {
    setShown(data);
    setTag(data.tag);
    setSenders(data.safe_senders.join("\n"));
    setSchedule(data.schedule);
  }
  if (!data || data !== shown) return error ? <div className="error">{error}</div> : null;
  const dirty =
    tag.trim() !== data.tag || senderList(senders).join(",") !== data.safe_senders.join(",") || schedule.trim() !== data.schedule;
  const ready = !!data.source && (data.dummy || data.safe_senders.length > 0);

  async function save(body: Record<string, unknown>) {
    const ok = await run(() => api<MailCaptureState>("/settings/mail-capture", { method: "PUT", body }));
    if (ok) {
      setMsg(ok.rescheduled === false ? "Saved. Restart fathom serve for the schedule to change." : "Saved.");
      setPicking(false);
      reload();
    }
  }

  async function checkNow() {
    const ok = await run(() => api<Checked>("/capture/mail", { method: "POST" }));
    if (ok) {
      const waits = ok.queued ? `, ${ok.queued} waiting for review` : "";
      setMsg(`Checked: ${ok.captured} captured${waits}, ${ok.skipped} skipped, ${ok.failed} failed.`);
    }
    reload();
  }

  return (
    <section className={`card plugin mail-capture ${data.enabled ? "on" : ""}`}>
      <div className="card-title">
        <Switch checked={data.enabled} disabled={busy || dirty || !ready} onChange={(enabled) => save({ enabled })} />
        <span>Capture from email</span>
        {data.enabled && <span className="pill done">on</span>}
        {data.dummy && <span className="pill waiting">dummy mailbox</span>}
        {!data.source && <span className="pill waiting">needs a mail source</span>}
        {data.source && !data.dummy && data.safe_senders.length === 0 && <span className="pill waiting">needs safe senders</span>}
        <span className="spacer" />
        <span className="muted small">last check {when(data.last_check)}</span>
      </div>
      <p className="muted small">
        Mail yourself a to-do, note or idea with <code>{data.tag}</code> in the subject. Fathom checks your mailbox on a
        schedule and captures each one, exactly as the Capture box would. No model reads the mail, and only mails from your
        safe senders are taken: a tagged mail from anyone else is skipped.
      </p>
      <div className="mail-capture-how small">
        <div>
          <code>{data.tag} Ask Ana about the budget @Ana by friday</code> → a to-do
        </div>
        <div>
          <code>{data.tag} note: Ravi prefers invoices before the 5th</code> → a note (the mail's text is added)
        </div>
        <div>
          <code>{data.tag} idea: a guild for the data people</code> → a note that starts “Idea:”
        </div>
        <div>
          <code>{data.tag} log: Reviewed the rollout for 45m</code> → a worklog line
        </div>
      </div>
      {data.typed_tags && (
        <div className="mail-capture-how small typed-tags">
          <div className="muted">Or name the kind in the tag, and the text needs no “note:” or “idea:”:</div>
          <div>
            <code>{data.typed_tags.task} Ask Ana about the budget</code> → a to-do
          </div>
          <div>
            <code>{data.typed_tags.note} Ravi prefers invoices before the 5th</code> → a note
          </div>
          <div>
            <code>{data.typed_tags.idea} a guild for the data people</code> → an idea
          </div>
          <div>
            <code>{data.typed_tags.log} Reviewed the rollout for 45m</code> → a worklog line
          </div>
          {data.typed_tags.event && (
            <div>
              <code>{data.typed_tags.event} Lunch with Ana friday 12:30 for 1h</code> → a calendar event, added when you say so in{" "}
              {names.waiting}
            </div>
          )}
        </div>
      )}
      <div className="grid3">
        <Field label="Safe senders" hint="Your own addresses, one per line. Empty: nothing is captured.">
          <textarea
            className="mono"
            rows={3}
            aria-label="Safe senders"
            value={senders}
            onChange={(e) => setSenders(e.target.value)}
            placeholder="you@work.example"
          />
        </Field>
        <Field label="Tag in the subject" hint="Anywhere in the subject, any case.">
          <input className="mono" aria-label="Tag" value={tag} onChange={(e) => setTag(e.target.value)} />
        </Field>
        <Field label="Check (cron)" hint={describe?.(schedule) ?? "Default: every 10 minutes."}>
          <input className="mono" aria-label="Schedule" value={schedule} onChange={(e) => setSchedule(e.target.value)} />
        </Field>
      </div>
      <div className="row mail-review">
        <label className="check">
          <input
            type="checkbox"
            aria-label="Review captures first"
            checked={!!data.review}
            disabled={busy || dirty}
            onChange={(e) => save({ review: e.target.checked })}
          />{" "}
          <b>Review captures first</b>
        </label>
        <span className="muted small">
          {data.review
            ? `Each capture waits in ${names.waiting}: accept it, edit it, or reject it. Nothing is filed until you do.`
            : "Off: captures are filed straight into the inbox page."}
        </span>
        {!!data.waiting && <span className="pill waiting">
            {data.waiting} in {names.waiting}
          </span>}
      </div>
      <div className="row mail-files">
        <label className="check">
          <input
            type="checkbox"
            aria-label="Keep attachments"
            checked={!!data.attachments}
            disabled={busy || dirty}
            onChange={(e) => save({ attachments: e.target.checked })}
          />{" "}
          <b>Keep attachments</b>
        </label>
        <span className="muted small">
          {data.attachments
            ? `A captured mail's files are kept in the vault and linked from the capture: up to ${data.attachment_max_mb ?? 10} MB each, at most 5 a mail, of these types: ${(data.attachment_types ?? []).join(", ")}.`
            : "Off: only the mail's subject and text are captured."}
        </span>
      </div>
      <div className="row">
        <span className="muted small">
          {data.source ? `Reads mail from ${data.source}.` : "No mail source yet: pick the MCP server that reads your mail."}{" "}
          {!data.dummy && (
            <button className="link" onClick={() => setPicking(!picking)}>
              {picking ? "Close" : data.custom_source ? "Change the mail server" : "Pick a mail server"}
            </button>
          )}
        </span>
        <span className="spacer" />
        <button
          disabled={!dirty || busy}
          onClick={() => {
            setTag(data.tag);
            setSenders(data.safe_senders.join("\n"));
            setSchedule(data.schedule);
          }}
        >
          Discard
        </button>
        <button disabled={!dirty || busy} onClick={() => save({ tag: tag.trim(), safe_senders: senderList(senders), schedule: schedule.trim() })}>
          Save
        </button>
        <button className="primary" disabled={busy || dirty || !ready} onClick={checkNow}>
          {busy ? "Working…" : "Check now"}
        </button>
      </div>
      {status}
      {picking && !data.dummy && <SourceForm data={data} busy={busy} save={save} />}
      {data.dummy && <DummyMailbox data={data} onSent={reload} />}
      {data.results.length > 0 && (
        <table className="backups">
          <tbody>
            {data.results.map((o, i) => (
              <tr key={i}>
                <td>{when(o.at)}</td>
                <td>
                  <span className={`pill ${o.status === "captured" ? "done" : o.status === "failed" ? "error" : o.status === "queued" ? "waiting" : ""}`}>
                    {o.status === "queued" ? "to review" : o.status}
                  </span>
                </td>
                <td>{o.subject}</td>
                <td className="muted">{o.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

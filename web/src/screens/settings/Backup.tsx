import { useState } from "react";
import { api } from "../../api";
import { Field, Switch, useAction, useLoad } from "./common";

type Attempt = { ok: boolean; commit: string | null; detail: string; at: string };
type BackupState = {
  remote: string | null;
  branch: string;
  auth_env: string | null;
  auth_set: boolean;
  schedule: string | null;
  enabled: boolean;
  next_run: string | null;
  history: Attempt[];
  rescheduled?: boolean;
};

const when = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";

// Back the vault up to a git remote: settings, "Back up now" and the latest attempts.
export function BackupCard({ describe }: { describe: (cron: string) => string | null }) {
  const { data, error, reload } = useLoad<BackupState>("/backup");
  const [remote, setRemote] = useState("");
  const [branch, setBranch] = useState("main");
  const [authEnv, setAuthEnv] = useState("");
  const [schedule, setSchedule] = useState("");
  const { busy, run, status, setMsg } = useAction();
  // Reset the form whenever new settings arrive, in the same render (an
  // effect would leave one render where the empty form looks edited).
  const [shown, setShown] = useState<BackupState | null>(null);
  if (data && data !== shown) {
    setShown(data);
    setRemote(data.remote ?? "");
    setBranch(data.branch);
    setAuthEnv(data.auth_env ?? "");
    setSchedule(data.schedule ?? "");
  }
  if (!data || data !== shown) return error ? <div className="error">{error}</div> : null;
  const dirty =
    remote !== (data.remote ?? "") ||
    branch !== data.branch ||
    authEnv !== (data.auth_env ?? "") ||
    schedule !== (data.schedule ?? "");
  const https = /^https?:\/\//i.test(remote.trim());
  const last = data.history[0];

  async function save(body: Record<string, unknown>) {
    const ok = await run(() => api<BackupState>("/settings/backup", { method: "PUT", body }));
    if (ok) {
      setMsg(
        ok.rescheduled
          ? "Saved. The scheduler picked it up."
          : "Saved. The scheduler did not take the change; restart fathom serve (see its log).",
      );
      reload();
    }
  }

  async function backupNow() {
    const ok = await run(() => api<{ detail: string }>("/backup/run", { method: "POST" }));
    if (ok) setMsg(`Backup done: ${ok.detail}.`);
    reload();
  }

  return (
    <div className={`item open backup ${data.remote && data.enabled ? "" : "off"}`}>
      <div className="item-head">
        <Switch
          checked={data.enabled}
          disabled={busy || dirty || !data.remote}
          onChange={(enabled) => save({ enabled })}
        />
        <span className="name">Vault backup</span>
        <span className="sub">
          {data.remote ? `pushes the vault to ${data.remote} (${data.branch})` : "no remote set"}
        </span>
        {last && (
          <span className={`pill ${last.ok ? "done" : "error"}`} title={last.detail}>
            {last.ok ? "last backup ok" : "last backup failed"}
          </span>
        )}
        {data.enabled && data.next_run && <span className="muted">next {when(data.next_run)}</span>}
      </div>
      <div className="item-body">
        <div className="grid3">
          <Field label="Remote" hint="A private repository: https://…, git@host:path, or a folder.">
            <input className="mono" value={remote} onChange={(e) => setRemote(e.target.value)} placeholder="git@github.com:me/vault-backup.git" />
          </Field>
          <Field label="Branch">
            <input className="mono" value={branch} onChange={(e) => setBranch(e.target.value)} />
          </Field>
          <Field label="Schedule (cron)" hint={schedule.trim() ? describe(schedule) ?? "Custom cron expression." : "Default: every day at 03:00."}>
            <input className="mono" value={schedule} onChange={(e) => setSchedule(e.target.value)} placeholder="0 3 * * *" />
          </Field>
        </div>
        {(https || authEnv) && (
          <Field
            label="Token secret (HTTPS)"
            hint={
              authEnv && !data.auth_set && authEnv === data.auth_env
                ? `${authEnv} is not set. Add it under Keys & models or with fathom secret set ${authEnv}.`
                : "The name of a secret that holds an access token. Never put the token in the URL."
            }
          >
            <input className="mono" value={authEnv} onChange={(e) => setAuthEnv(e.target.value.toUpperCase())} placeholder="GITHUB_TOKEN" />
          </Field>
        )}
        <div className="row">
          <span className="muted">Fathom commits your own edits first and never force-pushes.</span>
          <span className="spacer" />
          <button
            onClick={() => {
              setRemote(data.remote ?? "");
              setBranch(data.branch);
              setAuthEnv(data.auth_env ?? "");
              setSchedule(data.schedule ?? "");
            }}
            disabled={!dirty || busy}
          >
            Discard
          </button>
          <button
            onClick={() =>
              save({
                remote: remote.trim() || null,
                branch: branch.trim() || null,
                auth_env: authEnv.trim() || null,
                schedule: schedule.trim() || null,
              })
            }
            disabled={!dirty || busy}
          >
            Save
          </button>
          <button className="primary" onClick={backupNow} disabled={busy || dirty || !data.remote}>
            {busy ? "Working…" : "Back up now"}
          </button>
        </div>
        {status}
        {data.history.length > 0 && (
          <table className="backups">
            <tbody>
              {data.history.map((a, i) => (
                <tr key={i}>
                  <td>{when(a.at)}</td>
                  <td>
                    <span className={`pill ${a.ok ? "done" : "error"}`}>{a.ok ? "ok" : "failed"}</span>
                  </td>
                  <td className={a.ok ? "muted" : ""}>{a.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

import { useState } from "react";
import { api } from "../../api";
import { del, useAction, useLoad } from "./common";
import { Models } from "./Models";

type Secret = { name: string; set: boolean; stored: boolean; used_by: string[] };

const COMMON = ["MODEL_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GITHUB_TOKEN"];

// Secrets are write-only: the server reports names, set / not set and what
// uses each one, never a value.
export function Keys() {
  const secrets = useLoad<{ secrets: Secret[] }>("/secrets");
  const [name, setName] = useState("");
  const [value, setValue] = useState("");
  const { busy, run, status } = useAction();
  const [keysChanged, setKeysChanged] = useState(0);
  const reload = () => {
    secrets.reload();
    setKeysChanged((k) => k + 1); // key status changes with a secret
  };

  async function save(e: React.FormEvent) {
    e.preventDefault();
    const n = name.trim();
    const ok = await run(() => api("/secrets", { method: "POST", body: { name: n, value } }), `${n} saved.`);
    if (ok) {
      setName("");
      setValue("");
      reload();
    }
  }

  const listed = new Set(secrets.data?.secrets.map((s) => s.name));
  const suggestions = COMMON.filter((c) => !listed.has(c));

  return (
    <div className="page">
      <Models refresh={keysChanged} onChanged={secrets.reload} />

      <h2 style={{ marginTop: 32 }}>API keys and secrets</h2>
      <p className="muted">
        Stored in <code>.env</code> in your Fathom home (readable only by you). Values are never shown again, and any
        value that turns up in a page or a reply is masked as <code>***</code>.
      </p>
      {secrets.error && <div className="error">{secrets.error}</div>}
      <form className="secretform" onSubmit={save}>
        <input className="mono" placeholder="NAME" value={name} onChange={(e) => setName(e.target.value)} list="secret-names" />
        <datalist id="secret-names">
          {[...(secrets.data?.secrets.map((s) => s.name) ?? []), ...suggestions].map((n) => (
            <option key={n} value={n} />
          ))}
        </datalist>
        <input type="password" autoComplete="new-password" placeholder="value" value={value} onChange={(e) => setValue(e.target.value)} />
        <button className="primary" disabled={busy || !name.trim() || !value}>
          Save secret
        </button>
      </form>
      {status}
      <table>
        <tbody>
          {secrets.data?.secrets.map((s) => (
            <tr key={s.name}>
              <td className="mono">{s.name}</td>
              <td>
                <span className={`pill ${s.set ? "done" : "error"}`}>{s.set ? (s.stored ? "set" : "set in environment") : "not set"}</span>
              </td>
              <td className="uses">{s.used_by.length ? `used by ${s.used_by.join(", ")}` : "not referenced"}</td>
              <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                <button onClick={() => setName(s.name)}>{s.set ? "Replace…" : "Set…"}</button>{" "}
                {s.stored && (
                  <button
                    className="danger"
                    disabled={busy}
                    onClick={async () => {
                      if (!window.confirm(`Remove ${s.name} from .env? Anything that uses it stops working until it is set again.`)) return;
                      const ok = await run(() => del(`/secrets/${s.name}`), `${s.name} removed.`);
                      if (ok) reload();
                    }}
                  >
                    Remove
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

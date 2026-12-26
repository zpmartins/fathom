import { useCallback, useEffect, useState } from "react";
import { api, type WaitingOnData } from "../api";
import { lower, useNames } from "../naming";

// What other people owe you: open to-dos owned by anyone but you, grouped by
// person, with a ready-made nudge to copy into a chat or an email. Nothing is
// sent from here.
export function WaitingOn({ onOpenPage, filter }: { onOpenPage: (path: string) => void; filter: string }) {
  const names = useNames();
  const [data, setData] = useState<WaitingOnData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [me, setMe] = useState("");
  const [copied, setCopied] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      setData(await api<WaitingOnData>("/waiting-on"));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const saveMe = async () => {
    const list = me.split(",").map((n) => n.trim()).filter(Boolean);
    if (!list.length) return;
    setSaving(true);
    try {
      await api("/me", { method: "POST", body: { names: list } });
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const copy = async (owner: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(owner);
    } catch {
      setError("The browser did not allow copying; select the text instead.");
    }
  };

  if (error && !data) return <div className="error">{error}</div>;
  if (!data) return <div className="muted">Loading…</div>;

  if (data.me.length === 0) {
    return (
      <section className="card">
        <div className="card-title">
          <span>Who are you on {lower(names.tasks)}?</span>
        </div>
        <p className="muted small">
          Give the names you go by on to-do lines (comma-separated, such as “Ana Silva, Ana”). Everything owned by
          someone else then shows here. It is saved as <code>me:</code> in config.yaml.
        </p>
        <div className="row">
          <input value={me} onChange={(e) => setMe(e.target.value)} placeholder="Your name" aria-label="Your names" />
          <button className="primary" disabled={saving || !me.trim()} onClick={saveMe}>
            Save
          </button>
        </div>
      </section>
    );
  }

  const q = filter.trim().toLowerCase();
  const people = data.people
    .map((p) => ({
      ...p,
      items: p.items.filter((i) => !q || `${i.text} ${p.owner}`.toLowerCase().includes(q)),
    }))
    .filter((p) => p.items.length);

  return (
    <div className="waiting-on">
      {error && <div className="error">{error}</div>}
      <div className="muted small">
        Open {lower(names.tasks)} owned by anyone but {data.me.join(" / ")}.
      </div>
      {people.length === 0 && <div className="muted">Nobody owes you anything open.</div>}
      {people.map((p) => (
        <section key={p.owner} className="card owed">
          <div className="card-title">
            {p.page ? (
              <button className="linkish" onClick={() => onOpenPage(p.page!)}>
                {p.owner}
              </button>
            ) : (
              <span>{p.owner}</span>
            )}
            <span className="muted small">
              {p.items.length}
              {p.overdue > 0 && <span className="danger"> · {p.overdue} overdue</span>}
            </span>
            <span className="spacer" />
            <button onClick={() => copy(p.owner, p.nudge)} title={p.nudge}>
              {copied === p.owner ? "Copied" : "Copy a nudge"}
            </button>
          </div>
          <ul className="plain">
            {p.items.map((i) => (
              <li key={i.id} className="small">
                {i.text}
                {i.due && <span className={i.overdue ? "danger" : "muted"}> 📅 {i.due}</span>}
                {i.since && <span className="muted"> · asked {i.since}</span>}{" "}
                <button className="srclink" onClick={() => onOpenPage(i.path)} title={i.path}>
                  from {i.path.split("/").pop()!.replace(/\.md$/, "")}
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

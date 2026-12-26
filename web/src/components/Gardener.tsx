// The gardener's change set (F-029): a nightly tidy-up of the wiki that waits
// for the owner. Accepting applies every ticked change in one commit; the
// unticked ones and a rejected set are not proposed again.
import { useCallback, useEffect, useState } from "react";
import { api } from "../api";

export type GardenChange = { key: string; kind: string; path: string; reason: string; diff: string };
export type GardenSet = {
  id: string;
  created: string;
  status: string;
  changes: GardenChange[];
  notes: string[];
  more: number;
};
type Answer = { id: string; status: string; applied: number; skipped: number; commit: string | null };

const KIND: Record<string, string> = {
  index: "Index",
  supersede: "Older fact",
  schema: "AGENTS.md",
  archive: "Archive",
};

function DiffView({ diff }: { diff: string }) {
  return (
    <pre className="garden-diff">
      {diff.split("\n").map((l, i) => (
        <span key={i} className={l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : l.startsWith("@@") ? "hunk" : ""}>
          {l}
          {"\n"}
        </span>
      ))}
    </pre>
  );
}

export function Gardener({ onChanged }: { onChanged?: () => void }) {
  const [set, setSet] = useState<GardenSet | null>(null);
  const [left, setLeft] = useState<Set<string>>(new Set()); // keys left out
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const r = await api<{ current?: GardenSet | null }>("/gardener");
      const cur = r?.current && Array.isArray(r.current.changes) ? r.current : null;
      setSet(cur);
      setLeft(new Set());
    } catch {
      /* an extra on this screen: leave it out when it cannot load */
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const answer = async (decision: "accept" | "reject") => {
    if (!set) return;
    setBusy(decision);
    setError(null);
    setDone(null);
    try {
      const r = await api<Answer>(`/gardener/${encodeURIComponent(set.id)}`, {
        method: "POST",
        body: { decision, skip: [...left] },
      });
      setDone(
        r.status === "accepted"
          ? `Applied ${r.applied} change${r.applied === 1 ? "" : "s"}${r.skipped ? `, left out ${r.skipped}` : ""}.`
          : "Turned down. These changes will not be proposed again.",
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
      await load();
      onChanged?.();
    }
  };

  const toggle = (key: string) =>
    setLeft((s) => {
      const n = new Set(s);
      if (n.has(key)) n.delete(key);
      else n.add(key);
      return n;
    });

  if (!set && !done && !error) return null;
  const ticked = set ? set.changes.length - left.size : 0;
  return (
    <section className="garden">
      <h3>Wiki tidy-up</h3>
      {error && <div className="error">{error}</div>}
      {done && <div className="notice">{done}</div>}
      {set && (
        <>
          <p className="muted small">
            The gardener read the wiki on {set.created.slice(0, 16).replace("T", " ")} and proposes {set.changes.length}{" "}
            change{set.changes.length === 1 ? "" : "s"}
            {set.more ? ` (${set.more} more next time)` : ""}. Nothing changes until you accept; untick what you do not want.
          </p>
          <div className="card">
            {set.changes.map((c) => (
              <div key={c.key} className="garden-change">
                <label className="check">
                  <input
                    type="checkbox"
                    aria-label={`Include ${c.key}`}
                    checked={!left.has(c.key)}
                    onChange={() => toggle(c.key)}
                  />
                  <span className={`pill garden-${c.kind}`}>{KIND[c.kind] ?? c.kind}</span>
                  <span>{c.reason}</span>
                </label>
                <details>
                  <summary>Show the change</summary>
                  <div className="muted small mono">{c.path}</div>
                  <DiffView diff={c.diff} />
                </details>
              </div>
            ))}
            <div className="row">
              <button className="primary" disabled={busy !== null || ticked === 0} onClick={() => answer("accept")}>
                {busy === "accept" ? "Applying…" : ticked === set.changes.length ? "Accept all" : `Accept ${ticked}`}
              </button>
              <button disabled={busy !== null} onClick={() => answer("reject")}>
                Reject all
              </button>
            </div>
          </div>
          {set.notes.length > 0 && (
            <details className="hlist">
              <summary>
                For a later look <span className="pill">{set.notes.length}</span>
              </summary>
              <ul className="plain">
                {set.notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}
    </section>
  );
}

// A button that asks the gardener for a change set now (on the Wiki health page).
export function GardenNow({ onDone }: { onDone?: () => void }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const run = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const r = await api<{ current: GardenSet | null }>("/gardener/run", { method: "POST" });
      const n = r.current?.changes.length ?? 0;
      setMsg(n ? `${n} change${n === 1 ? "" : "s"} proposed: see Waiting for you.` : "Nothing to tidy up.");
      onDone?.();
    } catch (e) {
      setMsg((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="row">
      <button disabled={busy} onClick={run} title="Index lines, older facts and AGENTS.md additions, for you to accept">
        {busy ? "Reading the wiki…" : "Propose a tidy-up"}
      </button>
      {msg && <span className="muted small">{msg}</span>}
    </div>
  );
}

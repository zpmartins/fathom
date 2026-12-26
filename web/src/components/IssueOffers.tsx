// Two-way issue to-dos (F-048): you ticked a to-do linked to an issue that is
// not done in the tracker. Move to done makes the issue's transition into done; Not
// now leaves the issue as it is and is not asked again.
import { useCallback, useEffect, useState } from "react";
import { api } from "../api";

export type IssueOffer = { id: string; action: string; key: string; text: string; status: string; created: string };

export function IssueOffers({ onChanged }: { onChanged?: () => void }) {
  const [offers, setOffers] = useState<IssueOffer[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const r = await api<{ offers?: IssueOffer[] }>("/issue-todos/offers");
      setOffers(Array.isArray(r?.offers) ? r.offers : []);
    } catch {
      /* an extra on this screen: leave it out when it cannot load */
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const answer = async (o: IssueOffer, decision: "move" | "dismiss") => {
    setBusy(o.id);
    setError(null);
    setDone(null);
    try {
      const r = await api<{ result: string }>(`/issue-todos/offers/${encodeURIComponent(o.id)}`, { method: "POST", body: { decision } });
      setDone(r.result);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
      await load();
      onChanged?.();
    }
  };

  if (!offers.length && !done && !error) return null;
  return (
    <section className="issue-offers">
      <h3>Issues to move</h3>
      <p className="muted small">You ticked these to-dos in Fathom, but their issues are not done yet.</p>
      {done && <div className="notice">{done}</div>}
      {error && <div className="error">{error}</div>}
      {offers.map((o) => (
        <div key={o.id} className="card capture-review-item">
          <div className="card-title">
            <span className="pill approval">🎫 {o.key}</span>
            <span>
              is <b>{o.status}</b>
            </span>
          </div>
          <div className="mcp-what">You ticked: {o.text}</div>
          <div className="row">
            <button className="primary" disabled={busy !== null} onClick={() => answer(o, "move")}>
              {busy === o.id ? "Working…" : "Move to done"}
            </button>
            <button disabled={busy !== null} onClick={() => answer(o, "dismiss")}>
              Not now
            </button>
          </div>
        </div>
      ))}
    </section>
  );
}

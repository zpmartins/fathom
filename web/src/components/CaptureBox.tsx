import { useEffect, useRef, useState } from "react";
import { api, type Logged, type TurnResult } from "../api";
import { useNames } from "../naming";
import { PreviewLine, usePreview } from "./worklog";

type Kind = "todo" | "note" | "log" | "decision" | "clip";
type Captured = { kind: Kind; text: string; owner: string | null; due: string | null; id: string | null; log?: Logged };
type Clipped = { path: string; title: string; url: string; chars: number; commit: string | null };

// Quick capture (the Capture button, the C key, or the installed app's
// "Capture" shortcut): a to-do or a note goes into the inbox page at once,
// with no model call. A to-do may say who and when: "@Ana by friday". A
// worklog line ("log:", or the third tab) goes on its day's worklog page,
// with the people, platforms, initiatives and communities it names linked
// (F-021). A to-do that names a page after its kind word ("in the guild
// Architecture") is tagged with it (F-023). A web page (the fourth tab) is
// saved as a source in raw/web/ with no model call; "File into the wiki"
// then asks the librarian to file it (F-032).
export function CaptureBox({ onClose, onSaved }: { onClose: () => void; onSaved?: () => void }) {
  const names = useNames();
  const [text, setText] = useState("");
  const [kind, setKind] = useState<Kind>("todo");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<Captured[]>([]);
  const [clips, setClips] = useState<(Clipped & { filed?: string })[]>([]);
  const [filing, setFiling] = useState<string | null>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const typedLog = /^\s*(log|worklog)\s*[:-]/i.test(text);
  const preview = usePreview(
    kind === "clip" ? "" : text.replace(/^\s*(log|worklog)\s*[:-]\s*/i, ""),
    kind === "log" || typedLog,
  );

  useEffect(() => {
    input.current?.focus();
  }, []);

  const save = async () => {
    if (!text.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      if (kind === "clip") {
        const c = await api<Clipped>("/clip", { method: "POST", body: { url: text.trim() } });
        setClips((s) => [c, ...s].slice(0, 5));
        setText("");
        onSaved?.();
        return;
      }
      // To-do is the default, so a typed "note:" can still make a note.
      const body = kind === "todo" ? { text } : { text, kind };
      const c = await api<Captured>("/capture", { method: "POST", body });
      setSaved((s) => [c, ...s].slice(0, 5));
      setText("");
      onSaved?.();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      input.current?.focus();
    }
  };

  const fileClip = async (path: string) => {
    setFiling(path);
    setError(null);
    try {
      const r = await api<TurnResult>("/clip/file", { method: "POST", body: { path } });
      const filed = r.interrupt ? `waits for your answer: see ${names.waiting}` : "filed";
      setClips((s) => s.map((c) => (c.path === path ? { ...c, filed } : c)));
      onSaved?.();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setFiling(null);
    }
  };

  return (
    <div className="palette-back" onMouseDown={onClose}>
      <div
        className="palette capture"
        role="dialog"
        aria-label="Capture"
        onMouseDown={(e) => e.stopPropagation()}
        onKeyDown={(e) => {
          if (e.key === "Escape") onClose();
        }}
      >
        <div className="seg-control capture-kind">
          <button className={kind === "todo" ? "on" : ""} onClick={() => setKind("todo")}>
            {names.task}
          </button>
          <button className={kind === "note" ? "on" : ""} onClick={() => setKind("note")}>
            Note
          </button>
          <button className={kind === "log" ? "on" : ""} onClick={() => setKind("log")}>
            {names.worklog}
          </button>
          <button className={kind === "clip" ? "on" : ""} onClick={() => setKind("clip")}>
            Web page
          </button>
        </div>
        <textarea
          ref={input}
          rows={2}
          aria-label="What to capture"
          placeholder={
            kind === "todo"
              ? "Ask Ana about the Atlas budget @Ana by friday"
              : kind === "note"
                ? "Ravi prefers invoices before the 5th"
                : kind === "log"
                  ? "Checked the rollout with Ana of the project billing for 45m"
                  : "https://example.com/an-article-worth-keeping"
          }
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              save();
            }
          }}
        />
        {preview && text.trim() && <PreviewLine p={preview} n={names} />}
        <div className="row capture-foot">
          <span className="muted small">
            {kind === "todo"
              ? "@Name for who, “by friday”, “tomorrow” or a date for when. Enter saves."
              : kind === "note"
                ? "Lands in the inbox; Fathom can file it into the right page later. Enter saves."
                : kind === "log"
                  ? "Names become links; “yesterday”, “for 45m” work. Enter saves."
                  : "Saves the page's text as a source, no model needed. Enter saves."}
          </span>
          <span className="spacer" />
          <button className="primary" disabled={busy || !text.trim()} onClick={save}>
            {busy ? "Saving…" : "Save"}
          </button>
        </div>
        {error && <div className="error">{error}</div>}
        {clips.length > 0 && (
          <ul className="plain capture-done">
            {clips.map((c) => (
              <li key={c.path}>
                ✓ Web page: {c.title} <span className="muted">· {c.path}</span>{" "}
                {c.filed ? (
                  <span className="muted">· {c.filed}</span>
                ) : (
                  <button className="link" disabled={filing !== null} onClick={() => fileClip(c.path)}>
                    {filing === c.path ? "Filing…" : "File into the wiki"}
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
        {saved.length > 0 && (
          <ul className="plain capture-done">
            {saved.map((c, i) => (
              <li key={i}>
                ✓ {c.kind === "todo" ? names.task : c.kind === "log" ? names.worklog : c.kind === "decision" ? "Decision" : "Note"}: {c.text}
                {c.log && (
                  <span className="muted">
                    {" "}
                    · {c.log.day}
                    {c.log.time && ` ${c.log.time}`}
                  </span>
                )}
                {c.owner && <span className="muted"> · {c.owner}</span>}
                {c.due && <span className="muted"> · due {c.due}</span>}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

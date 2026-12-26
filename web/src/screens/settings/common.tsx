import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api } from "../../api";

export function useLoad<T>(path: string) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reload = useCallback(() => {
    api<T>(path)
      .then((d) => {
        setData(d);
        setError(null);
      })
      .catch((e) => setError((e as Error).message));
  }, [path]);
  useEffect(() => {
    reload();
  }, [reload]);
  return { data, error, reload };
}

export function Switch({
  checked,
  onChange,
  label,
  disabled,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label?: string;
  disabled?: boolean;
}) {
  return (
    <label className="switch" onClick={(e) => e.stopPropagation()}>
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span className="track" />
      {label}
    </label>
  );
}

export function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: ReactNode;
  children: ReactNode;
}) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
      {hint && <small>{hint}</small>}
    </label>
  );
}

export function SourcePill({ source }: { source: string }) {
  const text = { builtin: "built-in", override: "customised", custom: "yours" }[source] ?? source;
  const cls = source === "builtin" ? "pill" : source === "override" ? "pill waiting" : "pill done";
  return <span className={cls}>{text}</span>;
}

// Runs an API call with a busy flag, a status line and an error line.
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  async function run<T>(fn: () => Promise<T>, done?: string): Promise<T | undefined> {
    setBusy(true);
    setError(null);
    setMsg(null);
    try {
      const out = await fn();
      if (done) setMsg(done);
      return out;
    } catch (e) {
      setError((e as Error).message);
      return undefined;
    } finally {
      setBusy(false);
    }
  }
  const status = (
    <>
      {msg && <div className="notice">{msg}</div>}
      {error && <div className="error">{error}</div>}
    </>
  );
  return { busy, run, status, setMsg, setError };
}

export const del = <T = unknown,>(path: string) => api<T>(path, { method: "DELETE" });

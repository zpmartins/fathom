// Workflow runs stopped at an approval stop or before sending to a remote
// agent (F-043, F-042), in Waiting for you.
// A run waiting on a tool's question shows here as that question instead.
import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { RunPanel, type Run } from "../screens/settings/Workflows";

export function WorkflowWaits({ onChanged }: { onChanged?: () => void }) {
  const [runs, setRuns] = useState<Run[]>([]);
  const load = useCallback(() => {
    api<{ runs: Run[] }>("/workflow-runs/waiting")
      .then((d) => setRuns(Array.isArray(d?.runs) ? d.runs : []))
      .catch(() => setRuns([]));
  }, []);
  useEffect(load, [load]);
  if (runs.length === 0) return null;
  return (
    <div className="wf-waits">
      {runs.map((r) => (
        <RunPanel
          key={r.run_id}
          run={r}
          onChange={() => {
            load();
            onChanged?.();
          }}
          onClose={() => setRuns((all) => all.filter((x) => x.run_id !== r.run_id))}
        />
      ))}
    </div>
  );
}

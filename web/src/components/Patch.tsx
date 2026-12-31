// One file's diff, without git's header lines; + and - lines coloured.
export function Patch({ text }: { text: string }) {
  const all = text.split("\n");
  const start = all.findIndex((l) => l.startsWith("@@"));
  const lines = start < 0 ? [] : all.slice(start); // git's header lines go
  if (!lines.length) return <div className="muted">No text changes (a binary file, or only its mode).</div>;
  return (
    <pre className="diff">
      {lines.map((l, i) => (
        <div key={i} className={l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : l.startsWith("@@") ? "hunk" : ""}>
          {l || " "}
        </div>
      ))}
    </pre>
  );
}

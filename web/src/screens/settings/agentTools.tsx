import { useState } from "react";

export const TOOL_HELP: Record<string, string> = {
  files: "write wiki pages",
  search: "search the wiki",
  graph: "follow links",
  save_source: "save raw sources",
  lint: "wiki health checks",
  claims: "facts with source and date",
  code: "read bound repositories",
  actions: "action items",
  portfolio: "status checks",
  contacts: "find duplicate people",
  meetings: "meeting gaps, transcripts",
  notes: "working notes",
  systems: "corporate systems",
  drafts: "draft replies for you to send",
  attach: "keep received files",
  "tools.py": "this folder's tools.py",
};

export function ToolPicker({
  tools,
  all,
  servers,
  onChange,
}: {
  tools: string[];
  all: string[];
  servers: string[];
  onChange: (t: string[]) => void;
}) {
  const [extra, setExtra] = useState("");
  const toggle = (t: string) =>
    onChange(tools.includes(t) ? tools.filter((x) => x !== t) : [...tools, t]);
  const mcpOptions = servers.map((s) => `mcp:${s}`);
  const others = tools.filter((t) => !all.includes(t) && !mcpOptions.includes(t));
  return (
    <div className="field">
      <span>Tools</span>
      <div className="chips">
        {all.map((t) => (
          <button
            type="button"
            key={t}
            title={TOOL_HELP[t]}
            className={tools.includes(t) ? "chip on" : "chip"}
            onClick={() => toggle(t)}
          >
            {t}
          </button>
        ))}
        {mcpOptions.map((t) => (
          <button
            type="button"
            key={t}
            title="all tools of this MCP server"
            className={tools.includes(t) ? "chip on" : "chip"}
            onClick={() => toggle(t)}
          >
            {t}
          </button>
        ))}
        {others.map((t) => (
          <button type="button" key={t} className="chip on" onClick={() => toggle(t)} title="click to remove">
            {t} ✕
          </button>
        ))}
      </div>
      <div className="row">
        <input
          className="mono"
          placeholder="mcp:server/glob?  or  system:name"
          value={extra}
          onChange={(e) => setExtra(e.target.value)}
          style={{ flex: 1 }}
        />
        <button
          type="button"
          disabled={!extra.trim()}
          onClick={() => {
            if (!tools.includes(extra.trim())) onChange([...tools, extra.trim()]);
            setExtra("");
          }}
        >
          Add
        </button>
      </div>
    </div>
  );
}

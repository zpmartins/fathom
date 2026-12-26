import { useState } from "react";
import { Agents } from "./settings/Agents";
import { Appearance } from "./settings/Appearance";
import { Doctor } from "./settings/Doctor";
import { Approvals } from "./settings/Approvals";
import { Import } from "./settings/Import";
import { Keys } from "./settings/Keys";
import { McpServers } from "./settings/Mcp";
import { ToolDecisions } from "./settings/ToolDecisions";
import { Monitoring } from "./settings/Monitoring";
import { Plugins } from "./settings/Plugins";
import { Schedules } from "./settings/Schedules";
import { Systems } from "./settings/Systems";
import { Usage } from "./settings/Usage";
import { Workflows } from "./settings/Workflows";
import { useNames } from "../naming";

const TABS = [
  { id: "agents", label: "Agents", hint: "who does the work" },
  { id: "workflows", label: "Workflows", hint: "chains of agents" },
  { id: "keys", label: "Keys & models", hint: "API keys, models" },
  { id: "plugins", label: "Integrations", hint: "your mail, chat, issues" },
  { id: "mcp", label: "MCP servers", hint: "tools from other apps" },
  { id: "approvals", label: "Approvals", hint: "what runs without asking" },
  { id: "tools", label: "Tool decisions", hint: "every tool, one page" },
  { id: "systems", label: "Systems", hint: "corporate APIs and portals" },
  { id: "schedules", label: "Schedules", hint: "routines on a timer" },
  { id: "usage", label: "Usage", hint: "model cost, monthly budget" },
  { id: "monitoring", label: "Monitoring", hint: "agent runs in LangSmith" },
  { id: "import", label: "Import notes", hint: "Obsidian, Notion, Markdown" },
  { id: "appearance", label: "Appearance", hint: "theme, notifications, names" },
  { id: "doctor", label: "Setup check", hint: "ready for a real run?" },
] as const;
export type Tab = (typeof TABS)[number]["id"];

export function Settings({ onOpenThread, initial = "agents" }: { onOpenThread?: (id: string) => void; initial?: Tab }) {
  const [tab, setTab] = useState<Tab>(initial);
  const names = useNames();
  return (
    <div className="settings">
      <nav className="settings-nav">
        {TABS.map((t) => (
          <button key={t.id} className={tab === t.id ? "file active" : "file"} onClick={() => setTab(t.id)}>
            {t.id === "workflows" ? names.workflows : t.label}
            <div className="hint">{t.hint}</div>
          </button>
        ))}
      </nav>
      <div className="settings-body">
        <div className="human-only" role="note">
          <span aria-hidden>🔒</span>
          Only you can change anything on this screen. Agents are blocked from changing it, here, in the files behind it or through Fathom's API.
        </div>
        {tab === "agents" && <Agents />}
        {tab === "workflows" && <Workflows />}
        {tab === "keys" && <Keys />}
        {tab === "plugins" && <Plugins />}
        {tab === "mcp" && <McpServers />}
        {tab === "approvals" && <Approvals />}
        {tab === "tools" && <ToolDecisions />}
        {tab === "systems" && <Systems />}
        {tab === "schedules" && <Schedules />}
        {tab === "usage" && <Usage />}
        {tab === "monitoring" && <Monitoring />}
        {tab === "import" && <Import onOpenThread={onOpenThread} />}
        {tab === "appearance" && <Appearance />}
        {tab === "doctor" && <Doctor onSetupModel={() => setTab("keys")} />}
      </div>
    </div>
  );
}

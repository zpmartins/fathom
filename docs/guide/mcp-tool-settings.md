# Setting what MCP tools may do

An MCP server (your mail, calendar, issue tracker, team wiki, a browser) offers Fathom a list of **tools**. You decide, tool by tool, what each one may do. This page shows how, in pictures first.

The rules behind it are in [approval policy](../architecture/approval-policy.md#mcp-tools-one-setting-per-tool); the reasoning is in [ADR-0016](../decisions/0016-mcp-tool-settings-and-human-only-settings.md).

**The whole how-to on one screen:**

![Settings → MCP servers with the six steps marked: open the screen, open a server, Test, choose per tool, use suggestions, review a changed tool](images/mcp-tool-settings/0-how-to-steps-light.png)

## 1. Three choices per tool, and one safe default

```mermaid
flowchart LR
  tool[A tool from an MCP server] --> choice{Your setting}
  choice -->|Run| run[Runs without asking]
  choice -->|Ask me| ask[Waits for you in<br/>Waiting for you]
  choice -->|Block| block[Never runs;<br/>the agent is told]
  choice -->|not set| default[Asks you, every time]
  classDef green fill:#e3f4ea,stroke:#2f8a57,color:#1d5a38
  classDef amber fill:#fdf0d8,stroke:#b7791f,color:#7a4f12
  classDef red fill:#fbe3e1,stroke:#c0392b,color:#7f241b
  class run green
  class ask,default amber
  class block red
```

A tool you have not set **always asks**. Nothing runs on its own until you say so.

## 2. Setting a server's tools, step by step

```mermaid
sequenceDiagram
  actor You
  participant S as Settings → MCP servers
  participant F as Fathom
  participant M as MCP server
  You->>S: open the server, press Test
  S->>F: start the server
  F->>M: what tools do you offer?
  M-->>F: search_issues, add_comment, delete_issue, ...
  F->>F: record each tool (mcp_tools.json)
  F-->>S: the list, each "not set, asks"
  You->>S: Use suggestions (or choose tool by tool)
  S->>F: save each tool's setting
  F-->>S: Run / Ask me / Block on every row
```

1. Open **Settings → MCP servers** and click the server's row. The list shows how many of its tools are not set yet.

   ![The MCP servers list with a server open, its tools and their settings](images/mcp-tool-settings/1-tools-light.png)

2. Press **Test**. Fathom starts the server and records every tool it offers, with its description. Each new tool shows **not set, asks**, and the line under it says what your approval rules suggest.

3. Choose for each tool: **Run**, **Ask me** or **Block**. The choice is saved at once. **clear** takes a setting away (the tool then asks).

   ![Choosing Run, Ask me or Block on one tool](images/mcp-tool-settings/2-choose-dark.png)

4. Two shortcuts for the tools not set yet: **Use suggestions** gives each one what your approval rules suggest (reads run, sending asks, deleting is blocked, for the integrations Fathom ships), and **Set the rest to Ask me** makes them all ask.

The same in a terminal:

```bash
fathom mcp-servers test tracker                       # start it and record its tools
fathom mcp-servers tools tracker                      # each tool and its setting
fathom mcp-servers set tracker allow search_issues get_issue
fathom mcp-servers set tracker deny delete_issue
fathom mcp-servers set tracker unset add_comment      # back to "asks"
```

## 3. When a server changes a tool

A setting covers the tool **as it was when you set it**. If a new version of the server changes a tool's description or what it takes, Fathom notices and the tool asks again until you look at it.

```mermaid
stateDiagram-v2
  [*] --> NotSet: the server offers a new tool
  NotSet --> Set: you choose Run, Ask me or Block
  Set --> Changed: the server changes the tool's<br/>description or inputs
  Changed --> Set: you choose again
  Set --> NotSet: you press clear
  NotSet: not set, asks
  Set: your setting decides
  Changed: changed, asks (Block stays blocked)
```

![A changed tool shows "changed, asks"](images/mcp-tool-settings/3-changed-light-nautical.png)

A tool the server no longer offers stays in the list, greyed, marked **no longer offered**; its setting is kept in case it comes back unchanged.

## 4. What decides an MCP tool call

```mermaid
flowchart TD
  call[An agent calls an MCP tool] --> locked{Does it touch Fathom's settings?<br/>the Fathom home, an agents folder,<br/>Fathom's own web server}
  locked -->|yes| deny1[Blocked, always]
  locked -->|no| rule{A deny rule in<br/>approvals.yaml?}
  rule -->|yes| deny2[Blocked]
  rule -->|no| setting{Your setting<br/>for this tool}
  setting -->|Run| cond{An ask rule with a<br/>condition matches?<br/>e.g. mail to outside}
  cond -->|yes| ask2[Asks]
  cond -->|no| run[Runs]
  setting -->|Ask me| ask[Asks]
  setting -->|Block| deny3[Blocked]
  setting -->|not set, or changed| ask3[Asks]
```

- Your approval rules can still **block** a tool, or make it **ask** for some calls (a rule with a `when` condition), but they can no longer let a tool run. Only your setting can.
- Answering a tool's prompt with **Always allow** or **Always deny** sets that tool.
- When you have approved a tool three times and never rejected it, **Waiting for you** offers to set it to Run.

### Every tool on one page

**Settings → Tool decisions** shows every tool of every agent with what it gets today, so you can check the whole picture at once. Filter by agent or by **Runs**, **Asks**, **Blocked**, **Not set** and **Acts outside** (tools that run now but ask once a mail or web page was read). MCP tools can be set right there.

![Settings → Tool decisions, the mail server's tools in dark nautical style](images/tool-decisions/2-mcp-tools-dark-nautical.png)

## 5. Only you change settings

```mermaid
flowchart LR
  you([You]) -->|Settings screen| settings[(Settings:<br/>config, approvals,<br/>MCP servers and tools,<br/>keys, agents, systems)]
  you -->|fathom CLI or an editor| settings
  agent([Any agent]) -.->|blocked, whatever the rules say| settings
  client([Claude Code or another<br/>MCP client]) -.->|its token opens /mcp only| settings
```

No agent can change Fathom's settings. A tool call that names your Fathom home (where the settings and keys live) or an agents folder, even to read it, is blocked; so is any change to a system page under `wiki/systems/` (agents may still read those, to use the system) and any call to Fathom's own web server. That holds from any source and whatever `approvals.yaml` or an answer says. The Settings screen says so at the top:

![The note at the top of Settings](images/mcp-tool-settings/4-human-only-dark-formal.png)

So a new corporate system is added by you, in **Settings → Systems** or with `fathom systems add`. Asked in chat, the `corp-systems` agent proposes the system's details for you to add.

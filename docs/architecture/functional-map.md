# Functional map: what Fathom does, and how you use it

This page shows Fathom from the user's side: the features, the screens, and the main things you do with them. For the parts inside, see the [technical map](technical-map.md).

The web UI can call things by different names (Settings → Appearance: plain, formal, nautical, Galaxy, Epic quest, Pirates or [your own](../features/F-050-own-naming-styles.md)). This page uses the vault's names: **initiatives**, **platforms** and **tasks**. In the plain naming they show as goals, projects and to-dos.

## 1. The features at a glance

Everything goes into one vault of linked markdown pages. Agents keep it current, and you stay in control of anything that matters.

```mermaid
flowchart TB
  subgraph IN["Bring knowledge in"]
    direction LR
    cap["Live meeting capture<br/>type comments during the meeting"]
    ing["Ingest a document<br/>fathom ingest, save_source"]
    imp["Import notes<br/>Obsidian, Notion, Markdown"]
    files["Received files<br/>dropped on an initiative or platform,<br/>email attachments"]
    mail["Email and calendar<br/>inbox routine, meeting prep"]
    mcap["Capture from email<br/>[fathom] in the subject,<br/>safe senders only"]
    sys["Corporate systems<br/>internal APIs and portals"]
  end

  subgraph KB["One vault you own"]
    direction LR
    agents(["Agents compile and link pages"]) --> wiki[("Wiki pages<br/>people, orgs, meetings,<br/>initiatives, platforms,<br/>communities, concepts")]
  end

  subgraph USE["Use it"]
    direction LR
    chat["Ask in chat<br/>answers with citations"]
    search["Search<br/>by meaning and keyword"]
    tasks["Tasks<br/>one list, due dates, done"]
    status["Initiatives and platforms<br/>status pages, dashboards"]
    comm["Communities (guilds)<br/>regular gatherings, members, meetings"]
    people["People and graph<br/>who is involved where"]
    digest["What changed<br/>weekly digest, diffs, undo"]
    wlog["Worklog<br/>your lines and Fathom activity, by day and week"]
    health["Wiki health<br/>citations, links, freshness by week<br/>your evaluation questions"]
  end

  subgraph CTRL["You stay in control"]
    direction LR
    appr["Approvals<br/>allow, ask or deny per tool<br/>one setting per MCP tool<br/>settings: owner only"]
    guardo["Outside-content guard<br/>after a mail or web page is read,<br/>sending or changing outside asks"]
    att["Waiting for you<br/>questions, approvals, notices"]
    cost["Usage and budget<br/>cost per agent, limits that ask"]
    bak["Nightly backup<br/>to a private git remote"]
  end

  IN --> KB --> USE
  CTRL -. governs .-> KB
  KB -. "MCP server (read, capture, write, agents)" .-> ext["Other AI tools<br/>Claude Desktop, Claude Code, IDEs"]
```

| Feature | What you get | Spec |
|---|---|---|
| Knowledge wiki | Raw sources become linked pages that agents keep current | [F-001](../features/F-001-knowledge-wiki.md) |
| Agents | A team of specialised agents; add your own as a folder or from Settings → Agents; try one with a **dry run** that lists what it would do without doing it; chain them in a **workflow** with branches and your checks, built by chat or by hand, with versions and schedules; hand a task to a trusted **remote agent** over A2A | [F-002](../features/F-002-agent-platform.md), [F-045](../features/F-045-agent-dry-run.md), [F-043](../features/F-043-agent-workflows.md), [F-042](../features/F-042-remote-agents-a2a.md) |
| Easy agents | Describe an agent in a sentence (or ask in chat) and review the draft: tools, schedule, approval rules; import, export, duplicate | [F-022](../features/F-022-easy-agents.md) |
| Meeting capture | Type comments live; Fathom writes the notes and asks what is missing | [F-003](../features/F-003-live-meeting-capture.md) |
| Action items | One list of tasks from meetings, email, initiatives, platforms and communities; a to-do that names an issue in your tracker follows it both ways ([F-048](../features/F-048-issue-todos.md)) | [F-004](../features/F-004-action-items.md), [F-048](../features/F-048-issue-todos.md) |
| People and network | Contacts, orgs and an interactive graph; a 1:1 card for each person you meet often ([F-047](../features/F-047-one-on-ones.md)) | [F-005](../features/F-005-contacts-network.md), [F-009](../features/F-009-network-graph.md) |
| Initiatives and platforms | Status pages, scope tables, portfolio tables, progress dashboards, a decision log on each page ([F-046](../features/F-046-decision-log.md)), status published to your team's wiki after a preview ([F-049](../features/F-049-status-publish.md)) | [F-006](../features/F-006-initiatives-platforms.md) |
| Communities | Pages for regular gatherings on a subject (communities of practice, guilds, forums): purpose, cadence, members, meetings, tasks, files; called groups, communities or guilds | [F-023](../features/F-023-communities.md) |
| Capture from email | Mail yourself `[fathom] …` from anywhere: a to-do, note, idea or worklog line, from your safe senders only, with no model; `[fathom task]`, `[fathom idea]`, `[fathom note]`, `[fathom log]` name the kind; optionally each waits for review first; its files can be kept and linked ([F-041](../features/F-041-mail-attachments.md)); `[fathom event]` adds a calendar event once you press Add to calendar ([F-038](../features/F-038-calendar-capture.md)) | [F-037](../features/F-037-mail-capture.md), [F-040](../features/F-040-typed-subject-tags.md), [F-039](../features/F-039-capture-review.md), [F-041](../features/F-041-mail-attachments.md), [F-038](../features/F-038-calendar-capture.md) |
| Outside-content guard | Once a chat has read a mail, a web page or another system, anything that sends or changes things outside the vault asks you, with the sources shown | [F-044](../features/F-044-outside-content-guard.md) |
| Email and calendar | Inbox triage that learns from your answers, daily brief, meeting prep | [F-007](../features/F-007-email-calendar.md) |
| Corporate systems | Query internal APIs and portals within limits you set | [F-008](../features/F-008-corporate-systems.md) |
| Search | Semantic and keyword search, related pages | [F-010](../features/F-010-vector-search.md) |
| Web UI | Every screen below | [F-011](../features/F-011-web-ui.md) |
| MCP server | Fathom's read tools, quick capture, prompts, and the agents you offer, for other AI tools; whatever an agent would do outside Fathom for them waits for you | [F-012](../features/F-012-mcp-server.md) |
| Wider intake and forgetting | Web pages clipped into sources, images described by a model, a page as Marp slides, and old unused records proposed for the archive by the gardener | [F-032](../features/F-032-intake-forgetting.md) |
| Graph- and time-aware search | Every search is ranked again by the links between its results (personalized PageRank) and by how new the pages are; `until` and `recent` for period and "latest" questions | [F-031](../features/F-031-graph-time-search.md) |
| Themes | What runs across the wiki: groups of pages that link to each other, as theme pages with a generated summary, refreshed nightly | [F-030](../features/F-030-themes.md) |
| Gardener | Every night, a tidy-up of the wiki proposed as one change set (index lines, older facts struck through, additions to `AGENTS.md`) that the owner accepts or rejects | [F-029](../features/F-029-gardener.md) |
| Coding agents file back | Over MCP, a tool such as Claude Code files a decision, a source or a ticked task; each waits for the owner's approval | [F-028](../features/F-028-mcp-write.md) |
| Approval policy | Which tools run freely, which ask, which are blocked; every tool's decision on one page in Settings → Tool decisions | [F-013](../features/F-013-approval-policy.md) |
| Notes import | Bring an existing notes archive in, note by note | [F-017](../features/F-017-notes-import.md) |
| Weekly digest | Tasks done and due, status changes, meetings and pages changed | [F-018](../features/F-018-weekly-digest.md) |
| Integrations | Any mail, calendar, chat, issue or wiki tool with an MCP server: connections say which server does which job, plugins bring agents for them ([ADR-0018](../decisions/0018-platform-independent-connections.md)) | [F-019](../features/F-019-integration-plugins.md) |
| Received files | Files kept with their initiatives, platforms and communities, their text read for search, summarised on request | [F-020](../features/F-020-received-files.md) |
| Repositories as sources | Local clones read with git (read-only) into repository and module pages: modules and their dependencies, symbols, stack, interfaces, decisions, owners, work items; refreshed per commit; the code-analyst agent explains them | [F-026](../features/F-026-code-sources.md) |
| Code analysis | Per repository and on the platform dashboard's Code card: work items with no commit, commits with no work item, undocumented API operations, delivery trace, hotspots, knowledge risk (bus factor), test presence, shared dependencies, drift from the platform page | [F-027](../features/F-027-code-analysis.md) |
| Facts with source and date | Claim lines with their source and as-of date; struck, not deleted, when replaced; checks for no source, old, changed and contradicting facts; what the wiki held on a day | [F-025](../features/F-025-claims.md) |
| Wiki health and evaluation | How well the wiki is kept (sources cited, links, index, freshness) by week, with no model; the owner's evaluation questions scored | [F-024](../features/F-024-wiki-health.md) |
| Worklog | What you worked on, by day and week: lines you write (names linked to people, platforms, initiatives, communities) and what you did in Fathom; filter by any of them | [F-021](../features/F-021-worklog.md) |

## 2. The screens

`fathom serve` starts the web UI (default `http://127.0.0.1:8765`). The top bar has eleven tabs (the app opens on Today), a bell for what waits for you, a search box (Ctrl+K) and the light/dark switch. Almost every screen also has a CLI command.

```mermaid
flowchart TB
  top["Top bar<br/>tabs · + Capture (C) · bell (waiting for you) · Ctrl+K search · light/dark switch"]
  top --> DAY & KNOW & PROG & Settings

  subgraph DAY["Daily work"]
    direction TB
    Today["<b>Today</b> (opens first)<br/>today's calendar: Join, Start notes, Prep<br/>due and overdue to-dos, what waits<br/>meetings to finish, daily brief<br/>waiting on others<br/>CLI: fathom agenda, fathom prep"]
    Chat["<b>Chat</b><br/>threads with the agents<br/>answers stream live, Stop button<br/>CLI: fathom chat, fathom ask"]
    Meetings["<b>Meetings</b><br/>start, type comments, end<br/>review questions, past meetings<br/>CLI: fathom meeting"]
    Actions["<b>Actions</b> (to-dos)<br/>overdue, due soon, filter by owner<br/>tick done, snooze, priority, repeat<br/>waiting on others<br/>CLI: fathom actions, fathom actions waiting"]
    Bell["<b>Approvals</b> (the bell)<br/>approve, reject, edit, several at once<br/>keys j k a r x o<br/>answer questions<br/>suggests always-allow rules<br/>replies to review: edit, Send, Discard"]
    Today ~~~ Chat ~~~ Meetings ~~~ Actions ~~~ Bell
  end

  subgraph KNOW["Knowledge"]
    direction TB
    Knowledge["<b>Knowledge</b><br/>wiki health first, browse pages<br/>diagrams drawn, block editor, diagram editor<br/>CLI: fathom search, fathom health"]
    People["<b>People</b><br/>contacts, orgs, involvement<br/>1:1 cards<br/>CLI: fathom people, fathom one-on-one"]
    Graph["<b>Graph</b><br/>interactive network, focus on a node<br/>CLI: fathom graph"]
    Knowledge ~~~ People ~~~ Graph
  end

  subgraph PROG["Progress"]
    direction TB
    Dashboard["<b>Dashboard</b><br/>overview, one initiative, one platform, one community<br/>status, progress, burn-up<br/>fleet, star, quest or treasure map by naming style"]
    Worklog["<b>Worklog</b><br/>a day or a week: your lines and Fathom activity<br/>filter by person, platform, initiative, community<br/>CLI: fathom log, fathom worklog"]
    Activity["<b>Activity</b><br/>what changed this week<br/>commit list, diffs, undo<br/>CLI: fathom digest"]
    Dashboard ~~~ Worklog ~~~ Activity
  end

  Settings["<b>Settings</b><br/>Agents: model, tools, prompt<br/>new from a sentence, template or file<br/>duplicate, export<br/>Keys and models: set up a model, write-only secrets<br/>MCP servers: add, Test,<br/>Run / Ask me / Block per tool<br/>Approvals: allow, ask, deny rules<br/>Systems: corporate APIs and portals<br/>Schedules: routines, backup<br/>Usage: cost per agent, prices, budget, limits<br/>Monitoring: agent runs in LangSmith, off by default<br/>Import notes<br/>Appearance: light or dark, colour theme, notifications, names<br/>Setup check: ready for a real run?"]
```

Screenshots of each screen are in [Fathom in pictures](../guide/visual-tour.md).

## 3. The main user flows

### A meeting, from capture to tasks

```mermaid
sequenceDiagram
  autonumber
  actor You
  participant UI as Meetings screen or CLI
  participant Cap as Capture file (raw/meetings/)
  participant Agent as Meetings agent
  participant Wiki as Wiki pages

  You->>UI: Start "Atlas steering"
  loop During the meeting (no model involved)
    You->>UI: Type a comment
    UI->>Cap: Append, with a timestamp
  end
  You->>UI: End (/end)
  UI->>Cap: Seal the capture and commit it
  You->>UI: Review the meeting
  UI->>Agent: Write the notes from the capture
  Agent-->>You: Questions about what is unclear
  You->>Agent: Answers
  Agent->>Wiki: Meeting page with decisions and tasks
  Wiki->>Wiki: Refresh tasks list, initiative, platform and community pages, people, graph
  Note over Wiki: One git commit, with its diff and an undo in Activity
```

### Anything an agent wants to do that needs your yes

```mermaid
flowchart LR
  call["An agent calls a tool<br/>e.g. send an email"] --> guard{"Touches settings?<br/>Fathom home, agents,<br/>system pages, web API"}
  guard -->|yes| blocked
  guard -->|no| pol{"Approval policy<br/>approvals.yaml, and for<br/>MCP tools your setting<br/>per tool (not set = ask)"}
  pol -->|allow| outside{"This chat read outside text<br/>and the call sends or<br/>changes things outside?"}
  outside -->|no| run["Runs"]
  outside -->|yes| wait
  pol -->|deny| blocked["Blocked, the agent is told"]
  pol -->|ask| wait["Waits for you<br/>bell, attention page,<br/>browser notice"]
  wait --> you{"You decide<br/>web UI or fathom chat"}
  you -->|approve| run
  you -->|edit| run
  you -->|reject, with a comment| blocked
  you -->|"always allow / always deny"| pol
  run --> log["Logged"]
```

Tools nobody has listed need approval (fail closed), and an MCP tool you have not set asks. Once a chat has read a mail, a web page or another system's text, a call that sends or changes things outside the vault waits for you even when set to Run, and the card names what was read ([when Fathom has read outside text](../guide/outside-content.md)). An MCP client cannot answer an approval, so its call is refused. Settings are yours alone: no agent can change them. See [setting what MCP tools may do](../guide/mcp-tool-settings.md).

### Bringing knowledge in

```mermaid
flowchart LR
  doc["A document<br/>fathom ingest"] --> raw
  arc["A notes archive<br/>Settings → Import notes,<br/>fathom import notes"] -->|"imported before?<br/>merge, duplicate or replace"| raw
  email["New email<br/>inbox routine"] --> raw
  file["A file you received<br/>Files card, fathom attach,<br/>email attachments (attach_file)"] --> raw
  cap["Meeting capture"] --> raw
  mcap["Mail to yourself<br/>[fathom] in the subject"] -->|"safe senders only,<br/>no model"| inbox[("wiki/inbox.md<br/>to-dos, notes, ideas")]
  raw[("raw/<br/>kept as-is, never edited")] --> lib["Librarian and other agents<br/>summarise, link, update pages"]
  lib --> wiki[("wiki/<br/>pages, index.md, log.md")]
  wiki --> derived["Generated blocks refreshed<br/>tasks, scope, portfolio, graph, attention"]
  derived --> commit["One git commit"]
  commit --> idx["Search index updated"]
```

### Capture from anywhere, by email

Fathom answers only the computer it runs on. Away from it, mail yourself.

```mermaid
flowchart LR
  you["You, on the phone:<br/>mail to yourself<br/>[fathom] Call Ana tomorrow"] --> box["Your mailbox<br/>(any mail server)"]
  box -->|"every 10 minutes"| chk{"Tag in the subject<br/>and a safe sender?"}
  chk -->|"yes"| kind{"Tag names a kind?"}
  kind -->|"[fathom task], [fathom idea],<br/>[fathom note], [fathom log]"| typed["That kind,<br/>no prefix needed"]
  kind -->|"plain [fathom]"| cap["Captured as typed:<br/>to-do, note:, idea:, log:"]
  kind -->|"[fathom other]"| skip
  typed --> rev{"Review captures first?"}
  chk -->|"no"| skip["Skipped, remembered,<br/>never captured"]
  cap --> rev
  rev -->|"off (default)"| today["To-dos and Today"]
  rev -->|"on"| wait["Waiting for you:<br/>Accept, Edit, Reject"]
  wait -->|"Accept"| today
```

See [F-037](../features/F-037-mail-capture.md), [F-040](../features/F-040-typed-subject-tags.md) and [F-039](../features/F-039-capture-review.md).

### Email that learns from you

```mermaid
flowchart LR
  e["New email"] --> n{"A working note<br/>covers it?"}
  n -->|yes| f["Filed as the note says"]
  n -->|no| q["Fathom asks you"]
  q --> a["Your answer"] --> c["You confirm a note"]
  c --> p["Note saved on the person, org,<br/>platform or initiative page"]
  p --> n
```

Only your own words become notes. A note never skips an approval. See [how it fits together](../guide/how-it-fits-together.md#how-the-inbox-learns).

### A working day

```mermaid
flowchart LR
  m["07:00 weekdays<br/>daily brief: calendar,<br/>tasks due, what waits"] --> d["During the day<br/>meetings captured, chat questions,<br/>inbox filed (when scheduled),<br/>a prep notice before each meeting"]
  d --> w["Bell and notices<br/>approve or answer"]
  w --> e["Overnight, 03:00<br/>vault backed up<br/>(if turned on)"]
  e --> f["Friday 16:00<br/>weekly review<br/>Monday: what changed digest<br/>(if turned on)"]
```

Schedules are the defaults in `config.yaml` and can be changed in Settings → Schedules. A longer walk-through is in [a working day](../guide/tutorials/a-working-day.md).

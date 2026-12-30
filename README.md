<p align="center">
  <img src="docs/images/front-page/banner.svg" alt="Fathom: your work knowledge, kept in order by AI agents, in files you own" width="100%">
</p>

<p align="center">
  <a href="#try-it-in-five-minutes"><b>Try it</b></a> ·
  <a href="#watch-the-demos"><b>Watch the demos</b></a> ·
  <a href="#what-you-can-do-with-it"><b>What it does</b></a> ·
  <a href="#how-it-works"><b>How it works</b></a> ·
  <a href="docs/guide/README.md"><b>User guide</b></a> ·
  <a href="docs/product/roadmap.md"><b>Roadmap</b></a> ·
  <a href="CHANGELOG.md"><b>Changelog</b></a>
</p>

Work knowledge ends up scattered across meeting notes, mail, calendars and people's heads. Fathom is a team of AI agents that gathers it into **one linked wiki that you own**, and keeps that wiki current. You read it, ask it questions, and approve anything that matters.

It runs on your own computer, with the AI model you choose, and stores everything as markdown files in git.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/front-page/today-dark.png">
  <img src="docs/images/front-page/today-light.png" alt="The Today screen: the day's meetings with Prep and Start notes, overdue to-dos, what waits for you and what others owe you" width="100%">
</picture>

Every screenshot on this page shows the made-up company that `fathom demo` creates. The app calls initiatives *goals* and platforms *projects* unless you pick other names in Settings.

## Watch the demos

Short videos, narrated in English and captioned. They show the made-up company that `fathom demo` creates, except the last one: that is an equally made-up pirate crew, in the Pirates theme. Choose one and it starts to play. If your browser starts it without sound, press **Turn sound on**. The files are in [docs/videos](docs/videos).

<table>
  <tr>
    <td width="36%"><a href="https://zpmartins.github.io/fathom/watch/#1-meet-fathom"><img src="docs/images/demo-videos/1-meet-fathom.jpg" alt="Play the video: Meet Fathom, 1:40" width="100%"></a></td>
    <td><a href="https://zpmartins.github.io/fathom/watch/#1-meet-fathom"><b>Meet Fathom</b></a> (1:40)<br>What it is, a quick tour, and how to try it. Start here.</td>
  </tr>
  <tr>
    <td width="36%"><a href="https://zpmartins.github.io/fathom/watch/#2-start-the-day"><img src="docs/images/demo-videos/2-start-the-day.jpg" alt="Play the video: Start the day, 1:22" width="100%"></a></td>
    <td><a href="https://zpmartins.github.io/fathom/watch/#2-start-the-day"><b>Start the day</b></a> (1:22)<br>Today, meeting prep, quick capture, to-dos and the worklog.</td>
  </tr>
  <tr>
    <td width="36%"><a href="https://zpmartins.github.io/fathom/watch/#3-meetings"><img src="docs/images/demo-videos/3-meetings.jpg" alt="Play the video: Meetings, 1:11" width="100%"></a></td>
    <td><a href="https://zpmartins.github.io/fathom/watch/#3-meetings"><b>Meetings</b></a> (1:11)<br>Live notes, the finished notes, and 1:1s.</td>
  </tr>
  <tr>
    <td width="36%"><a href="https://zpmartins.github.io/fathom/watch/#4-where-things-stand"><img src="docs/images/demo-videos/4-where-things-stand.jpg" alt="Play the video: Where things stand, 1:05" width="100%"></a></td>
    <td><a href="https://zpmartins.github.io/fathom/watch/#4-where-things-stand"><b>Where things stand</b></a> (1:05)<br>Dashboards, an answer with its sources, search and connections.</td>
  </tr>
  <tr>
    <td width="36%"><a href="https://zpmartins.github.io/fathom/watch/#5-stay-in-control"><img src="docs/images/demo-videos/5-stay-in-control.jpg" alt="Play the video: Stay in control, 1:26" width="100%"></a></td>
    <td><a href="https://zpmartins.github.io/fathom/watch/#5-stay-in-control"><b>Stay in control</b></a> (1:26)<br>Approvals, undo, your own agents and your own look.</td>
  </tr>
  <tr>
    <td width="36%"><a href="https://zpmartins.github.io/fathom/watch/#6-workflows"><img src="docs/images/demo-videos/6-workflows.jpg" alt="Play the video: Workflows, 2:58" width="100%"></a></td>
    <td><a href="https://zpmartins.github.io/fathom/watch/#6-workflows"><b>Workflows</b></a> (2:58)<br>Chains of agent steps with your check in the middle: how to make one, try it, run it, and what to use it for.</td>
  </tr>
  <tr>
    <td width="36%"><a href="https://zpmartins.github.io/fathom/watch/#7-pirate-day"><img src="docs/images/demo-videos/7-pirate-day.jpg" alt="Play the video: A pirate crew's day, 2:55" width="100%"></a></td>
    <td><a href="https://zpmartins.github.io/fathom/watch/#7-pirate-day"><b>A pirate crew's day</b></a> (2:55)<br>Just for fun: capture ships, sell them, and get a better price, with a parrot that talks too much.</td>
  </tr>
</table>

## What you can do with it

| Your goal | What Fathom gives you |
|---|---|
| [Start the day knowing what matters](#start-the-day-knowing-what-matters) | Today's meetings, what is due, what waits for you, and what others owe you |
| [Leave meetings with nothing lost](#leave-meetings-with-nothing-lost) | Notes, decisions and to-dos from the lines you type |
| [Know where everything stands](#know-where-everything-stands) | A status page and a dashboard per initiative, platform and community |
| [Ask, and see the source](#ask-and-see-the-source) | Answers from your own wiki, linked to the pages they came from |
| [Remember who is involved where](#remember-who-is-involved-where) | People pages, 1:1 agendas and a map of connections |
| [Bring in what you already have](#bring-in-what-you-already-have) | Mail, files, web pages, old notes and source code |
| [Stay in control](#stay-in-control) | Your approval rules, an undo for every change, a budget |
| [Make it yours](#make-it-yours) | Your own agents, workflows, tools and model |

### Start the day knowing what matters

Fathom opens on **Today** (above). Each meeting has a **Prep**: who is coming, their open to-dos and what was said last time. To-dos from meetings, mail and status pages sit in one list, with a separate view of what you are waiting on from others. A daily brief can be prepared each morning.

Press **C** anywhere to jot down a to-do, a note or a decision. [A working day with Fathom](docs/guide/tutorials/a-working-day.md)

### Leave meetings with nothing lost

Type short lines while people talk; no AI is involved yet. Afterwards Fathom writes the notes, works out who said what, asks you about the gaps, and adds the decisions and to-dos to the pages they belong to.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/front-page/meetings-dark.png">
  <img src="docs/images/front-page/meetings-light.png" alt="A finished meeting: the timestamped lines typed during the Atlas steering meeting, with buttons to open or update the notes" width="100%">
</picture>

[Capture a meeting and review it](docs/guide/daily-use.md#capture-a-meeting-and-review-it)

### Know where everything stands

Each **initiative** and **platform** has a page with its status, team, scope, to-dos and decision log, and a dashboard drawn from it. **Communities** (guilds, forums, communities of practice) have pages too. A weekly digest shows what changed, and you can publish a status report to your team's wiki after checking the exact text.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/front-page/atlas-dark.png">
  <img src="docs/images/front-page/atlas-light.png" alt="The dashboard of one initiative, Project Atlas: its status and reason, percent complete, overdue to-dos, a burn-up chart and progress per platform" width="100%">
</picture>

[Add an initiative](docs/guide/daily-use.md#add-an-initiative) · [Add a platform](docs/guide/daily-use.md#add-a-platform-and-its-team) · [Add a community](docs/guide/daily-use.md#add-a-community-a-guild-a-forum)

### Ask, and see the source

Ask in plain words. Fathom answers from your wiki and links the pages it used. Search works by meaning and by keyword, follows links between pages, and can look at a period or at the latest news only. Facts can carry a source and a date, so you can see which ones have gone stale.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/front-page/chat-dark.png">
  <img src="docs/images/front-page/chat-light.png" alt="A chat answer about Project Atlas, with links to the wiki pages each point came from" width="100%">
</picture>

[Ask a question](docs/guide/daily-use.md#ask-a-question) · [Search](docs/guide/daily-use.md#search)

### Remember who is involved where

Fathom keeps a page per person: their role, their work and your shared history. For people you meet often it prepares the 1:1, with what they owe you, what you owe them and an agenda. The connections map shows how people, meetings and work link up, and which themes run across them.

<table>
  <tr>
    <td width="50%"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/front-page/people-dark.png">
  <img src="docs/images/front-page/people-light.png" alt="A person's page with a prepared 1:1: agenda, what each side owes, and the last meetings together" width="100%">
</picture></td>
    <td width="50%"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/front-page/graph-dark.png">
  <img src="docs/images/front-page/graph-light.png" alt="The connections map: people, goals, projects and meetings as linked dots, with themes listed beside it" width="100%">
</picture></td>
  </tr>
</table>

[See who is involved where](docs/guide/daily-use.md#see-who-is-involved-where) · [Look at the graph](docs/guide/daily-use.md#look-at-the-graph)

### Bring in what you already have

| From | How |
|---|---|
| Mail and calendar | Inbox triage, drafted replies, and [capture by email](docs/guide/daily-use.md#from-your-phone-by-email): send yourself `[fathom] …` from your phone |
| Files | Drop a document, sheet, deck or PDF on the [initiative or platform](docs/guide/daily-use.md#keep-a-file-you-received) it belongs to |
| Web pages and photos | Clip a page, or have a whiteboard photo described ([capture a thought](docs/guide/daily-use.md#capture-a-thought)) |
| Existing notes | [Import](docs/guide/daily-use.md#import-your-existing-notes) an Obsidian vault, a Notion export or a folder of markdown |
| Source code | [Read local repositories](docs/guide/daily-use.md#read-your-source-code-into-the-wiki), without changing them, into pages about modules, APIs and owners |
| Internal systems | [Query APIs and portals](docs/guide/daily-use.md#connect-a-corporate-system) within limits you set |

### Stay in control

- **You decide what runs.** Each tool runs freely, asks you first, or is blocked. A tool Fathom does not know asks.
- **Outside text cannot act for you.** Once a chat has read a mail or a web page, anything that would send or change something outside your vault asks you first.
- **Every change to your vault can be undone.** Each session is one git commit, with its diff and an undo in the app.
- **No surprises on cost.** See what each agent costs, and set limits per request, agent or model: Fathom asks you when one is reached. With your models' prices it also keeps to a monthly budget.
- **It stays on your computer.** The web app answers only the machine it runs on. What leaves it is what you connect, such as text sent to a remote model, calls to the tools you allow, or a backup to your own git remote.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/front-page/waiting-dark.png">
  <img src="docs/images/front-page/waiting-light.png" alt="Waiting for you: a drafted email reply to edit, send or discard, and a question from an agent" width="100%">
</picture>

[Approval policy](docs/architecture/approval-policy.md) · [Outside text, in pictures](docs/guide/outside-content.md) · [Security](docs/architecture/security.md)

### Make it yours

- **Any model.** Any OpenAI-compatible server, Anthropic, OpenAI, or a model on your own computer. [Choose your model](docs/guide/choose-a-model.md)
- **Any tool.** Mail, calendar, chat, issue trackers and wikis connect through MCP servers you pick. Fathom prefers none. [Connect your tools](docs/guide/connections.md)
- **Your own agents.** Describe one in a sentence and review the draft, then try it in a dry run that changes nothing. [Make an agent](docs/guide/daily-use.md#make-a-new-agent)
- **Workflows.** Chain agents, with branches and stops for your check. [Chain agents](docs/guide/daily-use.md#chain-agents-in-a-workflow)
- **Fathom inside other tools.** It is an MCP server too, so a desktop assistant, coding agent or IDE can search your knowledge and file decisions back. [Use it from other tools](docs/guide/daily-use.md#use-fathom-from-claude-desktop-or-your-ide)

The full list, with a spec for each feature, is in the [functional map](docs/architecture/functional-map.md).

## How it works

Fathom is inspired by Andrej Karpathy's **[LLM Wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f)** idea: compile knowledge once into pages that link to each other, instead of digging through the originals for every question.

```mermaid
flowchart LR
  src["<b>What comes in</b><br/>meetings, mail, files,<br/>web pages, notes, code"] --> raw[("<b>raw/</b><br/>kept as it came,<br/>never edited")]
  raw --> agents(["<b>Agents</b><br/>summarise, link,<br/>ask you about gaps"])
  agents --> wiki[("<b>wiki/</b><br/>linked pages on people,<br/>initiatives, platforms,<br/>meetings, topics")]
  wiki --> use["<b>What you use</b><br/>Today, answers, to-dos,<br/>dashboards, digest"]
  you(["<b>You</b>"]) -. "approve, answer, edit" .-> agents
  use --> you
```

Both folders live in your **vault**, a git repository of plain markdown that you can open in any editor. The search index and the graph are rebuilt from it, so the files are always the truth. A nightly gardener proposes tidy-ups, which you accept or reject.

See more in [Fathom in pictures](docs/guide/visual-tour.md) (ten diagrams) or the [technical map](docs/architecture/technical-map.md).

## Try it in five minutes

You need Python 3.11+, [uv](https://docs.astral.sh/uv/), git, and [Node.js](https://nodejs.org/) 22 to build the web app. No model or key is needed for the demo.

```bash
git clone https://github.com/zpmartins/fathom.git && cd fathom
uv sync                                         # install Fathom
(cd web && npm ci && npm run build)             # build the web app, once

export FATHOM_HOME=~/.fathom-demo               # keep the demo's settings apart from yours
uv run fathom demo                              # a made-up company in ~/FathomDemo
uv run fathom serve                             # open the address it prints
```

You can explore every screen with ten people, four initiatives, four platforms and eight weeks of history. Chatting needs a model.

## Use it with your own work

Stop the demo with Ctrl+C (press it again if you do not want to wait for a running reply) and open a new terminal, so that its settings are left behind:

```bash
uv run fathom init --vault ~/Knowledge          # create your vault
uv run fathom setup                             # choose your model
uv run fathom doctor                            # check that everything is ready
uv run fathom ingest path/to/notes.md           # add a first document
uv run fathom ask "What do we know about Atlas?"
uv run fathom serve                             # the web app and your scheduled routines
```

Next: [getting started](docs/guide/getting-started.md) step by step, [run it in Docker](docs/guide/getting-started.md#run-it-in-docker), [start it at login](docs/guide/getting-started.md#keep-it-running), or [every command](docs/guide/commands.md).

## Where the project stands

The latest version is **0.4.0**. The features on this page are built and covered by about 2,300 offline tests. Some tests with a live model have been done too, but **not extensive ones**. The remaining live checks are [listed in the roadmap](docs/product/roadmap.md), and `fathom first-run` walks you through the main ones on your own setup. Fathom is for one person on one computer: there is no hosted or multi-user version.

## Use at your own risk

Fathom is a personal project, shared as it is: no warranty, and no promise of support. You are responsible for how you use it.

Its agents can make mistakes. They can get facts wrong, and the tools you connect can send messages and change data in your real accounts. Check what you approve, keep a backup of your vault, and set a spending cap if your model costs money. Text sent to a remote model or a connected tool leaves your computer, so check that you are allowed to share it, especially at work.

## License

[MIT](LICENSE). You may use, change and share Fathom, also commercially, if you keep the copyright and license notice. The libraries it uses have their own licenses.

## Documentation

| I want to... | Read |
|---|---|
| Install it and use it | [User guide](docs/guide/README.md) |
| See it in use, as short stories | [Tutorials](docs/guide/tutorials/README.md) |
| Look up a command | [Commands](docs/guide/commands.md) |
| Fix a problem | [Troubleshooting](docs/guide/troubleshooting.md) |
| Know why it exists and who it is for | [Vision](docs/product/vision.md) |
| Know how it is built, and why that way | [Architecture](docs/architecture/overview.md), [decision records](docs/decisions/README.md) |
| Add a feature or an agent | [Adding a feature](docs/process/adding-a-feature.md), [adding an agent](docs/process/adding-an-agent.md) |

Everything else is on the [documentation map](docs/README.md).

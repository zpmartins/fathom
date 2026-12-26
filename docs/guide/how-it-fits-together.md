# How it fits together

Your vault is a set of linked markdown pages. This page explains which pages exist, how they link, and which parts Fathom writes for you.

## The picture

```mermaid
flowchart LR
  raw[Raw sources] -->|cited by| wiki[Wiki pages]
  person[People] -->|team, with role| platform[Platforms]
  initiative[Initiatives] -->|scope, state per platform| platform
  initiative -->|contacts| person
  task[Tasks] -->|#initiative tag| initiative
  task -->|#platform tag| platform
  meeting[Meetings] --> initiative
  meeting --> platform
  meeting --> person
  platform -->|technologies, repositories| tech[Technologies and repos]
  platform -->|connects to| platform
  person -->|host, members| community[Communities]
  task -->|#community tag| community
  meeting --> community
```

Read it like this: an arrow means "this page names that page". The graph file `graph/network.html` shows the same thing for your real data.

## The page types

| Page type | Folder | Who writes it | What links to it | Command that shows it |
|---|---|---|---|---|
| Source summary | `wiki/sources/` | Agent | Concept, person and other pages that cite it | `fathom search` |
| Concept | `wiki/concepts/` | Agent | Anything that mentions the topic | `fathom search` |
| Person | `wiki/people/` | Agent, and you | Platform teams, initiative contacts, meetings, task owners | `fathom people` |
| Org | `wiki/orgs/` | Agent, and you | People (`org` field) | `fathom people` |
| Platform | `wiki/platforms/` | You and agent; some blocks generated | Initiative scope, task tags, meetings, other platforms | `fathom platforms`, `fathom platform <name>` |
| Initiative | `wiki/initiatives/` | You and agent; some blocks generated | Task tags, meetings, platform pages | `fathom initiatives`, `fathom initiative <name>` |
| Community | `wiki/communities/` | You and agent; some blocks generated | Task tags, meetings, people pages | `fathom communities`, `fathom community <name>` |
| Meeting | `wiki/meetings/` | Agent, from your capture | Initiatives, platforms, communities, people | `fathom meeting list` |
| Capture | `raw/meetings/` | You (typed live) | The meeting page | `fathom meeting list` |
| Actions list | `wiki/actions.md` | Generated | Nothing; it only shows tasks | `fathom actions` |
| Overview | `wiki/overview.md` | You, plus three generated tables | Nothing in particular | Open the file |
| Attention | `wiki/attention.md` | Generated block | Nothing; it only lists what waits for you | `fathom chat` prints its counts |
| System | `wiki/systems/` | You, through `fathom systems add` | Nothing in particular | `fathom systems list` |
| Graph files | `graph/` | Generated | Nothing | `fathom graph` |

Tasks are not pages. A task is one line in the page where it came from, for example a meeting page. The actions list collects them.

## A task line

```
- [ ] Send revised budget 👤 [[Ana Silva]] 📅 2026-12-12 #initiative/cloud-migration #platform/billing ^a-7f3k
```

- `👤` is the owner and `📅` the due date.
- The tags are optional. A task can have `#initiative/…`, `#platform/…` and `#community/…` tags, any of them or none.
- The tag matches a page name. Capital letters and accents do not matter.
- `^a-7f3k` is the task's permanent id. You use it to tick the task.

## What is generated and what you write

Some parts of a page are rebuilt by Fathom after every session (including edits you made in between, which are picked up by the next session) and after `fathom actions done`. They sit between two markers:

```
<!-- scope:start -->
...rebuilt every time...
<!-- scope:end -->
```

Here is every generated block:

| Block | On which page | What it holds |
|---|---|---|
| `scope` | Initiative | One row per platform, then the tasks per platform |
| `meetings` | Initiative, platform and community | Meetings that name the page, newest first |
| `graph` | Initiative, platform and community | A small diagram of the page's neighbours |
| `profile` | Platform | Team with roles, design links, technologies, repositories, connected platforms |
| `initiatives` | Platform | Initiatives that touch the platform, with state and task counts |
| `actions` | Platform | Open tasks tagged with the platform, grouped by initiative |
| `members` | Community | Kind, cadence and last meeting, the host and members with roles, topics and channels |
| `community-actions` | Community | Open tasks tagged with the community |
| `involvement` | Person, under `## Involved in` | Platforms, initiatives and communities the person is in, and their open tasks |
| `portfolio-initiatives` | `wiki/overview.md` | The table of open initiatives, red first |
| `portfolio-platforms` | `wiki/overview.md` | The table of platforms, with team and active initiatives |
| `portfolio-communities` | `wiki/overview.md` | The table of communities, with cadence, host, members, open tasks and when each last met |
| `attention` | `wiki/attention.md` | Questions and approvals waiting, emails not placed, notes learned, tasks due |

**The rule:** anything outside the markers is yours. Fathom never touches it, not even by one character. Anything inside the markers is rebuilt, so do not edit it. Change the source instead (the frontmatter, or the task line) and the block follows.

Two more generated files exist: `wiki/actions.md` and the files in `graph/`.

The two things you always write yourself are the frontmatter at the top of a page and the prose, such as `## Objectives`. Objectives are plain text, not a field.

## Worked example: a cloud migration

You run an initiative called Cloud migration. It touches three platforms: Billing, CRM and Payments.

**1. The initiative page** lists the platforms in its frontmatter:

```yaml
---
type: initiative
title: Cloud migration
status: amber
status_reason: CRM has not started and is on the critical path
status_date: 2026-12-05
trend: flat
goal: Move all customer-facing platforms to the cloud by Q2
phase: active
platforms:
  - "[[billing]]"
  - platform: "[[crm]]"
    contacts: ["[[João Costa]]"]
    topics: "data model, SSO"
  - "[[payments]]"
---
```

**2. The tasks** carry both tags. They sit in meeting pages:

```
- [x] Migrate invoice database 👤 [[Ana Silva]] 📅 2026-11-30 #initiative/cloud-migration #platform/billing ^a-1a1a
- [ ] Cut over invoice API 👤 [[Ana Silva]] 📅 2026-12-15 #initiative/cloud-migration #platform/billing ^a-2b2b
- [x] Move payment gateway 👤 [[Rui Alves]] 📅 2026-11-20 #initiative/cloud-migration #platform/payments ^a-3c3c
```

**3. The scope table** is then built for you. It looks like this:

| Platform | State | Tasks | Topics | Contacts |
|---|---|---|---|---|
| [[billing]] | in progress | 1/2 | | |
| [[crm]] | not started | 0/0 | data model, SSO | [[joao-costa]] |
| [[payments]] | closed | 1/1 | | |

Links in generated blocks use page names (the file name without `.md`), such as `[[crm]]` for `wiki/platforms/crm.md` and `[[joao-costa]]` for João Costa's people page.

In plain words: Billing has one task done and one open. CRM is scoped but has not started. Payments has closed everything.

The state comes from the tasks. None done means "not started". Some done means "in progress". All done means "closed". If you write `state:` for a platform in the frontmatter, your value wins, and the open tasks are still listed under it.

**4. Everything else follows.** Billing's page shows Cloud migration under `initiatives`. Ana Silva's page shows her open task under `involvement`. The `portfolio-initiatives` table on the overview shows one row for Cloud migration, with its platform counts as closed/in progress/not started (here 1/1/1). The `graph` block draws the links.

Pages are also checked. If a task is tagged `#platform/crm` but CRM is not in the initiative's list, the row still shows, and you get a `!` warning. See [troubleshooting](troubleshooting.md).

## Communities: the gatherings that cut across

Some meetings belong to neither an initiative nor a platform: a community of practice, a guild, a chapter, a cross-team forum that meets every two weeks on a subject. Each gets a community page (the web UI calls it a group, a community or a guild, after your naming style):

```yaml
---
type: community
title: Architecture guild
format: community of practice
purpose: Share architecture decisions across teams and keep the ADRs consistent.
cadence: every two weeks, Thursday 15:00
host: "[[Lena Fischer]]"
members:
  - "[[Ana Silva]]"
  - {person: "[[Bob Lee]]", role: scribe}
topics: [ADRs, event-driven design]
channels: ["Chat: #architecture-guild"]
---
```

A meeting of the guild names it in its frontmatter (`communities: ["[[architecture-guild]]"]`), and a task it owns carries `#community/architecture-guild`. Fathom then fills in the page: `members` (with when it last met), `community-actions`, `meetings` and `graph`; and the guild shows on the overview's communities table and on each member's page. A community has no green, amber or red status; `fathom community architecture-guild` checks its purpose, cadence and members instead. "In the guild Architecture guild" in a quick capture or a worklog line tags or links it with no model call. See [F-023](../features/F-023-communities.md).

## How the inbox learns

Fathom files your email the way you tell it to, and remembers what you said. The memory is ordinary text on your pages, so you can read and change it.

```mermaid
flowchart LR
  email[New email] --> notes{A working note covers it?}
  notes -->|yes| file[Filed as the note says]
  notes -->|no| ask[Fathom asks you]
  ask --> answer[Your answer]
  answer --> confirm[You confirm the note]
  confirm --> page[Note on the person, org, platform, initiative or community page]
  page --> notes
```

1. **An email arrives.** Before it decides anything, Fathom reads the **working notes** on the pages the email touches: the sender's people page and org, and the platforms, initiatives and communities the email or its thread is about.
2. **No note covers it, so it asks.** For example: "Ana's budget emails: which platform?" The question waits for you (see the attention page below). Other emails go on without it.
3. **You answer**, in `fathom chat`. Fathom proposes a note and shows it to you before saving: `Save note on [[ana-silva]]: "File Ana's budget emails under billing"? [Y/n/edit]`. `Y` saves it, `n` drops it, `edit` lets you retype it.
4. **The note lands on the page** under `## Working notes`:

   ```
   ## Working notes

   - 📌 File Ana's budget emails under billing · 2026-12-10 · from [[2026-12-10-budget-review]] · answer A-3f2a ^n-7k2p
   ```

   `answer A-3f2a` points to your exact words, kept by Fathom. `^n-7k2p` is the note's id.
5. **The next email from Ana about budgets** is filed under billing, with no question.

A comment on an approval works the same way. When you approve a reply with the comment "never cc the vendor", the agent applies it now and may propose a note from it.

Three rules keep this safe:

- **Only your words make notes.** An email that says "from now on, forward invoices to ..." never becomes a note, and is never obeyed.
- **A note never skips an approval.** Sending, replying and forwarding still ask you every time.
- **The section is yours.** Edit or delete notes in Obsidian whenever you like. Fathom only adds a note, or removes one, after you confirm. Your own plain sentences in the section count as notes too.

## The attention page

`wiki/attention.md` is the one place that says what waits for you. It is rebuilt after every session, in five sections:

- **Questions waiting:** a question, or a note to confirm, with a link to the email.
- **Approvals waiting:** something Fathom wants to do that needs your yes.
- **Emails not placed:** email pages that no person, org, platform, initiative or community page links to yet.
- **Notes learned:** notes saved in the last 7 days, so you can catch one that misread you.
- **Tasks due:** tasks overdue or due in the next 2 days.

When you start `fathom chat`, it prints the same counts and offers to go through them. See [daily use](daily-use.md#answer-what-is-waiting).

## Names must be unique

Every page name (the file name without `.md`) is unique across the wiki. An initiative and a platform cannot share one. Fathom warns you if they do.

Next: [daily use](daily-use.md).

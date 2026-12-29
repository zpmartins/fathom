# Vault format

The vault is the user's knowledge base: a folder of local files in its **own git repository**. It is separate from the product's code repository. Markdown is the source of truth. Anything else in the vault can be rebuilt from the markdown.

## Layout

```
vault/
  AGENTS.md              schema: conventions + workflows (loaded as agent memory)
  raw/                   immutable sources
    meetings/            *.capture.md (live captures), *.transcript.vtt|docx|txt
    imports/<name>/      an imported notes archive, as it came (F-017)
    files/               files received about initiatives, platforms and communities, as they came (F-020)
    email/  docs/  corporate/  assets/
  wiki/
    index.md             catalog: [[link]] + one-line summary, grouped by category
    log.md               append-only: "## [YYYY-MM-DD] <op> | <title>"
    overview.md          three portfolio tables (initiatives, platforms, communities) / high-level synthesis
    actions.md           GENERATED consolidated view of action items
    decisions.md         decision log: logged decisions (## Logged) + GENERATED list of all (F-046)
    attention.md         GENERATED block: what is waiting for the owner (see below)
    sources/             one summary page per raw source
    meetings/            YYYY-MM-DD-<slug>.md
    people/  orgs/       contacts
    initiatives/         <slug>.md status pages
    platforms/           <slug>.md status pages
    communities/         <slug>.md communities of practice, guilds, recurring forums (F-023)
    concepts/            topics, terms
    analyses/            answers to questions, saved back
    digests/             <date>.md weekly "what changed" pages (fathom digest --save)
    worklog/             <date>.md the owner's worklog lines for that day (F-021)
    systems/             corporate system descriptions (never secrets)
    code/<repo>/         pages read from a bound repository: <repo>-repo.md, <repo>-mod-<module>.md (F-026) and <repo>-analysis.md (F-027)
  graph/                 GENERATED graph.json, network.html
  .index/                GENERATED search index: index.sqlite (gitignored)
```

Who writes where:

```mermaid
flowchart LR
  owner([Owner]) -->|fathom ingest| raw
  capture[Meeting capture code] -->|append, then seal| raw
  save[save_source tool] -->|append only| raw
  raw[(raw/<br/>immutable)] -->|compiled by agents| wiki[(wiki/)]
  owner -->|edits by hand, any time| wiki
  agents[Agents] -->|targeted edits| wiki
  wiki -->|derived refresh| gen[Generated blocks,<br/>actions.md, attention.md, graph/]
  wiki -->|after commit| idx[(.index/<br/>search, gitignored)]
```

## Rules

1. **`raw/` is immutable.** New raw files are added in only five ways:
   - `fathom ingest` (copy in)
   - `fathom import notes` or Settings → Import notes (a whole archive into `raw/imports/<name>/`, one commit `import: N notes from <name> (<style>)`). The one exception to "immutable": when the owner imports the same archive again and chooses merge or replace, its files under `raw/imports/<name>/` are updated in one commit ([F-017](../features/F-017-notes-import.md))
   - the append-only `save_source` tool
   - attaching a received file (`fathom attach`, the Files card on a dashboard, the `attach_file` tool): the file into `raw/files/`, never overwriting, with its source page ([F-020](../features/F-020-received-files.md))
   - meeting-capture code, which appends to an open `.capture.md` and seals it when the meeting ends

   Generic agent file tools are denied write access to `raw/`.
2. **Every wiki operation logs itself.** After an ingest, a filed query or a lint pass, the agent updates `index.md` and appends to `log.md`.
3. **The user may edit pages by hand.** Agents read a page immediately before editing it and make targeted edits, never full rewrites. Uncommitted changes by the user are committed as "owner edits" before an agent session starts.
4. **Every session ends with a git commit** that has a summary message, so any change can be undone. Commit messages are:
   - `owner edits`: the owner's own uncommitted changes, always committed first, before an agent runs.
   - `fathom: <first 60 chars of the request>`: a finished session.
   - `fathom: … (paused)`: the session stopped for an approval or a question. The work so far is committed.
   - `fathom: … (incomplete)`: the session ended with an error. The work so far is committed.
   - `worklog: <first 60 chars> (<web|cli|mcp:…>)`: a worklog line written on its day page (`wiki/worklog/<day>.md`); `worklog: removed an entry of <day>` takes one off. No model runs.
   - `digest: <first day> to <last day>`: a saved weekly digest (`wiki/digests/<last day>.md`); no model runs.
   - `undo: <subject> (<short sha>)`: the owner undid a commit from Activity in the web UI. It applies the commit's changes in reverse, except `raw/` (sources stay) and wholly generated files (`wiki/actions.md`, `graph/`), which are regenerated with the derived blocks in the same commit. The reverse is checked first against the last commit and the files as they are; if later changes (the owner's uncommitted edits included) touch the same lines, including a generated block inside a page that was regenerated since, the undo is refused and nothing changes. Otherwise the owner's uncommitted edits are committed first as `owner edits`. History is never rewritten.
5. **Generated files** (`actions.md`, `graph/`, `.index/`, and the generated blocks inside pages, see below) are never edited by hand. Generated files and blocks are refreshed after every session, before the single commit; the search index is synced after the commit. A hand edit is detected and warned about (`! ...`) on the next turn that changes a wiki page. Editing only `wiki/actions.md` does not start a refresh.
6. **Writes to `raw/` by agents are always denied.** The capture code appends to an open capture, and seals it. A sealed capture and its transcript are made read-only (mode `0444`).

## Page frontmatter

```yaml
---
type: person | org | initiative | platform | meeting | source | concept | analysis | system | action-list | worklog | decision-log
title: Ana Silva
tags: []
initiatives: ["[[Atlas]]"]
platforms: ["[[billing]]"]
communities: ["[[architecture-guild]]"]
people: ["[[João Costa]]"]
status: active            # where relevant
sources: ["[[2026-12-04-steering-capture]]"]
created: 2026-12-04
updated: 2026-12-04
---
```

Each feature spec can add extra fields for its page types. The spec that adds a field must also add it here. Link fields hold `"[[Page]]"` values.

| Page type | Extra fields |
|---|---|
| `source` | `kind` (`email`, `docs`, `corporate`, `file`, ...), `message_id` (for an email: the id the mail server gave it, so the attention page can link a waiting email to its page). A received file (`kind: file`, F-020) also has `raw` (its path in `raw/files/`), `filename`, `size`, `sha256`, `received`, `from` (as given), `people` (the sender's page, when one matches), `via` (`web`, `cli`, `email`, `mcp:<server>`), `initiatives` and `platforms`; its text is quoted under `## Text from the file` |
| `system` | see [F-008](../features/F-008-corporate-systems.md): `kind`, `base_url`, `auth: env:<NAME>`, `hosts`, `paths`, `methods`, `safe_actions`, `max_pages`, `max_requests`, `explore_mode`, `over_limit`, `mcp_server` |
| `person` | `org`, `role`, `email`, `aliases`, `reports_to`, `works_with`, `met_at`, `initiatives`, `platforms`, `one_on_one` (true or false: list or hide them for 1:1s, [F-047](../features/F-047-one-on-ones.md); an optional `## Next 1:1` section holds your points for the next one) |
| `org` | `email`, `aliases`, `works_with`, `initiatives`, `platforms` |
| `meeting` | `date`, `attendees`, `initiatives`, `platforms`, `communities` (when it is a community's meeting), `capture` (the `.capture` file's link), `transcript`, `status: draft \| final` |
| `initiative` | `status: green \| amber \| red`, `status_reason`, `status_date`, `trend: up \| flat \| down`, `goal`, `milestones` (list of `{name, date}`), `phase: planned \| active \| closed` (default `active`), `platforms` (see below) |
| `platform` | `status`, `status_reason`, `status_date`, `trend`, `goal`, `team` (list of `{person, role}`), `functional_design` (links or URLs), `technologies`, `repositories`, `connects_to` (links to other platforms) |
| `community` | `purpose` and `cadence` (required), `format` (free text: community of practice, guild, forum), `host` (a person), `members` (list of `[[person]]` or `{person, role}`), `topics`, `channels`, `aliases`, `phase: planned \| active \| closed` (default `active`). No status. See [F-023](../features/F-023-communities.md) |

The `platforms` field of an initiative is a list. Each entry is either `"[[billing]]"` or a mapping with `platform`, and optionally `contacts` (people), `topics` (free text) and `state: not-started \| in-progress \| closed`. An explicit `state` overrides the state derived from tasks.

Initiative and platform pages that have received files also get a generated `files` block under `## Files` (one line per file, newest first); a page with none gets no section.

Sections of a meeting page: Summary, Decisions, Discussion by topic, Action items, Open questions, My notes. Sections of an initiative page: Status, Goal, Objectives, Scope, People, Recent decisions, Next steps, Risks and issues, Meetings, Network diagram. Sections of a platform page: Status, Goal, Profile, Initiatives, Recent decisions, Next steps, Risks and issues, Open actions, Meetings, Network diagram. Objectives are prose under `## Objectives`, not frontmatter. Statements in "Discussion by topic" end with `(confirmed)`, `(inferred)` or `(unconfirmed)`; a draft must not keep `(inferred)` or a missing speaker, and every action has an owner and a date or `#unconfirmed` (`meeting_gaps` checks this).

Fields that name pages (`org`, `reports_to`, `works_with`, `met_at`, `initiatives`, `platforms`, `communities`, `connects_to`, `functional_design`, `people`, `attendees`, `sources`) become typed edges in the graph. Status pages add more edge kinds: `team` (platform to person, with the role), `scope` (initiative to platform), `contact` (initiative to person), `uses` (platform to a technology) and `repo` (platform to a repository). A technology becomes the node `tech:<folded name>`, unless a `technology` or `concept` page has that stem or title; a repository becomes `repo:<value>`. Links inside generated blocks are not edges.

## Links

- Obsidian `[[wikilinks]]`. **The links define the knowledge network.**
- Relationship fields in frontmatter (e.g. `reports_to`, `works_with`, `met_at`) become typed edges in the graph.

## Worklog line

A day page `wiki/worklog/<YYYY-MM-DD>.md` (`type: worklog`, `title: Worklog <date>`, `date`) holds the owner's lines under `## Entries`, in time order ([F-021](../features/F-021-worklog.md)):

```
- 10:15 Checked the rollout with [[Ana Silva|Ana]] of the project [[billing]] ⏱ 45m ^w-3k9a
```

The time is optional (a line written later for an earlier day may have none), `⏱` is the time spent (`45m`, `1h`, `1h30m`), and `^w-<id>` names the line. People are linked by name, initiatives, platforms and communities by file name; the links are ordinary graph edges. Lines can be edited by hand; a line with no id is still read.

## Action item line

```
- [ ] Send revised budget 👤 [[Ana Silva]] 📅 2026-12-12 #initiative/atlas #platform/billing ^a-7f3k
```

After the due date, in any order, a line may also carry a **priority** (`⏫` high, `🔼` medium, `🔽` low), a **repeat** rule (`🔁 every day`, `every weekday`, `every week`, `every 2 weeks`, `every month`, `every year`, `every monday` ... `every sunday`) and a **snooze** date (`⏳ 2026-12-14`):

```
- [ ] Weekly status mail 👤 [[Ana Silva]] 📅 2026-12-14 ⏫ 🔁 every monday ⏳ 2026-12-13 #initiative/atlas ^a-7f3m
```

An initiative, platform or community page may carry `publish_space:` (where its status report is published: a space, folder or parent page id in your team's wiki) and `publish_page:` (the page it updates; written by Fathom after the first publish), see [F-049](../features/F-049-status-publish.md).

A to-do's text may name an issue in your tracker as `🎫 ABC-123`: that links it to the issue for two-way issue to-dos ([F-048](../features/F-048-issue-todos.md)); the marker is part of the text, so Obsidian shows it as written.

These are the Obsidian Tasks signs (`⏳` is its "scheduled" date). A snoozed item is left out of the open lists, Today and Waiting on others, and is not flagged overdue, until its snooze date. Ticking a repeating item adds the next occurrence on the line below (same text, owner, priority, rule and tags, a new id, the due date moved on from the old one, no snooze); a long-overdue one comes back once, on or after today. Priority orders items with the same due date. All three tags are optional; a task may carry any of them, or none. The slug matches a page stem (with case and accents folded). The old project tag is no longer recognised. This format is compatible with the Obsidian Tasks plugin. An item lives in the page it came from. `^a-<id>` is its stable ID. `actions.md` only shows the items; changes are made at the source line. See [F-004](../features/F-004-action-items.md).

## Claim line

A **claim** is one fact with its provenance and time (F-025), so the wiki can say where a fact came from, when it was true, and what it held on an earlier day:

```
- Storage spend is 34% over budget [[2026-12-11-kelp-cost-review]] 📅 2026-12-11 ^c-tp34
- ~~Storage spend is 20% over budget~~ 📅 2026-10-02 (superseded by c-tp34) ^c-tp20
```

- A list line (never a task line, nor one inside a code fence or a generated block) that ends with `^c-<id>`, 4 to 12 lowercase letters or digits, unique in the vault.
- The fact, then its source as `[[link]]`s: a page in `wiki/sources/` or `wiki/meetings/` (by file name or title) or a file in `raw/`. A link inside the sentence (`[[Lena Fischer|Lena]] leads it`) reads as its label; links after the fact are its sources. A link to any other page is not a source.
- `📅 YYYY-MM-DD`: the date the fact was true as of, usually the source's date.
- **Superseded:** a fact a newer one replaces is struck through (`~~…~~`) and ends with `(superseded by c-<id>)`; it is kept, not deleted (the bi-temporal idea of Zep and Graphiti). A struck line with no successor is history that no longer counts.
- They usually sit under `## Facts` on the page the fact is about; anywhere in `wiki/` is read.

`fathom claims --check` and the `claims_check` tool report, with no model: facts with no source, with no date, older than 180 days, facts that a newer source or meeting (by its `date`, else `committed` for code pages, else `created`) linking the same page may have changed (it shares three or more words with the fact), pairs on the same subject that look like the same fact with different numbers (candidates for a contradiction, for an agent or the owner to judge), `superseded by` links to a missing id, and ids used twice. `claims_as_of` and `fathom claims --as-of DAY` list the facts the wiki held on a day: a fact counts from its date until the fact that replaced it became true. Wiki health counts current facts with a source and a date as its sixth measure. See [F-025](../features/F-025-claims.md).

## Code pages

`fathom code sync` writes one folder per bound repository, `wiki/code/<repo>/` ([F-026](../features/F-026-code-sources.md)):

- `<repo>-repo.md`, `type: repository`, with `repository`, `commit` (the full SHA read), `committed` (its date), `synced`, `platforms` and `url`;
- `<repo>-mod-<module>.md`, `type: module`, with `repository: "[[<repo>-repo]]"`, `path` (the module folder, `.` for the root), `commit`, `committed` (date of the last commit touching it; claims use it as the evidence date), `synced`, `platforms` and `status` (`active`, or `removed` when the folder is gone; the page is kept);
- `<repo>-analysis.md`, `type: code-analysis`, with `repository`, `commit`, `updated` and `platforms` ([F-027](../features/F-027-code-analysis.md)): `## Reading it` (kept) and `## Findings` with a generated `code-analysis` block (specification against implementation, delivery trace, hotspots, knowledge risk, test presence, dependencies, drift). Table cells there link with `[[page]]` and no alias.

Each page has `## What it does` (written by the `code-analyst` agent or the owner, never touched by a sync) and `## From the code` with a generated `code` block holding the facts (files, symbols linked at their line, module dependencies with a Mermaid diagram, dependencies, interfaces, decisions, owners, authors, changes and work items). `wiki/index.md` has a generated `code-index` block under `## Code` listing the repository pages; module and analysis pages are reached from their repository page and need no index line. Code pages are records, like sources and meetings: a claim line can cite them.

## Working notes

A **working note** is a lasting rule the owner taught Fathom, kept on the page it is about. Notes live under a `## Working notes` section on **subject pages** only: people, orgs, platforms, initiatives and communities (`wiki/people/`, `wiki/orgs/`, `wiki/platforms/`, `wiki/initiatives/`, `wiki/communities/`). Never on source or meeting pages, which record what arrived.

```
## Working notes

- 📌 Invoices from Ana go to Billing · 2026-12-10 · from [[2026-12-10-ana-invoice]] · answer A-3f2a ^n-7k2p
Ana prefers a call to a long email.
```

- A **note line** is `- 📌 <note text> · YYYY-MM-DD · from [[<source-stem>]] · answer A-<answer-id> ^n-<id>`. `<source-stem>` is the email source or meeting page the question arose from. `A-<answer-id>` is the owner answer it comes from (see below). `^n-<id>` is the note's stable id, like `^a-` for tasks.
- Other lines in the section are the owner's own prose. They count as notes too, without an id.
- **The section is owner text, not a generated block.** You edit it freely in Obsidian. Fathom only appends a note line through `add_note`, or removes one through `remove_note`, each after you confirm; the agents' file tools refuse any other change to the section. It is versioned with every session commit like the rest of the page.
- **Outside-content marks.** The `outside_content` table of `state.sqlite` records, per conversation (`thread_id`), each kind of outside content it has read (`label`, the `tool` that read it, `at`). The approval middleware reads it to raise outbound calls to ask ([F-044](../features/F-044-outside-content-guard.md)).
- **Owner answers.** Every answer to an `ask_user` question and every approval comment is recorded by code, never by the model, in the `owner_answers` table of `state.sqlite` in the Fathom home: `(answer_id, thread_id, kind, question, text, at)`. The agent sees each answer labelled with its id (`A-3f2a: Q: … A: …`). `add_note` refuses an answer id that is not in that table for the current thread, so an email can never create a note, and every note traces back to the owner's exact words. Each saved note is recorded in the `owner_notes` table (`note_id`, `answer_id`, `thread_id`, `at`). `working_notes` and `lint_scan` mark a 📌 line as `(unverified)` unless `add_note` saved it from that answer, given in the same thread: a line typed by hand or written by another tool, even one citing a real answer, is unverified. Only lines under `## Working notes` are notes; a look-alike elsewhere on the page is ignored by `remove_note`.
- **Using notes.** Before deciding how to handle an email, `inbox-calendar` reads the notes of the pages the email touches (sender and participants, their orgs, platforms and initiatives of the thread or named in it) with `working_notes`, newest first. When two notes disagree the newer date wins; on the same date, the line further down wins, and Fathom asks you which one stands. When no note covers the case, it asks rather than guesses. A note guides filing and wording only: it never turns an `ask` or `deny` in the approval policy into an action.
- `fathom lint` reports malformed or duplicate note lines, notes whose source page does not exist, `## Working notes` on source or meeting pages, and owner prose that could become a formatted note (a suggestion only).

## Attention page

`wiki/attention.md` holds one generated block, `attention`, refreshed after every session (its change is part of the session's single commit). Text outside the block is yours. Each section reads `- None.` when empty:

```
# Attention

<!-- attention:start -->
### Questions waiting

- inbox-2026-12-10-3f2a9c1b0d: Invoice 4411: which platform? — [[invoice-4411]]

### Approvals waiting

- routine-daily-brief-2026-12-10: send_message — {"to": "ana@corp.example.com", ...}

### Emails not placed

- [[2026-12-09-budget]]

### Notes learned

- [[ana-silva]]: Invoices from Ana go to Billing (^n-7k2p, answer A-3f2a)

### Tasks due

- [ ] Send revised budget 👤 [[Ana Silva]] 📅 2026-12-11 ^a-7f3k
<!-- attention:end -->
```

| Section | Holds |
|---|---|
| Questions waiting | each thread waiting for an answer (an `ask_user` question or a note to confirm): the thread, the question, and the email's source page when one has a matching `message_id` |
| Approvals waiting | each thread waiting for an approval: the thread, the tool and a one-line summary of its arguments (secret values masked) |
| Emails not placed | email source pages (`wiki/sources/`, `kind: email`) that no people, org, platform, initiative or community page links to and that carry no `#initiative/`, `#platform/` or `#community/` task |
| Notes learned | notes added in the last 7 days, with page, text, note id and answer id, so you can catch a note that misread you |
| Tasks due | open tasks overdue or due within 2 days |

`fathom chat` prints the same counts when it starts (`2 questions, 1 approvals, 3 tasks due — answer now? [Y/n]`) and resumes each waiting thread from the point where it stopped. The page is not a source of links in the graph.

## Generated blocks

A generated block sits between `<!-- <name>:start -->` and `<!-- <name>:end -->`. Its content is rebuilt; every byte outside the markers stays unchanged.

| Name | Where | Holds |
|---|---|---|
| `scope` | initiative pages, under "Scope" | one row per platform (state, tasks done/total, topics, contacts), then a task list per platform and "No platform" |
| `meetings` | initiative, platform and community pages, under "Meetings" | meetings whose `initiatives`, `platforms` or `communities` field names the page, newest first |
| `graph` | initiative, platform and community pages, under "Network diagram" | a Mermaid diagram of the page's neighbours (at most 25 nodes, then "+N more"; no repositories) |
| `profile` | platform pages, under "Profile" | team with roles, functional design, technologies, repositories, and connected platforms in both directions |
| `initiatives` | platform pages, under "Initiatives" | non-closed initiatives touching the platform, with status, the platform's state and tasks done/total; closed ones follow in a "Closed" sub-list |
| `actions` | platform pages, under "Open actions" | open tasks tagged `#platform/<slug>`, grouped by initiative |
| `members` | community pages, under "Members" | the kind, cadence and last meeting date, the host (first, role "host", plus any role it has under members) and members with roles, topics and channels |
| `community-actions` | community pages, under "Open actions" | open tasks tagged `#community/<slug>` |
| `decisions` | initiative, platform and community pages, under "Decision log" | every decision from the meetings that name the page (`## Decisions` bullets, dated by the meeting) and from `wiki/decisions.md`, newest first, at most 15 ([F-046](../features/F-046-decision-log.md)) |
| `decisions-all` | `wiki/decisions.md`, under "All decisions" | every decision, grouped by the page it concerns, then those that name none |
| `involvement` | people pages, under "Involved in" | platforms where the person is on the team, initiatives where they are a contact, communities they host or belong to, and their open tasks per initiative, platform or community |
| `portfolio-initiatives` | `wiki/overview.md`, under "Initiatives" | the table of open initiatives (closed ones left out), red first |
| `portfolio-platforms` | `wiki/overview.md`, under "Platforms" | the table of platforms with team and active initiatives |
| `portfolio-communities` | `wiki/overview.md`, under "Communities" | the table of active communities: cadence, host, members, open actions, last met |
| `attention` | `wiki/attention.md` | what is waiting for the owner (see [attention page](#attention-page)) |
| `code` | code pages (`wiki/code/<repo>/`), under "From the code" | what `fathom code sync` read from the repository (F-026) |
| `code-index` | `index.md`, under "Code" | the bound repositories' pages |
| `code-analysis` | `wiki/code/<repo>/<repo>-analysis.md`, under "Findings" | the functional and technical analysis of the repository (F-027) |

A missing block is added under its heading (or at the end of the page). A block with a missing, duplicate or misordered marker is skipped, and a warning is shown on every turn until the markers are fixed.

## Capture files

`raw/meetings/YYYY-MM-DD-<slug>.capture.md` is created by `fathom meeting start`:

```
---
type: capture
title: "Atlas steering"
date: 2026-12-04
started: "10:00"
attendees: ["Ana Silva"]
status: open            # sealed, with an `ended: "HH:MM"` line, after /end
---

# Atlas steering

- [10:00:05] Budget cut of 20% proposed
```

- Each comment is one line, `- [HH:MM:SS] <text>`. `!` (decision), `?` (open question) and `>` (action) are only a typing convention for the owner: lines are stored verbatim and nothing interprets them. `@name` is used by the `meetings` agent, which treats it as the owner naming that person on purpose. No LLM and no network is used, and each append takes at most 50 ms.
- Sealing records the end time and the transcript (`transcript: "<stem>.transcript.<ext>"`), copies the transcript next to the capture as `YYYY-MM-DD-<slug>.transcript.vtt|docx|txt`, and makes both files read-only (`0444`). A sealed capture is never written again.

## Search index

`.index/index.sqlite` is one SQLite file (sqlite-vec for vectors, FTS5 for keywords). It stores the embedding `model_id` (`<provider>:<model>@<base_url or ''>`) and the vector dimension. A different `model_id` triggers a full rebuild. It is gitignored and never the source of truth: delete `.index/` and run `fathom reindex` to get the same results ([ADR-0010](../decisions/0010-sqlite-vector-store.md)).

## Scope block format

The `scope` table has the columns `Platform | State | Tasks | Topics | Contacts`. An explicit state in frontmatter is shown with " (set)" after it. Under the table, each platform has a `### [[platform]]` list of its tasks, done tasks first. An empty list reads `- None.` A `### No platform` list appears only when some tasks carry no platform tag.

The per-platform state is derived from tasks: none done is "not started", some done is "in progress", all done (and at least one) is "closed". An explicit `state` wins, and the open tasks are still listed.

A person page with no involvement gets no "Involved in" section. If the section exists and becomes empty, its block says "None."

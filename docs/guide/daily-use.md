# Daily use

Each recipe gives what to type and what you see. Commands start with `uv run`. In the examples that part is left out to keep lines short, so type `uv run fathom ...`.

Fathom only changes your vault through a session. Each session ends with one git commit, so you can always undo it. See [troubleshooting](troubleshooting.md#undo-a-change-with-git).

## Start your day

Video: [Start the day](https://zpmartins.github.io/fathom/watch/#2-start-the-day) (1:22).

Open the web UI (`fathom serve` prints its address). It opens on **Today**: your calendar for the day, what is due or overdue, what waits for you, meetings whose notes are still to write, and the daily brief. Each meeting has **Join** (when it has an online meeting link) and **Start notes**, which opens Meetings with the title and attendees filled in and the notes linked to the event.

The calendar comes from your calendar MCP server through one agent turn. The scheduled `daily-brief` routine reads it each morning; **Refresh** reads it again. In a terminal:

```bash
fathom agenda             # today's events, from the last read (no model call)
fathom agenda --refresh   # read them from the calendar first
fathom meeting start --event <id>   # notes for an event: takes the title and attendees from today's agenda
fathom prep               # what to know before your next meeting (no model call)
```

### Before a meeting

**Prep** under each meeting on Today shows who is coming (role and organisation), the open to-dos they own, the last meetings you had with any of them and what was said, and the goals involved. When the event is a community's meeting (its title holds the community's name, such as "Architecture guild"), the prep starts with that community: its purpose, cadence, last meeting and open to-dos. It opens by itself when the meeting is about to start. If `notify:` is set up (for example an ntfy topic on your phone), `fathom serve` also sends a notice 10 minutes before each meeting; it says only that a meeting is starting, unless you set `prep: {details: true}`. See [configuration](../architecture/configuration.md#meeting-prep-notices).

## Capture a thought

Press `C` in the web UI (or **+ Capture**), type, press Enter:

- `Ask Ana about the Atlas budget @Ana by friday` becomes a to-do for Ana Silva, due Friday, in To-dos and Today at once. `Send the status mail ! every monday` is a high-priority to-do that comes back every Monday.
- `Review the ADR primer @Priya in the guild Architecture guild by friday` is also tagged for the Architecture guild, because its name comes right after the word "guild" ("community", "group" and "forum" work too, as do "the project Billing" and "the initiative Atlas"). A name with no such word before it is not tagged.
- Switch to **Note** (or start with `note:`) for something to remember: it waits in the inbox page until you press **File them** on Today, and Fathom adds it to the page it is about.
- Switch to **Worklog** (or start with `log:`) to note what you worked on: see below.
- Switch to **Web page** and paste a link: the page's text is saved as a source in `raw/web/` (no model). Press **File into the wiki** and Fathom files it into the right pages. From a terminal: `fathom clip https://…` (add `--no-ingest` to file it later). Pages on your company network need `clip: {allow_private: true}` in `config.yaml`.

- Start with `idea:` for an idea: it is a note that starts "Idea:".

### From your phone, by email

Away from the laptop, mail yourself with **`[fathom]`** in the subject: `[fathom] Ask Ana about the budget @Ana by friday`, `[fathom] note: …`, `[fathom] idea: …` or `[fathom] log: …`, or name the kind in the tag: `[fathom task] …`, `[fathom idea] …`, `[fathom note] …`, `[fathom log] …`, `[fathom decision] …` (no prefix needed, [F-040](../features/F-040-typed-subject-tags.md)). Fathom checks your mailbox every 10 minutes and captures each one, as if you had typed it here. Only mails from your **safe senders** are taken. Set it up once:

![Capture from email: the steps](images/mail-capture/0-how-to.png)

1. **Settings → Integrations**: in **Capture from email**, press **Pick a mail server** and choose the server you added under **MCP servers** (give its list tool and where each field is in its reply; see [connect your tools](connections.md)).
2. **Capture from email**: type your own addresses under **Safe senders**, press **Save**, and switch it on.
3. Send yourself a tagged mail, from your phone or any computer.
4. Within 10 minutes it shows as **captured** in the table (or press **Check now**), and on Today. A tagged mail from anyone else shows as **skipped**.

**Want a look before anything is filed?** Tick **Review captures first** in the same card. Each capture then waits in **Waiting for you → Captures from email**: **Accept** files it, **Edit** changes the text first, **Reject** drops it. In a terminal: `fathom capture-mail review`, then `--accept ID` (with `--text "…"` for your edit) or `--reject ID`. See [F-039](../features/F-039-capture-review.md).

**Mailed a file with it?** Tick **Keep attachments** and the files on a captured mail (documents, sheets, slides, text and pictures, up to 10 MB, at most 5) are kept in the vault, with their text searchable, and the capture links each one: `Review the quote 📎 [[2026-12-19-quote]]`. Say "for the initiative Kelp" in the capture and the file is also listed under Kelp's **Files**. The results table says why any other file was left out. With review on, the waiting capture lists its files, and they reach the vault only if you accept it. See [F-041](../features/F-041-mail-attachments.md).

![Keep attachments in Settings, and the check's result](images/mail-files/1-settings-light.png)

**Plans for the calendar?** Mail `[fathom event] Lunch with Ana friday 12:30 for 1h` (or `[fathom meeting] …`). It always waits in **Waiting for you** with the day and time Fathom read, and goes into your calendar only when you press **Add to calendar**. Say a start time; 30 minutes is the default length. See [F-038](../features/F-038-calendar-capture.md).

![An event waiting for Add to calendar](images/calendar-capture/1-event-light.png)

`fathom capture-mail --dry-run` shows what a check would capture. To try it with no mail server: `fathom capture-mail send "[fathom] call the bank"`, then `fathom --dummy capture-mail`. See [F-037](../features/F-037-mail-capture.md).

From a terminal: `fathom capture "Send Ravi the invoice @Ravi tomorrow"`, `fathom capture --note "Ravi prefers invoices before the 5th"`, `fathom capture --log "…"`, and `fathom capture --file`. From Claude Desktop or Claude Code, connected to Fathom's MCP server, say "add to my Fathom to-dos: ...": they call its `capture` tool.

## Keep a worklog

The **Worklog** screen shows what you worked on, a day or a week at a time. Fathom fills in what it saw (pages you edited, your chats, captures, to-dos you ticked off, meetings, received files, your answers to approvals); you add the rest in one line each, in the box at the top of the screen, the capture box's **Worklog** tab, or `fathom log`:

- `I have been checking the data contracts topic with Lena` links Lena to her person page.
- `with Ravi of the project Tidepool for 45m` links Ravi and the Tidepool platform and notes 45 minutes.
- `with Priya in the scope of the initiative Atlas` links the Atlas initiative, even when a platform has the same name.
- `talked ADRs with Lena in the guild Architecture guild for 30m` links Lena and the guild ("community", "group", "forum" and "chapter" work too).
- `yesterday at 16:00 …`, `on monday …` file it under an earlier day.

Before you save, a line under the box shows the day and the pages it found; a name it does not know ("no platform page called 'Zephyr'") stays plain text. Lines are kept on day pages in `wiki/worklog/`. Pick a person, platform, initiative or community to see only their part, or open it from their page's **Worklog** card. In a terminal: `fathom worklog --week --person Ravi`.

## Ask a question

```bash
fathom ask "What is the state of the cloud migration?"
```

You see an answer that cites wiki pages with `[[links]]`. For follow-up questions, use `fathom chat`. When Fathom needs your approval for something, it asks, and you answer with a key. Type `/exit` to leave.

If the answer is worth keeping, say so in chat: "save this as an analysis". It is filed under `wiki/analyses/`.

## Search

```bash
fathom search "budget cut"
fathom search "budget" --initiative cloud-migration --since 2026-11-01
fathom search "atlas decisions" --since 2026-10-01 --until 2026-11-30
fathom search "certificate incident" --recent
```

You see a ranked list of pages. The pages that the other results link to come first, and up to three closely linked pages that did not match the words are added after them, marked "linked to …". `--until` ends a period, and `--recent` puts the newest pages first. Chat uses the same options when you ask about a period or "the latest". You can filter by `--type`, `--initiative`, `--platform`, `--community` and `--person`, and cap the list with `--limit`. If the embedding model is not reachable, the first line says `(keyword search: ...)`. Results still come back.

## Capture a meeting and review it

Video: [Meetings](https://zpmartins.github.io/fathom/watch/#3-meetings) (1:11).

During the meeting, type quick lines:

```bash
fathom meeting start "Cloud migration steering" --attendee "Ana Silva" --attendee "Rui Alves"
```

Each line you type is saved at once with a time. Type `/end` to finish, or `/quit` to leave it open and come back with `fathom meeting resume`. To see what is open:

```bash
fathom meeting list
```

In the web UI, the **Meetings** screen does the same: **New meeting**, type a line and press Enter, then **End meeting** (you can attach a `.vtt` or `.txt` transcript) and **Write the notes**. Fathom's questions appear under **Waiting for you**.

After you end the meeting, turn it into notes:

```bash
fathom meeting review <id>
```

Fathom drafts the meeting page and asks you questions until it is complete. For example: who said this, who owns this task, what is the date. Answer in plain words. When you are done, the meeting page is final, and its tasks are in the actions list.

## Tick a task

Find the task id (the part after `^a-`) with `fathom actions`. Then:

```bash
fathom actions done 7f3k
```

Fathom ticks the task in the page where it lives and rebuilds `wiki/actions.md` and the generated blocks (scope, platform actions, overview tables). Do not tick tasks in `actions.md` itself. That file only shows them.

In the web UI, the **To-dos** screen (called Tasks or Duties in the other naming styles) lists them by due date: overdue, due today, the next 7 days, later and undated. Tick the box to mark one done, or untick it in the Done view to reopen it. Each change is its own commit.

Under each open item, **Snooze, priority, repeat** lets you hide it until tomorrow, next Monday, in a week or a month (it waits in **Snoozed** meanwhile), mark it high, medium or low priority, or make it repeat: ticking a repeating to-do adds the next one. The same from a terminal:

```bash
fathom actions snooze 7f3k next-week     # or tomorrow, friday, 3d, 2w, 2026-12-20, none
fathom actions priority 7f3k high        # high, medium, low or none
fathom actions repeat 7f3k every week    # every day, weekday, 2 weeks, month, monday..., or none
```

In a quick capture, `!` (or `!!`) makes a to-do high priority, `!low` low, and `every friday` makes it repeat.

**Linked to an issue in your tracker?** Write `issue ABC-123` (or `ticket ABC-123`) in the to-do (it shows as `🎫 ABC-123`), connect your **Issue tracker** and turn on Settings → Integrations → **Issue to-dos**. Fathom ticks the to-do when the issue is done; when you tick it first, **Waiting for you** offers **Move to done** (or **Not now**). Nothing changes in the tracker until you press it. See [F-048](../features/F-048-issue-todos.md).

![An issue to move, in Waiting for you](images/connections/4-issue-offer-light.png)

To filter the list:

```bash
fathom actions --initiative cloud-migration
fathom actions --platform billing --due-before 2026-12-31
fathom actions --owner "Ana Silva"
```

### What others owe you

To-dos → **Waiting on others** lists the open to-dos owned by anyone but you, by person, most overdue first, with when each was asked for. **Copy a nudge** copies a short follow-up ("Hi Bob, a quick check on these: ...") to paste into a chat or an email. The first time, it asks for the names you go by (saved as `me:` in `config.yaml`). Today shows the count, and in a terminal:

**Before a 1:1.** People marks everyone you met twice or more in the last two months with **1:1**. Their page opens with what they owe you, what you owe them, the last meetings you were both in and their open questions, and an agenda that starts with your own points: jot them during the week under `## Next 1:1` on their page. **Copy as Markdown** pastes it into the meeting notes; `fathom one-on-one "Lena Fischer"` prints the same. Add `one_on_one: true` (or `false`) to a person page to list (or hide) someone.

![People → Lena Fischer → 1:1](images/one-on-ones/1-one-on-one-light.png)

```bash
fathom actions waiting           # by person
fathom actions waiting --nudge   # with a follow-up for each
```

## Add an initiative

Ask in chat:

```bash
fathom chat
```

Then say: "Add an initiative called Cloud migration. It touches Billing, CRM and Payments. Goal: move customer-facing platforms to the cloud by Q2." The initiatives agent writes the page in `wiki/initiatives/` and asks you for what is missing. It proposes a status and cites the source for it.

You can also write the page by hand. The frontmatter is shown in [how it fits together](how-it-fits-together.md#worked-example-a-cloud-migration). Write your objectives as plain text under `## Objectives`.

To check it:

```bash
fathom initiatives
fathom initiative cloud-migration
```

`fathom initiatives` lists open initiatives (add `--all` for closed ones too). `fathom initiative <name>` prints the page, then any problems found, one per line.

**Share its status.** On its dashboard, **Publish status…** shows the exact report that would be sent (status, goal, milestones, Status, Scope and Decision log; never your working notes) and **Publish** sends it: the first time it creates a page in your team's wiki, then it updates the same page. In a terminal: `fathom publish-status cloud-migration`, then `--yes`. See [F-049](../features/F-049-status-publish.md).

![Publish status: the preview](images/connections/5-publish-preview-light.png)

## Add a platform and its team

Ask in chat: "Add a platform called Billing. Ana Silva is the lead and João Costa is the architect. It uses PostgreSQL and the repository is billing-service." The platforms agent writes `wiki/platforms/billing.md`. Its team looks like this in the frontmatter:

```yaml
team:
  - person: "[[Ana Silva]]"
    role: Lead
  - person: "[[João Costa]]"
    role: Architect
technologies: [PostgreSQL]
repositories: [billing-service]
connects_to: ["[[Payments]]"]
```

Every team member needs a role. Then check it:

```bash
fathom platforms
fathom platform billing
```

## Add a community (a guild, a forum)

For a gathering that comes back on a subject (a community of practice, a guild, a chapter, a cross-team forum), ask in chat: "Add a community called Architecture guild. It meets every other Thursday at 15:00, Lena Fischer hosts it, and Priya and Sam are members. Its purpose is to agree how we design services and keep the ADRs." The communities agent writes `wiki/communities/architecture-guild.md`:

```yaml
type: community
title: Architecture guild
format: Community of practice
purpose: Agree how we design services and keep the ADRs
cadence: Every other Thursday, 15:00
host: "[[Lena Fischer]]"
members:
  - {person: "[[Priya Raman]]", role: Note taker}
  - "[[Sam Okafor]]"
```

When you capture one of its meetings, the meetings agent adds `communities: ["[[architecture-guild]]"]` to the meeting page and tags the follow-ups `#community/architecture-guild`. The page then lists its members, when it last met, its meetings and its open to-dos, and the overview gets a communities table. In the web UI it is on the **Dashboard** (under Groups, Communities or Guilds, depending on your names), with its files and worklog. A community has no status; check it with:

```bash
fathom communities
fathom community architecture-guild
fathom actions --community architecture-guild
```

## Keep a file you received

Someone sent you a budget, a deck or a checklist about an initiative, a platform or a community? In the web UI, open **Dashboard**, pick it, and drop the file on the **Files** card (or press **Add files**). Fill in **From** and a **Note** first if you like. Fathom keeps the file as it came in `raw/files/`, reads its text (Word, Excel, PowerPoint, PDF, email, text, CSV) into a page in `wiki/sources/`, and lists it under `## Files` on the page. Search now finds what the file says. **Summarise** has Fathom add a short summary and put what matters on the initiative and platform pages; **Download** gets the file back.

From a terminal:

```bash
fathom attach "Q4 budget.xlsx" --to atlas --platform billing --from "Ana Silva" --note "Numbers for the steering"
fathom attach quote.pdf --to kelp --summarise   # and have Fathom summarise it
fathom attach primer.pdf --community architecture-guild
fathom files --to atlas
```

**A photo of a whiteboard, a slide or a diagram:** `fathom ingest whiteboard.jpg`. Fathom has the model describe it once (every word it can read, the boxes and arrows as a list) and saves the description beside the image, then files it like any source. Turn this off with `images: {describe: false}`.

**Slides from a page:** open the page in **Notes** and press **Slides**, or run `fathom slides atlas -o atlas.md`. You get a [Marp](https://marp.app) deck: open it in VS Code with the Marp extension, or `npx @marp-team/marp-cli atlas.md --pptx` for PowerPoint.

With the **Received files** connection set, the inbox routine keeps the attachments of emails about an initiative or platform the same way: Fathom fetches the file itself, so it never passes through the model. A file attached twice is kept once.

## See who is involved where

```bash
fathom people
fathom people ana
```

This lists people, or those whose name contains the text. In the web UI, the People screen shows the same with more: pick someone to see their role and organisation, their platforms, initiatives and communities, their open tasks, the meetings they attended and who they work with. Or open a person's page and look under `## Involved in`. It lists their platforms (with role), the initiatives where they are a contact, the communities they host or belong to, and their open tasks. A person with no involvement has no such section.

If the same person exists twice, merge them. The second name is merged into the first:

```bash
fathom people merge "Ana Silva" "A. Silva"
```

## Look at the graph

Video: [Where things stand](https://zpmartins.github.io/fathom/watch/#4-where-things-stand) (1:05).

```bash
fathom graph
fathom graph --focus cloud-migration
```

The first rebuilds `graph/graph.json` and `graph/network.html`. Open `network.html` in a browser to explore people, platforms and initiatives. The second also prints a Mermaid diagram of one initiative or platform.

In the web UI, the Connections screen (Network or Star chart, depending on the names you chose) draws the same graph from your pages as they are now. Find a page and it centres on it, with one to three steps around it. Click a dot to see what it links to, double-click to centre on it, and hide the kinds of page you don't need.

## Run lint

```bash
fathom lint
```

Lint is the wiki health check. It looks for orphan pages, broken links, contradictions, stale claims and duplicates. It reports proposed fixes. It does not apply them unless you ask.

### See how healthy the wiki is

Open **Notes**: it starts on **Wiki health** (or press **Wiki health** above the page list). It shows a score out of 100 and up to six measures, with no model call: pages that cite a source, pages linked from another page, pages in the index, links that resolve, status pages and concepts updated in the last 90 days, and (once pages have claim lines) facts with a source and a date. Below are the score by week and the pages to look at; click one to open it. In a terminal:

```bash
fathom health            # the same report, with 8 weeks of history
fathom health --json     # for scripts
```

To check that Fathom answers well from the wiki, write a few questions you know the answers to in `~/.fathom/evals.yaml` (see [configuration](../architecture/configuration.md#wiki-health-and-evaluation)) and run them. This calls your model once per question:

```bash
fathom eval --check      # is the file right?
fathom eval              # ask them all and score the answers
fathom eval --demo       # the questions about the demo vault
```

The result shows on the Wiki health card. Run it again after you change a model, an agent or its instructions.

### Keep facts with their source and date

Write a fact you want to keep track of as a claim line, usually under `## Facts` on the page it is about (the librarian does this when it ingests a source):

```
- Storage spend is 34% over budget [[2026-12-11-kelp-cost-review]] 📅 2026-12-11 ^c-tp34
```

When a newer source changes it, strike the old line and point it at the new one: `- ~~Storage spend is 20% over budget~~ 📅 2026-10-02 (superseded by c-tp34) ^c-tp20`. Then:

```bash
fathom claims --check               # facts with no source or date, old, changed by a newer meeting, disagreeing
fathom claims --page tidepool       # the facts on one page
fathom claims --as-of 2026-11-01    # what the wiki held that day
```

The same findings are listed under **Facts to check** on the Wiki health card. See [F-025](../features/F-025-claims.md).

## Read your source code into the wiki

Bind a local clone of a repository to its platform; Fathom only reads it, with git:

```bash
fathom code add ~/src/billing --platform billing --url https://github.com/acme/billing
fathom code sync              # read every bound repository (no model)
fathom code list              # what is bound and the commit last read
```

Open Notes → `wiki/code/billing/`: `billing-repo` shows the modules, how they depend on each other, the stack, the API endpoints, the ADRs, who works on it and the issue keys in its commits; each module has its own page. Write your own notes under "What it does"; a sync never touches them. To have Fathom write those sections, turn on the Source code plugin and ask for an explanation (this calls your model):

```bash
fathom plugins enable code
fathom code sync --explain    # explains the parts that changed; --full for all of them
```

Set `code.schedule` in `config.yaml` (for example `"30 2 * * *"`) and `fathom serve` reads the repositories every night. See [F-026](../features/F-026-code-sources.md).

### What the code says against what was asked

Each repository also gets `billing-analysis`, and the billing dashboard a **Code** card: work items named on the platform or in its design pages that no commit mentions, commits with no work item, API endpoints no page documents, which work item changed which modules, the files that keep changing (hotspots), modules only one person knows, modules no test reaches, and where the code disagrees with the platform page. Bring your design pages and work items into the wiki (the **Issues and team wiki** agent) so there is something to compare. It is worked out from the code and the wiki, with no model, at every sync; run `fathom code analyse` after adding pages, or ask "what breaks if the invoices API changes?". See [F-027](../features/F-027-code-analysis.md).

## Check the inbox

Fathom reads your email through the mail server set in `~/.fathom/mcp.json` (see [configuration](../architecture/configuration.md#mcpjson)). To check the connection:

```bash
fathom mcp-servers test
```

You see each server with its tools, and for each tool whether it runs freely, asks you or is blocked. A tool you have not set yet asks, so set the mail tools once: in Settings → MCP servers open `mail` and press **Use suggestions** (reads run, sending asks, deleting is blocked), or `fathom mcp-servers set mail allow <tool>...`. See [setting what MCP tools may do](mcp-tool-settings.md). Then run the inbox once:

```bash
fathom run inbox
```

Fathom handles each new email on its own: it saves the ones that matter, files them on the right pages, and adds follow-up tasks. It ends with a line like `Inbox: 5 handled, 1 waiting for you, 0 failed.` An email it is unsure about waits for you; the others are not held up. Each email is handled once. A failed one is tried again next time.

To change how your inbox is handled, copy the built-in routine (`src/fathom/resources/routines/inbox.md` in the Fathom code folder) to `~/.fathom/routines/inbox.md` and edit it. Its text is given to Fathom with every email.

## Answer what is waiting

Video: [Stay in control](https://zpmartins.github.io/fathom/watch/#5-stay-in-control) (1:26).

```bash
fathom chat
```

When something waits for you, chat lists it first, then asks `1 questions, 1 approvals, 2 tasks due — answer now? [Y/n]`. Press Enter to go through them. Each one continues from exactly where it stopped. When you approve or reject, you can add a comment, such as "approve, but never cc the vendor". Fathom acts on it, and may propose a note from it. You always confirm a note before it is saved. See [how the inbox learns](how-it-fits-together.md#how-the-inbox-learns).

The same list is in `wiki/attention.md` in your vault.

In the web UI, **Waiting for you** (top right) lists the same items. Tick several approvals and **Approve selected**, or use the keys: `j`/`k` to move, `a` to approve, `r` to reject, `x` to select, `o` to open the chat. When you have approved the same tool three times in a month and never rejected it, Fathom offers to stop asking for it: **Always allow** adds the rule to `approvals.yaml`, **Keep asking** hides the offer for good.

### Review drafted replies

When an email needs an answer from you, the inbox agent (or the chat agent) writes the reply and saves it as a draft instead of sending it. Drafts are listed at the top of **Waiting for you** under **Replies to review**, and Today counts them. Change the recipients, subject or text, then press **Send**: Fathom sends exactly that text through your mail (or chat) server, and the send itself still waits for your approval below, as every send does. **Discard** drops a draft you do not want. Once a reply has gone out, **Done** clears it; if you rejected the send, **Edit again** makes it a draft again.

From a terminal:

```bash
fathom drafts list
fathom drafts show d-1a2b3c4d
fathom drafts send d-1a2b3c4d      # asks for approval before anything is sent
fathom drafts discard d-1a2b3c4d
```

Drafts are kept in `~/.fathom/drafts/`, readable only by you, and never in the vault. To have the inbox draft replies for some senders, answer its question or add a working note such as "draft a reply to invoices from Kelp".

## Run a routine

A routine is a saved task, such as the daily brief:

```bash
fathom routines list
fathom run daily-brief
```

In a terminal, `fathom run` asks you on the spot when it needs a yes. With `--no-input` (for cron) it stops there instead and prints that the routine is waiting; answer it in `fathom chat`.

To add your own routine, write a file `~/.fathom/routines/<name>.md` with what Fathom should do, in plain words. It is ready at once: `fathom run <name>`.

To run routines on a schedule, give them a time in `~/.fathom/config.yaml` (cron syntax: minute, hour, day, month, weekday):

```yaml
routines:
  inbox:       {schedule: "*/30 7-19 * * 1-5"}
  daily-brief: {schedule: "0 7 * * 1-5"}
```

Then keep the scheduler running:

```bash
fathom serve
```

Or, with Docker, run it in the background (see [getting started](getting-started.md#run-it-in-docker)):

```bash
docker compose up -d
docker compose logs -f
```

To hear when a scheduled routine waits for you or fails, have it send a notice. With the free [ntfy](https://ntfy.sh) app on your phone, subscribe to a topic name that is hard to guess, then:

```bash
fathom secret set FATHOM_NOTIFY_URL      # paste https://ntfy.sh/<your-topic>
```

```yaml
notify:
  url_env: FATHOM_NOTIFY_URL
```

`fathom notify test` sends a test notice. The notice says only which routine waits or failed, never what it found. In the web UI, Settings → Appearance → Notifications also shows a browser notification when something new waits while the tab is in the background.

To keep a copy of the vault somewhere else, set a private git repository to back it up to. With SSH keys already set up for GitHub:

```yaml
backup:
  remote: git@github.com:me/knowledge-backup.git
```

Over HTTPS, store an access token first (`fathom secret set GITHUB_TOKEN`) and add `auth_env: GITHUB_TOKEN`. `fathom serve` then backs up every night at 03:00 (`schedule:` changes it); `fathom backup run` backs up now and `fathom backup status` shows the latest attempts. Settings → Schedules → Backup does the same in the web UI. A backup commits your own edits, then pushes; it never overwrites commits already on the remote.

Each run is written to `~/.fathom/routines.log`. `docker compose stop` waits for a running routine to finish (up to 5 minutes).

## Connect a corporate system

```bash
fathom systems add
```

Fathom asks for a name, the address, the kind (`api`, `web` or `mcp`) and a description of what the system holds and how to search it. For an API system it asks for the **name** of the variable that holds the key, such as `CRM_TOKEN`, never the key itself. Store the key first with `fathom secret set CRM_TOKEN`. Fathom then shows the approval rules it proposes and saves them if you agree.

The page is `wiki/systems/<name>.md`. Edit it to set limits: which `hosts` and `paths` Fathom may visit, `max_requests` or `max_pages` per question, the buttons that are safe to click (`safe_actions`), and `explore_mode`. Then ask in chat: "What is the budget status of Atlas in the finance system?"

For a web portal, Fathom uses Chrome through the `chrome-devtools` server in `mcp.json`. **You log in yourself**, in the Chrome profile that server uses. Fathom never types a password.

```bash
fathom systems list
```

This shows each system, whether its key is set (never the key), and any page with a problem.

In the web UI, Settings → Systems does the same: **Connect a system** asks for the same things and offers the same rules. If the secret name you give is not set yet, it asks you to confirm that it is a name and not the key.

To see or change what Fathom may do without asking, open Settings → Approvals. Each rule says which tools (from which source, for which agent, under which condition) are allowed, asked about or denied; the most specific rule wins. **Try a call** shows what the rules decide for a tool and its arguments. Saving keeps the comments in `approvals.yaml`.

## Chain agents in a workflow

Video: [Workflows](https://zpmartins.github.io/fathom/watch/#6-workflows) (2:58).

Some work is always the same chain: gather, draft, let you read it, file it. Settings → **Workflows** → **New workflow** draws it as steps: an **agent step** (a prompt to an agent or to Fathom; its reply feeds the next step), **your check** (the run waits until you press **Go on** or **Stop here**) and a **branch** (if the reply says "blocked", go to another step). The diagram redraws as you type, and Save waits until the workflow makes sense.

![A workflow and its diagram](images/workflows/1-card-light.png)

Or say it in words: in **Describe it**, on the same page, write "read a meeting's notes, draft a status update, let me check it, then file it". The chat shows the workflow it would make and asks **Replace the current definition?** Nothing changes until you press **Replace it**, and nothing is saved until **Save**. Ask for changes the same way. Each message is one call to your default model.

![The chat proposes a workflow](images/workflows/4-chat-light.png)

Type the input (a meeting's name, say) and press **Run**. Each agent step is a normal chat turn under your approvals, so a tool that asks shows in Waiting for you; answer it, then press **Continue** on the run. A run that waits at your check also shows in Waiting for you. Try a new workflow with **Dry run** first: nothing is written or sent.

![A run waiting at your check](images/workflows/2-run-light.png)

**Add a schedule** runs a workflow by itself, for example every Friday at 16:00 with "the Kelp weekly sync". It runs while `fathom serve` runs, and stops at your check like any other run.

![A workflow with a schedule](images/workflows/6-schedule-light.png)

**Versions** shows every save and what changed in it. **Restore** brings an earlier one back as the newest.

![A workflow's versions](images/workflows/5-versions-light.png)

In a terminal: `fathom workflow new status-update` saves an example to start from, `fathom workflow run status-update "the Kelp weekly sync"`, then `fathom workflow continue <run>`. See [F-043](../features/F-043-agent-workflows.md).

## Hand a task to a remote agent

A partner or another team may run an agent of its own that speaks A2A. List it in Settings → Agents → **Remote agents**: a name, its https address and, if it needs a token, the name of the secret that holds it (add the secret in Settings → Keys). **Check** reads its Agent Card and sends nothing. Give it **Run**, **Ask me** or **Block**; not set, it asks.

![Remote agents in Settings](images/remote-agents/1-settings-light.png)

Then ask in chat ("ask partner-research what changed in cold-chain logistics"), or add a **remote agent step** to a workflow. Before anything is sent to an agent set to Ask me (or not set), you see the exact message, in Waiting for you or on the run, with **Send** and **Stop here**. Its answer counts as outside content, so later calls that send things out ask you.

![A run waiting before it sends to a remote agent](images/remote-agents/2-waiting-light.png)

In a terminal: `fathom remote-agents add NAME URL`, `fathom remote-agents check NAME`, `fathom remote-agents set NAME ask`. See [F-042](../features/F-042-remote-agents-a2a.md).

## Let other tools ask your agents

Claude Code, Claude Desktop or another agent connected to Fathom's MCP server can ask your assistant a question, give a task to an agent you offer, or run a routine.

1. Add `agents` to `mcp_server.expose` in `config.yaml` (for example `expose: [read, capture, agents]`) and restart `fathom serve`.
2. In Settings → Agents, open an agent and switch on **Offer to other tools**. The list marks it **MCP**.
3. Connect the tool over HTTP: `http://127.0.0.1:8765/mcp` with the token from `fathom mcp token` (agent calls need `fathom serve`; `fathom mcp` over stdio only reads).

![An agent offered to other tools](images/mcp-agents/1-offer-light.png)

The tool then has `ask`, `run_agent`, `run_routine`, and `agent_<name>` for each agent you offer. Each call is a chat of its own in Fathom, named `mcp-<tool>-…`, and costs a turn. What the tool asks for counts as outside text, so anything the agent would send or change outside Fathom waits for you in Waiting for you, even when that tool is set to Run; the tool hears `waiting_for_owner` and asks again with `agent_status` later.

![A step from an MCP client's request waiting for you](images/mcp-agents/2-waiting-light.png)

The prompts `daily-brief`, `meeting-prep` and `initiative-review` come with the read tools: the other tool's own model writes them from Fathom's pages. See [F-012](../features/F-012-mcp-server.md).

## Make a new agent

When a kind of job keeps coming back, give it an agent of its own. Open Settings → Agents → **New agent** and say what it should do, in a sentence:

> Every Friday at 4pm, write release notes from closed tickets

**Draft it** works out a name, what the agent is for, its tools (here: write pages, search, and your issue tracker), its instructions, a schedule (Fridays at 16:00) and an approval rule that lets it read the tracker without asking. Nothing is made yet: you see the draft, with notes on anything it assumed or that needs setting up, and change what is wrong. Untick the schedule or a rule you do not want, then **Create agent**. The agent is used from your next message, and the schedule becomes a routine in Settings → Schedules. **Draft with AI** asks your model for the draft instead (one model call); a template (Researcher, Writer, Regular report, Follow-ups, Systems explorer) is another place to start. Say "read-only" or "never send" and the agent gets no write tools and a rule that refuses them.

You can also ask in chat: "make me an agent that watches our issue tracker for blocked tickets each morning". Fathom saves a draft and the New agent panel lists it under **Drafted in chat** for review.

To share an agent, **Export** it from its row (one `.agent.yaml` file, or a `.zip` when the folder has code). **Import a file** in the New agent panel registers one someone sent you: it shows what the agent uses first, asks before adding code (`tools.py`) or the approval rules the file carries, and never replaces an agent you have unless you say so. **Duplicate** makes your own copy of any agent, a built-in or a plugin's included. In a terminal:

```bash
fathom agents new -d "every Friday at 4pm, write release notes from closed tickets"
fathom agents new road -t writer -d "the product roadmap"
fathom agents import ~/shared/release-notes.agent.yaml --with-approvals
fathom agents import ~/git/my-agents/            # a folder of agent folders
fathom agents export release-notes -o ~/shared/
fathom agents copy librarian my-librarian
fathom agents drafts                             # drafts made in chat
```

**Try it before you trust it: Dry run.** Open the agent in Settings → Agents, type what it should do in **Dry run** and press the button. The agent works on it as usual, but only its reads of the vault run: every other call, a mail, a change to an issue, a file write, a question for you, is listed instead, with what a real run would do (*Would run*, *Would ask you*, *Blocked*) and why. Nothing is written or sent. It does call the model, so it costs a turn's tokens. In a terminal: `fathom dry-run --agent release-notes "write this week's notes"` (or `--routine daily-brief`). See [F-045](../features/F-045-agent-dry-run.md).

![Dry run in Settings → Agents](images/dry-run/1-dry-run-light.png)

**Every decision in one place: the decision log.** Write decisions under `## Decisions` in meeting notes (one per bullet) and capture the ones made elsewhere as `decision: Atlas moves to eu-west #initiative/atlas` (quick capture, `fathom capture`, a `[fathom decision]` mail, or a coding agent through Fathom's MCP server). Each initiative, platform and community page gets a **Decision log** section, Progress shows a **Decisions** card, `fathom decisions --page atlas` prints them, and [[decisions]] lists them all by subject.

![Progress → Project Atlas → Decisions](images/decision-log/1-progress-decisions-light.png)

**Check every tool at once: Tool decisions.** Settings → Tool decisions lists each tool your agents can use, grouped by where it comes from, with **Runs**, **Asks you** or **Blocked** and the rule or setting behind it. Pick an agent to see only its tools, or **Acts outside** to see what would send or change things outside your vault. MCP tools can be set on the row.

![Settings → Tool decisions](images/tool-decisions/1-tool-decisions-light.png)

## See what changed this week

```bash
fathom digest            # the last 7 days: tasks done and due, status changes, meetings, pages
fathom digest --save     # also keep it as wiki/digests/<date>.md
```

In the web UI, Activity opens with **What changed**; the arrows step a week back or forward. To get one every Monday morning, add `digest: {enabled: true}` to `config.yaml` (with `notify:` set, a one-line notice tells you it is ready).

## Import your existing notes

Have notes in Obsidian, Notion or a folder of Markdown files? Check what would come in first:

```bash
fathom import notes ~/Obsidian/Work --dry-run
fathom import notes ~/Downloads/Notion-export.zip
```

The files are copied as they are into `raw/imports/<name>/` in one commit, and are searchable straight away. Links, hidden folders and any note that holds one of your secret values are left out (the dry run says which). Then have the librarian turn them into wiki pages, a few at a time:

```bash
fathom import continue --limit 5   # one conversation per note
fathom import status               # how many are done
```

A note that stops for a question is tried again on the next run. In the web UI, Settings → Import notes does the same with a `.zip`: **Import**, then **Ingest next note**.

Importing the same folder or `.zip` again, for example after a new export? Fathom notices, shows what would change, and asks:

- **Merge** adds new notes and updates changed ones. Nothing is removed, and notes you edited stay as you left them.
- **Duplicate** adds a second copy in its own folder.
- **Replace** makes the earlier import match the new one, and removes notes that are no longer in it. The old versions stay in History.

In a script, say it up front: `fathom import notes ~/Obsidian/Work --again merge`.

## Other useful commands

The [commands page](commands.md) lists the main ones together.

- `fathom approvals list` shows which tools run freely, which ask you first, and which are blocked.
- `fathom approvals explain <tool>` says why a tool has its rule.
- `fathom approvals tools` lists every tool each agent can use, with its decision.
- `fathom prep [<event>]` shows the prep for your next meeting or a given one, gathered from the vault; `fathom prep --ai <event>` has the agent write a brief instead (also used for an event not on today's agenda), and `fathom meeting start --event <id>` starts a capture with the event's title and attendees.
- `fathom agents list` lists the agents and the model each one uses. `fathom agents model <agent> fast` gives one agent its own model (`default` to follow the default again), `fathom config models` lists the model profiles and what uses each, and `fathom config default-model <profile>` changes the default. Settings → Agents and Settings → Keys & models do the same in the web UI. `fathom agents new`, `import`, `export` and `copy` make, register, share and duplicate agents (see [Make a new agent](#make-a-new-agent)).
- `fathom reindex` brings the search index in line with the wiki.
- `fathom usage` shows this month's model calls, tokens and cost. To see cost, give each model its price (US dollars per million tokens, from your provider's price page) in Settings → Usage, and set a monthly cap there if you want one: once the month's cost reaches it, Fathom stops calling models until the 1st or until you raise it.

## Keep costs under control

**Settings → Usage → By agent** shows what each agent cost this month, on which models, and its largest request. Give your models a price first (at the bottom of that page), or it can show tokens only.

![Running cost and limits by agent](images/token-limits/1-usage-light.png)

You can then set limits:

- **For an agent:** press **Limits** in that table, or open the agent in Settings → Agents. Set tokens a month, tokens per request, or both.
- **For a model:** Settings → Keys & models → **Edit** → **Monthly cap**, in dollars or tokens, for all agents on that model.
- **For any request:** Settings → Usage → **One request**. This stops a request that goes in circles.

When a limit is reached, Fathom pauses and asks, in the chat and in **Waiting for you**. **Go on** gives the same agent some more room on the same model. **Let the main agent finish** moves the work to the main agent, and the question says which model that is and what it costs. **Stop here** ends the request and keeps what is done. Fathom never moves work to another model without your answer.

![Fathom asks at a limit](images/token-limits/2-question-light.png)

The monthly budget is different: it does not ask, it stops every model call. In the terminal, `fathom usage` shows the same table and `fathom agents limit librarian --month 2m` sets a limit ([F-052](../features/F-052-token-limits.md)).

## Watch your agents in LangSmith

If you want to see what the agents did step by step, Fathom can send their runs to LangSmith. It is off until you turn it on.

1. Make an API key in LangSmith, under its Settings.
2. In Fathom, open Settings → **Monitoring**. Choose where your account is (US, EU or your own server) and paste the key.
3. Read the box: it says what leaves this computer. **Steps only, no text** keeps your words here.
4. Turn on **Send agent runs to LangSmith**, then press **Test the key**. Your next message shows up in the LangSmith project `fathom`.

In a terminal: `fathom secret set LANGSMITH_API_KEY`, then `fathom monitoring on` (`--eu`, `--no-text`), and `fathom monitoring off` to stop. Runs already sent stay in LangSmith until you delete them there.

Next: [troubleshooting](troubleshooting.md).

## Use your own words

Settings → Appearance → **Names** decides what the screens call things: plain (goals, projects), formal (initiatives, platforms), nautical, or your own. Three more are for fun: **Galaxy** (missions, starships), **Epic quest** (quests, realms) and **Pirates** (voyages, galleons). Each draws its own map on a goal's page, and has colours to match under **Colours**: Starfield, Old map and Black flag.

![The star map: each project flies toward the goal's destination](images/naming-styles/2-star-map-dark.png)

![The quest map](images/naming-styles/3-quest-map-light.png)

![The treasure map](images/naming-styles/4-treasure-map-light.png)

To make a style of your own:

1. Pick the style closest to what you want, then press **New style**.
2. Give it a name and fill in the words you want to change. Leave the rest empty: the grey text is what you get.
3. Press **Save and use**.

![Making a style of your own](images/naming-styles/1-new-style-light.png)

**Export** gives you a small file to send to someone, and **Import a file** adds one you received. Your pages, tags and files keep their names. In the worklog and in quick capture your words work too: with projects called stations, "fixed the station Tidepool" links the project. See [F-050](../features/F-050-own-naming-styles.md).

## Connect your tools

Add each tool's MCP server under Settings → MCP servers. Then Settings → **Integrations** puts it to work: **Connections** says which server does which job (capture from email, calendar, issues, status pages, received files, replies), and **Agents for your tools** turns on an agent for your issue tracker and wiki, or for your chat. The [connections guide](connections.md) shows it in pictures. In a terminal:

```bash
fathom mcp-servers test                      # start your servers and record the tools they offer
fathom connections                           # which server does which job
fathom plugins enable work-tracker --set issues=tracker --set wiki=wiki
fathom plugins enable chat --set server=chat
```

Each tool asks until you set it. Open each server in Settings → MCP servers and press **Use suggestions**: reading runs without asking; sending, creating and changing ask; deleting is refused. Change any tool with **Run**, **Ask me** or **Block** ([picture guide](mcp-tool-settings.md)). `fathom plugins disable <name>` takes an agent and its rules out again; your servers stay.

## See what runs across your work

Fathom groups the pages that link to each other into themes, from the graph and with no model, and keeps one page for each in `wiki/themes/`. **Connections** lists them beside the graph: click one to centre the graph on it, or open its page for the summary, its central pages, its latest meetings and its open to-dos. Rename a theme or write your own notes outside the generated block, and they stay. Chat and search find theme pages like any other, so "what runs across my initiatives?" has somewhere to look.

```bash
fathom themes           # the themes now
fathom themes --write   # save them (fathom serve does it every night)
```

See [F-030](../features/F-030-themes.md).

## Accept the nightly tidy-up

Each night the gardener reads the wiki (no model) and proposes a tidy-up: index lines for pages missing from the index, an older fact struck through when a newer one replaced it, and additions to the vault's `AGENTS.md` for page types and folders it does not describe yet. It waits in **Waiting for you → Wiki tidy-up**: untick what you do not want, open **Show the change** for the diff, then **Accept** (one commit, so History can undo it) or **Reject all**. Under **For a later look** it lists what it cannot fix itself (facts a newer source may change, orphan pages, broken links). From the terminal:

```bash
fathom garden show --diff                          # what waits
fathom garden accept g-1a2b3c4d --skip index:old-notes
fathom garden reject g-1a2b3c4d
fathom garden run                                  # propose one now
```

What you turn down is not proposed again (`fathom garden reset` forgets it). See [F-029](../features/F-029-gardener.md).

The set also offers to **archive** old records nobody returns to: a meeting, source, analysis or digest whose last date is over a year old, with no open to-do and no link from a page still in use. Accepting adds `archived: <day>` to the page; nothing is moved or deleted. An archived page ranks lower in search and no longer counts as stale or orphaned in Wiki health; delete the line to bring it back. Change the year with `gardener: {archive_after_days: 180}` (0 turns it off). See [F-032](../features/F-032-intake-forgetting.md).

## Use Fathom from Claude Desktop or your IDE

Fathom is also an MCP server, so other tools can search and read your knowledge. By default it offers read tools: search, read a page, list pages, related pages, graph neighbours, initiative, platform and community status, tasks, a person, and recent activity, plus quick capture. Writing more is opt-in and waits for your approval (below). Read tools never change the vault, they see only `wiki/` (not `raw/`), and secret values are masked. Search queries go to your embedding model, as `fathom search` does.

For a client that starts servers itself (Claude Desktop, Claude Code), add Fathom to its MCP settings:

```json
{"mcpServers": {"fathom": {"command": "fathom", "args": ["mcp"]}}}
```

From a checkout, use `"command": "uv", "args": ["run", "--directory", "/path/to/fathom", "fathom", "mcp"]`.

While `fathom serve` runs, clients can also use `http://127.0.0.1:8765/mcp` with the header `Authorization: Bearer <token>`. `fathom mcp token` prints the token. Every call is checked by your approval rules (`source: fathom-mcp`) and written to the audit log with the client's name, so it shows under Activity.

### Let Claude Code file decisions back

Add `write` to `mcp_server.expose` in `config.yaml` (`expose: [read, capture, write]`). Tools then also get `add_decision`, `add_source` and `update_action`. In a repository's `CLAUDE.md` you can say, for example: "When we make a design decision here, file it in Fathom with `add_decision` on the `billing` page, with why." Each call waits for you in **Waiting for you → From other tools**:

```bash
fathom mcp pending            # what waits, from which tool
fathom mcp approve m-1a2b3c4d # it is written now
fathom mcp reject m-1a2b3c4d
```

The tool asks `approval_status` for the outcome. To stop being asked for one tool and one client, add a rule such as `{source: fathom-mcp, agent: "mcp-client:claude-code", tool: add_decision, decision: allow}` to `approvals.yaml`. See [F-028](../features/F-028-mcp-write.md).

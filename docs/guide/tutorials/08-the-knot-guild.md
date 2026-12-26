# 8. The Knot Guild

*In which Marina keeps track of a meeting that belongs to no voyage and no ship, and Fathom gives it a page of its own.*

**You learn:** communities (the web UI calls them groups, communities or guilds), the `communities` field on a meeting, `#community/` tasks, the generated `members` and `community-actions` blocks, `fathom communities`, `fathom community`, tagging from quick capture and the worklog, and meeting prep for a guild.

## The story

Every other Wednesday at 10:00, whoever is on call that fortnight meets in the chart room. Rui calls it **the Knot Guild**: the people from Anchor, Galley, Compass and Lighthouse who keep things tied down when the sea gets rough. They compare incidents, agree how to write a runbook, and argue about pager tones.

It is not an initiative: it has no goal date and never ends. It is not a platform: it runs nothing. Until now its decisions lived in four people's notebooks. Marina wants one place for it.

## Step 1: give the guild a page

In `fathom chat`:

```
> Add a community called Knot Guild. It's our on-call community of practice.
  It meets every other Wednesday at 10:00 in the chart room, Rui hosts it,
  Ana and Isla are members and Barnaby takes the notes. Purpose: share what
  we learned from incidents and keep one way of writing runbooks.
```

The orchestrator hands it to the **communities** agent, which writes `wiki/communities/knot-guild.md`:

```yaml
---
type: community
title: Knot Guild
format: Community of practice
purpose: Share what we learned from incidents and keep one way of writing runbooks
cadence: Every other Wednesday, 10:00, chart room
host: "[[Rui Alves]]"
members:
  - "[[Ana Silva]]"
  - "[[Isla Mareta]]"
  - {person: "[[Barnaby Hake]]", role: Note taker}
topics: [On-call, Runbooks, Incident reviews]
channels: ["Chat: #knot-guild"]
---
```

A community has no green, amber or red status: there is nothing for it to be late on. Instead, Fathom checks that it says why it exists (`purpose`), how often it meets (`cadence`), and who is in it. Check it:

```bash
fathom communities
fathom community knot-guild
```

```
 Community   Cadence                                 Host       Members  Open actions  Last met
 Knot Guild  Every other Wednesday, 10:00, chart room  rui-alves  4        0             
```

`fathom community` prints the page, then any problems found, one per line. "Last met" is empty: the guild has had no meeting in Fathom yet.

## Step 2: the guild meets

On Wednesday, Marina captures the meeting as in [the galley meeting](02-the-galley-meeting.md):

```bash
fathom meeting start "Knot Guild" --attendee "Rui Alves" --attendee "Ana Silva" --attendee "Barnaby Hake"
```

```
@Rui Foghorn paged everyone at 03:00 for a full disk, again
! every page must link a runbook, or it is not a page
> Barnaby writes the runbook template by Friday
> Ana moves the Anchor disk alarm to business hours
/end
```

When she reviews it (`fathom meeting review`), the **meetings** agent sees the meeting is the Knot Guild's and adds `communities: ["[[knot-guild]]"]` to the meeting page. The follow-ups carry the guild's tag:

```
- [ ] Write the runbook template 👤 [[Barnaby Hake]] 📅 2026-12-18 #community/knot-guild ^a-kn01
- [ ] Move the Anchor disk alarm to business hours 👤 [[Ana Silva]] 📅 2026-12-23 #community/knot-guild #platform/anchor ^a-kn02
```

A task can carry a community tag next to an initiative or platform tag, as Ana's does: it then shows on Anchor's page too.

## Step 3: the page fills itself in

After the session, Fathom rebuilds the generated blocks on the guild's page:

```
## Members

<!-- members:start -->
**About:**

- Kind: Community of practice
- Cadence: Every other Wednesday, 10:00, chart room
- Last met: 2026-12-16

**Members:**

- [[rui-alves]] — host
- [[ana-silva]]
- [[isla-mareta]]
- [[barnaby-hake]] — Note taker
...
<!-- members:end -->

## Open actions

<!-- community-actions:start -->
- [ ] Write the runbook template 👤 [[Barnaby Hake]] 📅 2026-12-18 — [[2026-12-16-knot-guild#^a-kn01]]
- [ ] Move the Anchor disk alarm to business hours 👤 [[Ana Silva]] 📅 2026-12-23 — [[2026-12-16-knot-guild#^a-kn02]]
<!-- community-actions:end -->

## Meetings

<!-- meetings:start -->
- [[2026-12-16-knot-guild]] (2026-12-16)
<!-- meetings:end -->
```

The change spreads:

- **`wiki/overview.md`** gets a third table, the communities, with the cadence, host, members, open actions and when each last met.
- **Barnaby's page**, under `## Involved in`, lists the Knot Guild with his role.
- **`wiki/actions.md`** lists Barnaby's task under "By community". Ana's task has a platform tag, so it is listed with Anchor.

```mermaid
flowchart LR
  meet[Meeting page<br/>communities: knot-guild] --> mtg[Knot Guild: meetings block<br/>and Last met]
  task[Task line<br/>#community/knot-guild] --> act[Knot Guild: community-actions block]
  task --> inv[Barnaby Hake: Involved in]
  page[Guild frontmatter<br/>host, members] --> mem[Knot Guild: members block]
  page --> inv
  mtg --> port[overview.md: communities table]
  act --> port
```

Write what the guild decided under `## Recent decisions`, in your own words (or ask the communities agent to keep it): it is outside the markers, so it is yours.

## Step 4: tag it as you go

Between meetings, Marina remembers something. She presses `C` in the web UI and types:

```
Ask Isla for the Compass runbook @Isla in the guild Knot Guild by friday
```

The to-do is tagged `#community/knot-guild`, with no model call, because the guild's name comes right after the word "guild". The words "community", "group" and "forum" work the same way. A name with no such word in front is left alone, so a plain sentence never tags the wrong thing.

In the evening she adds a line to her worklog:

```bash
fathom log "Reviewed the pager tones with Rui in the guild Knot Guild for 30m"
```

Rui and the guild become links, and the guild's dashboard shows the line on its **Worklog** card.

## Step 5: the web UI, and before the next meeting

Open **Dashboard**. With nautical names the overview has a **Guilds** card (formal names say Communities; plain names say Groups). Pick the Knot Guild: its purpose, who is in it, when it last met, its meetings, its open to-dos, the files people sent about it (drop the runbook template on its **Files** card) and its worklog.

Two weeks later, the calendar has "Knot Guild" at 10:00. Under it on **Today**, **Prep** starts with the guild: its purpose, cadence, when it last met and the to-dos still open, then who is coming. In a terminal:

```bash
fathom prep
fathom actions --community knot-guild
```

Barnaby's template is still open. Marina knows what to ask first.

## Try it yourself

1. Think of a meeting you go to that is not about one project: a community of practice, a chapter, a forum. Ask Fathom to add it as a community.
2. Capture its next meeting, or add `communities: ["[[<its name>]]"]` to an old meeting page.
3. Run `fathom community <its name>` and check "Last met" and the open actions.

Back to the [tutorials](README.md).

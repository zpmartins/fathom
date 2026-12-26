# 3. Charting the fleet

*In which Marina launches "Operation Dry Socks" to get the servers out of the basement before the next spring tide, and Fathom keeps the chart up to date.*

**You learn:** platforms and teams, initiatives and their scope, tagged tasks, generated status blocks, `fathom initiatives`, `fathom platform`, `fathom people`, `fathom graph` and `fathom lint`.

## The story

Harbourline's servers live in the harbour office basement. Twice a year, at spring tide, the basement floods. Last time the Anchor ticketing server sat in 10 cm of seawater, and Rui had to stand on a chair holding it.

Marina starts an initiative to move Anchor, Galley and Compass to the cloud. Its official name is **Operation Dry Socks**.

## Step 1: describe the fleet (platforms)

In `fathom chat`:

```
> Add a platform called Anchor: tickets and billing. Ana Silva is the lead,
  Isla Mareta is the architect. It uses PostgreSQL, the repository is
  anchor-service, and it connects to Compass.
```

The **platforms** agent writes `wiki/platforms/anchor.md`. If anything is missing, it asks you. The frontmatter holds the facts:

```yaml
---
type: platform
title: Anchor
team:
  - person: "[[Ana Silva]]"
    role: Lead
  - person: "[[Isla Mareta]]"
    role: Architect
technologies: [PostgreSQL]
repositories: [anchor-service]
connects_to: ["[[Compass]]"]
---
```

Do the same for Galley (Barnaby Hake, Lead) and Compass (Isla Mareta, Lead). Then check them:

```bash
fathom platforms
fathom platform anchor
```

## Step 2: launch the voyage (an initiative)

```
> Add an initiative called Operation Dry Socks. It touches Anchor, Galley
  and Compass. Goal: no server below sea level by the March spring tide.
  For Compass the contact is Isla and the topics are "DNS, the old cron box".
```

The **initiatives** agent writes `wiki/initiatives/operation-dry-socks.md`. It proposes a status (green, amber or red) and names the evidence for it. Its frontmatter:

```yaml
---
type: initiative
title: Operation Dry Socks
status: amber
status_reason: Compass has not started and the spring tide is on 2027-03-10
goal: No server below sea level by the March spring tide
phase: active
platforms:
  - "[[anchor]]"
  - "[[galley]]"
  - platform: "[[compass]]"
    contacts: ["[[Isla Mareta]]"]
    topics: "DNS, the old cron box"
---
```

Write the objectives yourself, as plain text, under `## Objectives`. They are yours, and Fathom never rewrites them.

## Step 3: tasks with tags

Tasks come from meetings, email or chat. The two tags tie a task to an initiative and to a platform:

```
- [x] Copy Anchor database to the cloud 👤 [[Ana Silva]] 📅 2026-12-05 #initiative/operation-dry-socks #platform/anchor ^a-d0c5
- [ ] Switch Anchor DNS 👤 [[Ana Silva]] 📅 2026-12-19 #initiative/operation-dry-socks #platform/anchor ^a-dn55
- [x] Move Galley (it was a laptop under the stairs) 👤 [[Barnaby Hake]] 📅 2026-12-01 #initiative/operation-dry-socks #platform/galley ^a-1ap7
```

## Step 4: the chart draws itself

After the session, Fathom rebuilds the **generated blocks**. On the initiative page, the `scope` block now reads:

| Platform | State | Tasks | Topics | Contacts |
|---|---|---|---|---|
| [[anchor]] | in progress | 1/2 | | |
| [[compass]] | not started | 0/0 | DNS, the old cron box | [[isla-mareta]] |
| [[galley]] | closed | 1/1 | | |

The state comes from the tasks. None done is "not started", some done is "in progress", all done is "closed".

The change spreads to other pages:

- **Anchor's page** shows Operation Dry Socks under `initiatives`, and the open DNS task under `actions`.
- **Ana Silva's page**, under `## Involved in`, lists Anchor (Lead), the initiative and her open task.
- **`wiki/overview.md`** gets a row in the portfolio table, amber, with platform counts 1/1/1.

```mermaid
flowchart LR
  task[Task line<br/>#initiative/operation-dry-socks<br/>#platform/anchor] --> scope[Initiative: scope block]
  task --> pact[Anchor: actions block]
  task --> inv[Ana Silva: Involved in]
  scope --> port[overview.md: portfolio tables]
  pact --> port
  task --> list[wiki/actions.md]
```

Never edit inside a generated block: change the frontmatter or the task line instead, and the block follows. Anything outside the markers is yours. Fathom never touches it, not even one character.

## Step 5: look at the chart

```bash
fathom initiatives
fathom initiative operation-dry-socks
fathom graph --focus operation-dry-socks
```

`fathom initiative` prints the page, then any problems it finds, one per line. `fathom graph --focus` prints a small Mermaid diagram of the initiative's neighbours, much like this one:

```mermaid
flowchart LR
  dry[Operation Dry Socks] --> anchor[Anchor]
  dry --> galley[Galley]
  dry --> compass[Compass]
  anchor --- ana[Ana Silva]
  anchor --- isla[Isla Mareta]
  compass --- isla
  galley --- barnaby[Barnaby Hake]
  anchor -->|connects to| compass
```

`fathom graph` also rebuilds `graph/network.html`. Open it in a browser to drag the whole fleet around.

## Step 6: when the chart is wrong

Rui adds a task in a hurry and tags `#platform/foghorn`, but Foghorn isn't in the initiative's list. Fathom still shows the task and warns you:

```
! operation-dry-socks: task ^a-f0g1 is tagged #platform/foghorn, which is not in the initiative's platforms
```

Either add Foghorn to the initiative, or fix the tag. Then run the general health check:

```bash
fathom lint
```

Lint finds orphan pages, broken links, duplicates and stale claims. It proposes fixes, but changes nothing unless you ask.

## Try it yourself

1. Add one real platform with its team, and one initiative that touches it.
2. Add a task with both tags, through chat or in a meeting.
3. Open the initiative page and find the `scope` block. Then open the person's page and find `## Involved in`.

Next: [message in a bottle](04-message-in-a-bottle.md).

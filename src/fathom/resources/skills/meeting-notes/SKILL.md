---
name: meeting-notes
description: How a meeting page under /vault/wiki/meetings/ is laid out, how speakers and action items are marked, and what meeting_gaps checks. Read before drafting or editing meeting notes.
---

# Meeting notes

One page per meeting: `/vault/wiki/meetings/<date>-<slug>.md`, named like its capture without `.capture`.

## Frontmatter

```yaml
---
type: meeting
title: Atlas steering
date: 2026-12-04
attendees: ["[[Ana Silva]]", "[[João Costa]]"]
capture: "[[2026-12-04-atlas-steering.capture]]"
status: draft            # draft while questions are open, final once accepted
initiatives: ["[[cloud-migration]]"]
platforms: ["[[billing]]"]
communities: ["[[architecture-guild]]"]   # when it is a community's meeting (guild, community of practice, forum)
---
```

## Sections (all six, in this order)

`## Summary`, `## Decisions`, `## Discussion by topic`, `## Action items`, `## Open questions`, `## My notes`.

Under `## Decisions`, one decision per bullet in a full sentence. Each one is listed on the decision log of every initiative, platform and community in the frontmatter; add `#initiative/<slug>` (or `#platform/…`, `#community/…`) to a bullet that concerns another page too.

## Discussion by topic

One bullet per statement, starting with the speaker as a link and ending with how sure you are:

- `- [[Ana Silva]]: concerned the 20% cut delays the rollout (confirmed)` — the transcript or an `@name` marker says so.
- `... (inferred)` — you guessed the speaker; it counts as a gap while the page is a draft.
- `... (unconfirmed)` — the owner did not know or skipped it.
- `- The rollout slips to March (no speaker)` — nobody is known; a gap until the owner answers or it is marked `(unconfirmed)`.

## Action items

`- [ ] text 👤 [[Owner]] 📅 YYYY-MM-DD #initiative/<slug> #platform/<slug> #community/<slug>` (tags only where they apply). Without an owner or due date, ask; if the owner does not know, add `#unconfirmed`. The `^a-<id>` is added only when the notes are compiled.

## My notes

Every line of the capture, copied verbatim (`- [HH:MM:SS] text`). `meeting_gaps` checks this.

---
name: initiative-page
description: How an initiative page under /vault/wiki/initiatives/ is laid out, which frontmatter it needs and which parts are generated. Read before creating or editing an initiative page.
---

# Initiative page

One page per initiative: `/vault/wiki/initiatives/<slug>.md`. An initiative is an effort with goals and objectives, scoped to none, one or several platforms. Its page stem must not equal any platform's stem.

## Frontmatter

```yaml
---
type: initiative
title: Cloud migration
status: amber            # green | amber | red
status_reason: Billing cutover slipped two weeks
status_date: 2026-12-04
trend: down              # up | flat | down
phase: active            # planned | active | closed (optional, default active)
goal: Move all platforms to the new cloud by Q2
milestones:
  - {name: Pilot, date: 2027-01-15}
  - {name: Cutover, date: 2027-04-30}
platforms:
  - "[[crm]]"
  - platform: "[[billing]]"
    contacts: ["[[Ana Silva]]"]
    topics: ["Postgres 16 upgrade", "S3"]
    state: in-progress   # not-started | in-progress | closed (optional override)
---
```

`status`, `status_reason`, `status_date` and `goal` are required. `trend`, `phase` and `milestones` are optional. Write the objectives as prose under `## Objectives`, not in the frontmatter. Each `platforms` entry is either a `"[[Platform]]"` link or a mapping with `platform`, `contacts`, `topics` and an optional `state`. Without `state`, the platform's state is derived from the tasks tagged for the pair: none done is not started, some done is in progress, all done is closed. An explicit `state` always wins.

## Sections

Use these `##` headings, in this order:

1. Status
2. Goal
3. Objectives
4. Scope
5. People
6. Recent decisions
7. Next steps
8. Risks and issues
9. Meetings
10. Network diagram

`## Status` must cite its sources with `[[links]]`. `## People` is for stakeholders outside the platforms' contacts. The first bullet under `## Risks and issues` is shown as the top risk in the portfolio, so put the biggest risk first.

## Tasks

Tag the initiative's tasks `#initiative/<slug>`. A task that belongs to a platform also gets `#platform/<slug>`. A task tagged with a platform that is not in `platforms` still shows in the scope, and `status_check` reports it.

## Generated blocks

These are regenerated; never edit between the markers:

- `## Decision log`: `<!-- decisions:start -->` ... `<!-- decisions:end -->`, every decision from the meetings that name this page (their `## Decisions` bullets) and from `/vault/wiki/decisions.md`, newest first. Keep `## Recent decisions` for a short summary in your own words; do not copy the list there.
- `## Scope`: `<!-- scope:start -->` ... `<!-- scope:end -->`, a table with one row per platform (state, tasks done/total, topics, contacts), then the task list of each platform and a `### No platform` list for tasks tagged only with the initiative.
- `## Meetings`: `<!-- meetings:start -->` ... `<!-- meetings:end -->`, the meetings whose `initiatives` frontmatter names this initiative.
- `## Network diagram`: `<!-- graph:start -->` ... `<!-- graph:end -->`.

Text outside the markers is yours and is never touched.

## Check

Run `status_check` with the page name before finishing. It lists a missing status, reason, date or goal, a `## Status` with no cited source, a missing section, a `platforms` entry that is not a platform page, an invalid `state` or `phase`, tasks tagged with a platform not in scope, a technology topic named like a platform, and an initiative that shares its page name with a platform.

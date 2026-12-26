---
name: platform-page
description: How a platform page under /vault/wiki/platforms/ is laid out, which frontmatter it needs and which parts are generated. Read before creating or editing a platform page.
---

# Platform page

One page per platform: `/vault/wiki/platforms/<slug>.md`. A platform is a long-lived system that the owner's teams build and run. Its page stem must not equal any initiative's stem.

## Frontmatter

```yaml
---
type: platform
title: Billing
status: green            # green | amber | red
status_reason: Releases are on schedule
status_date: 2026-12-04
trend: flat              # up | flat | down
goal: Invoice every customer correctly and on time
team:
  - {person: "[[Ana Silva]]", role: Product owner}
  - {person: "[[João Costa]]", role: Tech lead}
functional_design: ["[[billing-design]]", "https://wiki.example.com/billing"]
technologies: [Postgres, Kafka]
repositories: ["https://git.example.com/billing"]
connects_to: ["[[crm]]"]
---
```

`status`, `status_reason`, `status_date` and `goal` are required. Every `team` entry needs a `person` and a `role`. `connects_to` targets must be platform pages, and a platform never lists itself. `connects_to` need not be symmetric; the profile shows both directions.

## Sections

Use these `##` headings, in this order:

1. Status
2. Goal
3. Profile
4. Initiatives
5. Recent decisions
6. Next steps
7. Risks and issues
8. Open actions
9. Meetings
10. Network diagram

`## Status` must cite its sources with `[[links]]`. The first bullet under `## Risks and issues` is shown as the top risk in the portfolio, so put the biggest risk first.

## Tasks

Tag the platform's tasks `#platform/<slug>`. A task that also belongs to an initiative gets `#initiative/<slug>` too.

## Generated blocks

These are regenerated; never edit between the markers:

- `## Decision log`: `<!-- decisions:start -->` ... `<!-- decisions:end -->`, every decision from the meetings that name this page (their `## Decisions` bullets) and from `/vault/wiki/decisions.md`, newest first. Keep `## Recent decisions` for a short summary in your own words; do not copy the list there.
- `## Profile`: `<!-- profile:start -->` ... `<!-- profile:end -->`, the team with roles, functional design links, technologies, repositories, and connected platforms in both directions.
- `## Initiatives`: `<!-- initiatives:start -->` ... `<!-- initiatives:end -->`, every non-closed initiative touching this platform with its status, this platform's state in it and tasks done/total; closed initiatives follow in a "Closed" sub-list.
- `## Open actions`: `<!-- actions:start -->` ... `<!-- actions:end -->`, the open tasks tagged `#platform/<slug>`, grouped by initiative.
- `## Meetings`: `<!-- meetings:start -->` ... `<!-- meetings:end -->`, the meetings whose `platforms` frontmatter names this platform.
- `## Network diagram`: `<!-- graph:start -->` ... `<!-- graph:end -->`.

Text outside the markers is yours and is never touched.

## Check

Run `status_check` with the page name before finishing. It lists a missing status, reason, date or goal, a `## Status` with no cited source, a missing section, a `team` entry without a person or role, a `connects_to` target that is not a platform page, a platform that lists itself, a technology named like a platform, and a platform that shares its page name with an initiative.

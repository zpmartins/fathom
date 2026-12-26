---
name: community-page
description: How a community page under /vault/wiki/communities/ is laid out (communities of practice, guilds, chapters, recurring cross-team forums), which frontmatter it needs and which parts are generated. Read before creating or editing a community page.
---

# Community page

One page per community: `/vault/wiki/communities/<slug>.md`. A community is a group that meets regularly on one subject and cuts across initiatives and platforms: a community of practice, a guild, a chapter, a cross-team forum. The web UI calls them Groups, Communities or Guilds, depending on the naming style. Its page stem must not equal any initiative's or platform's stem.

## Frontmatter

```yaml
---
type: community
title: Architecture guild
aliases: [Architecture CoP, Arch guild]
purpose: Share and agree architecture practice across the teams
format: Community of practice   # free text: guild, chapter, forum, ...
cadence: Every other Thursday, 15:00
phase: active                   # planned | active | closed (default active)
host: "[[Ana Silva]]"
members:
  - {person: "[[João Costa]]", role: Note taker}
  - "[[Mia Chen]]"
topics: [Event-driven design, ADRs, Cloud cost]
channels: ["Chat: #architecture-guild", "https://wiki.example.com/arch-guild"]
---
```

`purpose` and `cadence` are required, and there must be at least a `host` or one member. A `members` entry is a `[[person]]` or `{person, role}`; the host comes first with the role "host". There is no status: communities are not green, amber or red. `aliases` help match calendar events ("Arch guild – monthly") and typed lines to the page.

## Sections

Use these `##` headings, in this order:

1. Purpose
2. Members
3. Recent decisions
4. Next steps
5. Open actions
6. Meetings
7. Network diagram

`## Purpose` is prose: why the community exists and what it is for. Write decisions and next steps newest first, each citing the meeting with a `[[link]]`.

## Meetings

A meeting of the community names it in its frontmatter: `communities: ["[[architecture-guild]]"]`. The community's page then lists it, and its date sets "last met".

## Tasks

Tag the community's tasks `#community/<slug>`. A task that also belongs to an initiative or platform gets those tags as well.

## Generated blocks

These are regenerated; never edit between the markers:

- `## Decision log`: `<!-- decisions:start -->` ... `<!-- decisions:end -->`, every decision from the meetings that name this page (their `## Decisions` bullets) and from `/vault/wiki/decisions.md`, newest first. Keep `## Recent decisions` for a short summary in your own words; do not copy the list there.
- `## Members`: `<!-- members:start -->` ... `<!-- members:end -->`, the kind, cadence and last meeting date, then the host and members with roles, the topics and the channels.
- `## Open actions`: `<!-- community-actions:start -->` ... `<!-- community-actions:end -->`, the open tasks tagged `#community/<slug>`.
- `## Meetings`: `<!-- meetings:start -->` ... `<!-- meetings:end -->`, the meetings whose `communities` frontmatter names this community, newest first.
- `## Files`: `<!-- files:start -->` ... `<!-- files:end -->`, files received about it (only once there are some).
- `## Network diagram`: `<!-- graph:start -->` ... `<!-- graph:end -->`.

Text outside the markers is yours and is never touched.

## Check

Run `status_check` with the page name before finishing. It lists a missing purpose or cadence, a community with no host or members, a member entry without a person, a bad `phase`, a missing section, and a community that shares its page name with an initiative or platform.

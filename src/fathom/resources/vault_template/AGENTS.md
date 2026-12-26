# Vault conventions

This vault is a personal knowledge base: local markdown files in their own git repository. Markdown is the source of truth. Everything else can be rebuilt from it. Follow these rules in every session. This file grows with the vault: the nightly gardener proposes additions (a page type or a folder in use), and the owner accepts or rejects them.

## Layout

```
AGENTS.md              this file
raw/                   immutable sources
  meetings/            *.capture.md (live captures), transcripts
  email/ docs/ corporate/ assets/
wiki/
  index.md             catalog: [[link]] + one-line summary, grouped by category
  log.md               append-only: "## [YYYY-MM-DD] <op> | <title>"
  overview.md          portfolio / high-level synthesis
  actions.md           GENERATED consolidated view of action items
  attention.md         GENERATED block: what is waiting for the owner
  inbox.md             quick captures (type: inbox): to-dos and notes waiting to be filed
  sources/             one summary page per raw source
  meetings/            YYYY-MM-DD-<slug>.md
  people/ orgs/        contacts
  initiatives/         <slug>.md status pages (type: initiative)
  platforms/           <slug>.md status pages (type: platform)
  communities/         <slug>.md communities of practice, guilds, recurring forums (type: community)
  concepts/            topics, terms
  analyses/            answers to questions, saved back
  systems/             corporate system descriptions (never secrets)
  code/<repo>/         GENERATED block `code`: repository and module pages read from source code
  worklog/             <YYYY-MM-DD>.md day pages: what the owner worked on (type: worklog)
  themes/              GENERATED block `theme`: what runs across the wiki, from the graph (type: theme)
graph/                 GENERATED graph.json, network.html
.index/                GENERATED vector index (gitignored)
```

## Rules

1. `raw/` is immutable. Never modify or delete files there. Add new raw files only through `fathom ingest`, the append-only `save_source` tool, or meeting-capture code. Generic file tools must not write to `raw/`.
2. Every wiki operation logs itself. After an ingest, a filed query or a lint pass, update `wiki/index.md` and append an entry to `wiki/log.md` in the form `## [YYYY-MM-DD] <op> | <title>`. Never rewrite earlier log entries.
3. The user may edit pages by hand. Read a page immediately before editing it and make targeted edits, never full rewrites. Uncommitted user changes are committed as "owner edits" before an agent session starts.
4. Every session ends with a git commit that has a summary message, so any change can be undone.
5. Generated files (`wiki/actions.md`, the `attention` block of `wiki/attention.md`, `graph/`, `.index/`) and generated blocks inside pages are never edited by hand. Change the source line or page instead.
   - A generated block sits between `<!-- name:start -->` and `<!-- name:end -->`. The names are `graph`, `actions`, `meetings`, `scope`, `profile`, `initiatives`, `members`, `community-actions`, `files`, `involvement`, `portfolio-initiatives`, `portfolio-platforms`, `portfolio-communities`, `theme` and `themes-index`.
   - Fathom rebuilds the content between the markers after every session. Everything outside the markers is yours and stays as it is. Never remove or duplicate a marker: a block with broken markers is skipped, with a warning.
   - Do not write into `raw/meetings/*.capture.md`. A sealed capture is read-only.
6. Never write secrets (passwords, tokens, keys) anywhere in the vault.

## Page frontmatter

```yaml
---
type: person | org | initiative | platform | community | meeting | source | concept | analysis | system | action-list | inbox | worklog | repository | module | code-analysis | theme
title: Ana Silva
tags: []
initiatives: ["[[cloud-migration]]"]
platforms: ["[[billing]]"]
communities: ["[[architecture-guild]]"]
people: ["[[João Costa]]"]
status: active            # where relevant
sources: ["[[2026-12-04-steering-capture]]"]
created: 2026-12-04
updated: 2026-12-04
---
```

Feature-specific pages may add extra fields (for example `attendees` on meetings). Keep `updated` current when you edit a page.

`wiki/initiatives/<slug>.md` and `wiki/platforms/<slug>.md` are status pages (`status`, `status_reason` and `status_date` are required). Page names are unique across the wiki, so an initiative and a platform never share a name. See the `initiative-page` and `platform-page` skills.

`wiki/communities/<slug>.md` are community pages: a community of practice, guild, chapter or other group that meets regularly on one subject, across initiatives and platforms (`purpose` and `cadence` are required; no status). A meeting of the community names it in `communities:`. See the `community-page` skill.

## Links

- Use Obsidian `[[wikilinks]]`. The links define the knowledge network.
- Relationship fields in frontmatter (for example `reports_to`, `works_with`, `met_at`) become typed edges in the graph.

## Claim line (a fact with its source and date)

```
- Storage spend is 34% over budget [[2026-12-11-kelp-cost-review]] 📅 2026-12-11 ^c-tp34
- ~~Storage spend is 20% over budget~~ [[q3-invoice]] 📅 2026-10-02 (superseded by c-tp34) ^c-tp20
```

One fact per line, its source (a source page, meeting page or raw file) as `[[link]]`, `📅` the date the fact was true as of, and `^c-<id>`, its stable ID. A fact a newer source changes is struck through and points to the fact that replaced it; it is never deleted. Claim lines usually sit under `## Facts`.

## Action item line

```
- [ ] Send revised budget 👤 [[Ana Silva]] 📅 2026-12-12 #initiative/cloud-migration #platform/billing ^a-7f3k
```

This format is compatible with the Obsidian Tasks plugin. An item lives in the page it came from. `^a-<id>` is its stable ID. A task may carry `#initiative/<slug>`, `#platform/<slug>`, `#community/<slug>` or several, where `<slug>` is the page name without `.md`. `wiki/actions.md` only shows the items. Make changes at the source line. After the due date a line may carry a priority (`⏫` high, `🔼` medium, `🔽` low), a repeat rule (`🔁 every week`; also `every day`, `every weekday`, `every 2 weeks`, `every month`, `every year`, `every monday`) and a snooze date (`⏳ YYYY-MM-DD`, hidden from the open lists until that day). Keep these signs when you edit a line; ticking a repeating item adds the next one by itself.

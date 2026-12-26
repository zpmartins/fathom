# F-001: Knowledge wiki (ingest, query, lint)

| | |
|---|---|
| **Status** | In progress |
| **Phase** | 1 |
| **Depends on** | none |
| **Decisions** | [ADR-0001](../decisions/0001-llm-wiki-pattern.md), [ADR-0003](../decisions/0003-markdown-git-source-of-truth.md) |

## Summary
A persistent, linked markdown wiki that agents compile from raw sources and keep current. This is the foundation every other feature writes into.

## Why
Retrieving raw documents again for every question forgets what was learned before. Compiling the knowledge once into linked pages keeps it organised and readable by the user. (Principles 1, 3, 4.)

## User stories
- As the owner, I drop a document in, and the relevant people, initiative, platform and topic pages are updated with links back to the source.
- As the owner, I ask a question and get an answer with citations. If it's useful, I save it as a page.
- As the owner, I run a health check and get a list of contradictions, stale claims, orphan pages and missing links, with proposed fixes.

## Behaviour
- **Ingest:**
  1. The source is copied to `raw/`.
  2. The librarian (or the specialised agent for that kind of source) reads it.
  3. It writes `wiki/sources/<slug>.md`.
  4. It updates the entity, concept, initiative and platform pages the source touches (often 5–15 pages).
  5. It updates `index.md`, appends to `log.md`, refreshes the generated files, commits, then re-indexes search.
  6. It reports what changed, as a list of pages with a one-line diff summary each.
- **Query:**
  1. The agent reads `index.md`, then runs `search_wiki`, then reads the relevant pages.
  2. It answers with `[[citations]]`.
  3. The user can say "save this", which files the answer as `wiki/analyses/<slug>.md`.
- **Lint:** `lint_scan` finds orphans, pages missing from the index and broken links with the same rules as the wiki health report ([F-024](F-024-wiki-health.md)): a link may name a page by its file name or its title. The agent produces a report of contradictions, stale claims, orphan pages (no inbound links), concepts without their own page, missing links (found using `related`) and suspected duplicates. The user picks which fixes to apply.
- A **fresh vault** is created from a template: `AGENTS.md`, the folders, an empty index and log, and `git init`.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom init`, `fathom ingest <path>`, `fathom ask "<q>"`, `fathom lint`; a whole notes archive: `fathom import notes` ([F-017](F-017-notes-import.md)) |
| Web UI | Knowledge screen; chat; Activity → log |
| MCP | `search_knowledge`, `read_page`, `list_pages`, `add_source` (write), `ask` (agents) |

## What it touches
- **Vault:** the whole [vault format](../architecture/vault-format.md) is defined here.
- **Agents:** `librarian`. Shared skills: `ingest`, `query`, `lint`, `page-conventions`.
- **Approvals:** `delete` defaults to `ask`.

## Acceptance criteria
- [x] `fathom init` creates a valid vault, and running it again on an existing vault does no harm.
- [x] Ingesting a sample document creates a source page, updates at least the linked entity pages and `index.md`, appends one `log.md` entry, and makes one git commit.
- [x] Raw files are byte-identical after any agent session.
- [ ] Every query answer cites at least one page, or says that it found nothing. (The prompt rule and the search plumbing are tested offline; the model's behaviour needs a live check, pending.)
- [x] Lint detects a planted orphan page (`lint_scan`, offline test).
- [ ] Lint detects a planted contradiction in a test vault. (Needs a real model: live check R3, [live checks](../process/live-checks.md). Vector search and re-indexing are built in plan 1B, so only the live run is pending.)

## Out of scope
Importing an existing archive (F-017, later).

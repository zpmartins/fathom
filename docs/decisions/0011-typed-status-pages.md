# ADR-0011: Status pages are typed kinds on one engine

- **Status:** Accepted
- **Date:** 2026-12-05

## Context
[F-006](../features/F-006-initiatives-platforms.md) needs two kinds of status page: initiatives (work with a goal and an end) and platforms (the systems the work happens on). Both have a status that must cite a source, generated blocks, a portfolio row and a CLI table. Initiatives and platforms also depend on each other: an initiative lists platforms, and a platform shows the initiatives touching it. The earlier design had one kind, "project".

## Decision
Use **one status engine with one declaration per kind** (approach A). A `PageKind` declares the kind's name, folder, sections, task tag, portfolio row, extra checks and generated blocks. `KINDS` holds the two kinds. Facts that cross kinds (all initiatives, platforms, tasks and meetings) are built once per refresh into a `Portfolio` context, and every row and block function receives it. The status check, the block updates, the overview tables and `dashboard_data` all run on that engine.

## Alternatives considered
- **B. Two separate modules, one per kind.** Simple to read at first. But every later change (a new check, a new column, a new block rule) has to be made twice, and the two drift apart. Cross-kind facts would have to be built by each module.
- **C. One `project` type with a `kind:` field.** Only one set of code, but every page carries fields of the other kind, and the checks fill up with special cases (`if kind == ...`). Folders, tags and sections would still need to differ.

## Consequences
- Status, citation checks, blocks, portfolio rows and CLI tables are written once.
- Adding a third kind later means one new declaration, not a new module.
- Cross-kind views (initiatives touching a platform, per-pair task counts, people involvement) come from one context, so they cannot disagree.
- The engine is a little more abstract than two plain modules. Each kind's declaration must stay small, or the abstraction stops paying off.
- There is no migration from "project": 1B was never released.

## Update, 2026-12-15: a third kind without a status
[F-023](../features/F-023-communities.md) added `COMMUNITY` (communities of practice, guilds, forums) as the third kind, as this decision expected: one declaration in `core/status_pages.py`. A community has no status, so `PageKind` gained `has_status` (default true): when it is false, the status and citation checks are skipped and the kind's own checks (purpose, cadence, members) run instead, and the CLI and MCP tables leave the status cell alone.

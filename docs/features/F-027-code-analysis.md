# F-027: Functional and technical analysis of code

| | |
|---|---|
| **Status** | Shipped (one platform with its real issue tracker and team wiki is an owner check) |
| **Phase** | 3 (second brain) |
| **Depends on** | F-006, F-019, F-026 |
| **Decisions** | [ADR-0014](../decisions/0014-integrations-as-plugins.md) |

## Summary
Each bound repository gets an analysis page, `wiki/code/<repo>/<repo>-analysis.md`, and platform dashboards get a Code card. The analysis compares what the code does with what the wiki says was asked for: which work items have no commit and which commits have no work item, which API operations no page documents, and which work item changed which modules. It also says how healthy the code is: where change keeps landing on a lot of code (hotspots), which modules are mostly one person's work (knowledge risk), which modules no test reaches, which libraries other repositories also use at another version, and where the code and the platform map disagree (drift). All of it is worked out with no model.

## Why
The owner works with the source code of their projects and wanted functional and technical analysis next to the wiki. Code-health practice uses churn times size to find hotspots and author concentration for knowledge risk (Tornhill, *Your Code as a Crime Scene*); traceability from requirements to commits is the standard way to check delivery against a specification. F-026 already reads modules, imports, interfaces, owners and commit keys; F-027 reads them against the platform's pages, where design pages and work items arrive as sources (through the `work-tracker` plugin and your MCP servers, ADR-0018).

## User stories
- As the owner, I open a platform dashboard and see, for its repositories, what was asked for and not built, what was built with no ticket, and which endpoints nobody documented.
- As the owner, I see which files are hotspots and which modules only one person knows, before I plan work or a hand-over.
- As the owner, I ask Fathom "which stories changed the store module?" or "what breaks if the readings API changes?" and it answers from the trace and the module pages, with links to the code.

## Behaviour
- **When:** every `fathom code sync` saves a snapshot of the technical facts (in `<home>/code/<name>.json`, key `analysis`) and writes the analysis page in the same vault commit. When the code has not moved, a sync still reads the snapshot against the wiki as it is now and rewrites the page if the findings changed (a new design page, a new work item named). `fathom code analyse [NAME…] [--json]` does that on demand (`analyze` works too). A sync state from F-026 has no snapshot: the next sync reads the repository again.
- **Specification against implementation:** the platform's pages are its page, the pages that link it or list it under `platforms`, and the pages it links to (not people or organisations). `wiki/index.md` and `wiki/log.md` are not read. Reported:
  - work items (issue keys) named in those pages, of the projects seen in the commits (none when no commit names a work item), that no commit subject names;
  - commits in the last 180 days with no work item, and modules changed only by such commits;
  - OpenAPI operations whose path no platform page mentions (`{id}` and `:id` match any parameter name).
- **Delivery trace:** each work item named in a commit, with its number of commits, first and last day, the modules it changed and the wiki pages that name it (newest first, at most 30).
- **Hotspots:** source files changed at least twice in 180 days, ranked by changes times lines, with how many people changed them (at most 10; test files are left out).
- **Knowledge risk:** per module, the share of changes by the person who made the most and the bus factor (how few people made more than half the changes). Modules changed at least twice where one person made 75% or more are listed, linked to their person page when the name matches one.
- **Test presence:** code modules that no test module imports and that hold no test file.
- **Dependencies:** the version specs from each manifest; libraries this repository shares with other bound repositories, flagged when the versions differ.
- **Architecture drift:** technologies on the platform page (`technologies`) that no dependency or language matches; dependencies on another bound repository's package whose platform the page does not list under `connects_to`; import cycles between modules.
- **Page:** `type: code-analysis`, with `repository`, `commit`, `updated` and `platforms`. `## Reading it` (kept; the `code-analyst` agent or the owner writes it) and `## Findings` with the generated `code-analysis` block. The repository page links it. Table cells use `[[page]]` links with no alias, so a pipe never splits a cell.
- **Explain (model):** after a sync that read new commits, `fathom code sync --explain` also asks the `code-analyst` agent to write `## Reading it` (skill `code-page`).
- **Code card (web):** on a platform dashboard, for each repository bound to the platform: six tiles (asked for with no commit, commits with no work item, undocumented API operations, single-person modules, modules no test reaches, drift findings), hotspots and knowledge risk as bars, the delivery trace and the lists, with buttons to the analysis page, the repository page and each module page. It is read from `GET /api/code/analysis?platform=<stem>`, which works the report out and writes nothing. No card when no repository is bound.
- **Agents:** `code_analysis(repo)` (tool group `code`, allowed by default) returns the findings worked out now. The agent kit picks the `code` group for requests that mention hotspots, bus factor or technical debt.
- **Demo:** the Tidepool repository has six commits, one with no work item, and a functional design source (TP-101 to TP-140; TP-140 has no code, `GET /buoys/health` is not documented).

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom code analyse [NAME…] [--json]`; `fathom code sync` writes the page too |
| Web UI | Code card on platform dashboards; the analysis page in Notes |
| API | `GET /api/code/analysis[?platform=]` (read-only) |
| Agent tools | `code_analysis` (tool group `code`) |
| Config | none new |

## What it touches
- **Vault:** `wiki/code/<repo>/<repo>-analysis.md`, `log.md` entries (`code-analysis` when only the analysis moved).
- **Home:** the `analysis` key in `<home>/code/<name>.json`.
- **Approvals:** `code_analysis` added to the default builtin allow rule.
- **Code:** `core/code_analysis.py` (new), `core/code.py` (snapshot inputs, the page in the sync), `core/tools.py`, `core/registry.py`, `core/health.py`, `core/agent_kit.py`, `core/demo.py`, `cli/app.py`, `web/app.py`, `web/src/components/codeCard.tsx`, `web/src/screens/Dashboard.tsx`.

## Acceptance criteria
- [x] Hotspots, bus factor, untested modules, cycles, dependency specs and the trace are worked out from a fixture repository with no model (`tests/test_code_analysis.py`).
- [x] Work items with no commit, commits with no work item and undocumented operations are found against fixture platform and design pages; a new page changes the findings without a new commit.
- [x] Shared libraries with different versions and an unmapped dependency between two bound repositories are reported; listing the platform under `connects_to` clears it.
- [x] The owner's reading is kept; a broken block is an error that leaves the vault as it was.
- [x] The API is read-only; the Code card shows the findings and opens the pages (Vitest).
- [ ] Owner check: one platform with its real issue tracker and team wiki.

## Not in this feature
- Outdated libraries and vulnerability advisories (a plugin over an advisory MCP server, later).
- Calls between repositories over HTTP (only package dependencies are read).
- Line-level blame; changes are counted per commit and file.

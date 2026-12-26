# F-026: Repositories as sources

| | |
|---|---|
| **Status** | Shipped (binding a real repository is an owner check) |
| **Phase** | 3 (second brain) |
| **Depends on** | F-006, F-019, F-024, F-025 |
| **Decisions** | [ADR-0001](../decisions/0001-llm-wiki-pattern.md), [ADR-0014](../decisions/0014-integrations-as-plugins.md) |

## Summary
A repository the owner works on becomes a source like any other. Fathom reads a local clone with git, read-only, and writes a repository page and one page per module under `wiki/code/<repo>/`: what is in it, its key symbols, which modules use which, its dependencies, interfaces and recorded decisions, who owns it and works on it, and which work items changed it. Each sync rewrites only what the code says; the "What it does" text, written by the new `code-analyst` agent or the owner, is kept.

## Why
The owner works with the source code of their projects, and the wiki knew platforms only by what people said about them. Repository-level documentation research ([RepoAgent](https://arxiv.org/abs/2402.16667), [CodeWiki](https://arxiv.org/abs/2510.24428), [RepoGraph](https://arxiv.org/abs/2410.14684)) builds module pages bottom-up from the code and its dependency graph, and refreshes them per commit. In the LLM Wiki pattern the repository at a commit is the immutable raw layer; the pages are the compiled layer. F-027 builds the functional and technical analysis on these pages.

## User stories
- As the owner, I bind the clone of a platform's repository and get a page that tells me its modules, how they depend on each other, its stack, its interfaces and its decisions, linked to the platform.
- As the owner, I sync again after new commits and only what changed is rewritten; my own notes on a page stay.
- As the owner, I ask Fathom how a platform's code is organised, or who works on a module, and it answers from these pages (and can read a file at the synced commit).

## Behaviour
- **Binding:** `fathom code add PATH --platform P [--name N] [--branch B] [--url https://…]` records the repository under `code.repos` in `config.yaml` after checking it is a git clone with a commit. The platform must have a page. `--url` makes file and symbol links point to the commit on the code host; without it, paths are shown as code.
- **Reading (no model):** only `git rev-parse`, `ls-tree`, `cat-file`, `log` and `diff`, with hooks and fsmonitor off; nothing is checked out or written. Folders such as `node_modules`, `vendor`, `dist`, `build` and hidden folders are skipped; files over 200 KB are listed but not read; at most 30 MB is read per sync. Every string read goes through secret masking (the values in `.env`).
- **Extraction:**
  - *Modules:* the first folder that holds code below container folders (`src`, `lib`, `packages`, `apps`, `services`, `cmd`, `internal`, `pkg`, …) and below a package that is alone in its container (`src/fathom/core`, not `src/fathom`); a folder whose next level is a container (`web/src`) is entered too; each test folder is one module; files at the root form the root module. At most 80 modules (the deepest are folded into their parent).
  - *Symbols:* Python top-level classes and functions with their first doc line (syntax tree); JavaScript and TypeScript exports, Go exported functions and types, public Java types and Kotlin declarations (patterns).
  - *Imports between modules:* Python absolute and relative imports, JavaScript and TypeScript relative imports.
  - *Dependencies:* `pyproject.toml`, `requirements.txt`, `package.json`, `go.mod`, `pom.xml`, `Cargo.toml`.
  - *Interfaces:* OpenAPI or Swagger files (`METHOD /path`), `.proto` services and RPCs, GraphQL root types.
  - *Decisions:* ADRs in `docs/adr/`, `docs/decisions/` or `adr/`, with their status.
  - *People and history:* `CODEOWNERS` owners per module; authors, changes in the last 90 days and issue keys (`TP-12`) in commit subjects of the last 180 days.
- **Pages** (`wiki/code/<repo>/`): `<repo>-repo.md` (`type: repository`) with the summary from the README or manifest, the modules table, a Mermaid diagram of the module dependencies, dependencies, interfaces, decisions, authors and work items; `<repo>-mod-<module>.md` (`type: module`; a clash gets `-2`, `-3`) with its files, key symbols (linked at the line, with link shapes for GitHub, GitLab, Bitbucket Cloud and Server, and Azure DevOps), uses and used by, owners, changes, authors and work items. Both have `## What it does` (kept) and `## From the code` with a generated `code` block (rewritten). `wiki/index.md` gets a `## Code` section with a `code-index` block listing the repositories. A module gone from the repository is marked `status: removed`, not deleted.
- **Sync:** `fathom code sync [NAME…] [--full] [--explain] [--json]`. Nothing happens when the commit, the modules and the binding (platform, url, branch) are unchanged. Otherwise every block is rewritten (who uses a module can change without its files changing), one vault commit is made, and `log.md` gets a `code-sync` entry. A failed sync puts every page it touched back as it was. Text taken from the repository is made inert (no `[[`, `]]` or `<!--`). The state (last commit, a fingerprint per module) is kept in `<home>/code/<name>.json`.
- **Explain (model):** `--explain` asks the `code-analyst` agent to write "What it does" for the repository page (when the commit moved) and for the modules whose files changed (all with `--full`), following the `code-page` skill. It needs the `code` plugin.
- **Schedule:** `code.schedule` (a crontab) has `fathom serve` sync every repository; errors are logged.
- **Agents:** the `code` plugin brings the `code-analyst` agent (tools `files`, `search`, `graph`, `code`). The `code` tool group has `code_status` (the bound repositories) and `code_read(repo, path, start_line, end_line)`, which reads at most 400 lines of a file at the synced commit from git's store (never the working copy), masked; it refuses dotfiles, dot-folders other than `.github`/`.gitlab`, and secret-named files (`.env`, keys, certificates, `*secret*`, `*token*` and the like). Both are allowed by default.
- **Health and facts:** code pages are records, like sources and meetings: they are not counted as subjects needing a source, they count as a source for a claim line (F-025, dated by `committed`, the date of the last commit that touched it, so a sync alone does not make a page newer), and module pages need no index line.
- **Demo:** `fathom demo` creates a small Tidepool repository in `<home>/demo-repos/tidepool` (four commits by Lena and Priya with TP keys, two ADRs, an OpenAPI file), binds it to the Tidepool platform and reads it.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom code add|list|remove|sync` |
| Web UI | The pages show in Notes under `wiki/code/` with their diagrams; the Code card on platform dashboards is [F-027](F-027-code-analysis.md) |
| Agent tools | `code_status`, `code_read` (tool group `code`) |
| Config | `code.repos.<name>: {path, platform, branch, url}`, `code.schedule` |
| MCP | none new (the pages are searchable through the read tools) |

## What it touches
- **Vault:** `wiki/code/<repo>/`, a `code-index` block in `wiki/index.md`, `log.md` entries.
- **Home:** `<home>/code/<name>.json` (sync state).
- **Agents and plugins:** `resources/plugins/code/` (agent `code-analyst`), skill `code-page`.
- **Approvals:** `code_status` and `code_read` added to the default builtin allow rule.
- **Code:** `core/code.py`, `core/config.py` (`CodeCfg`), `core/tools.py`, `core/registry.py`, `core/scheduler.py`, `core/health.py`, `core/claims.py`, `core/demo.py`, `cli/app.py`.

## Acceptance criteria
- [x] Modules, symbols, imports, dependencies, interfaces, decisions, owners, authors and work items are extracted from a fixture repository with no model (`tests/test_code.py`).
- [x] Pages are written with a generated block; the text outside it is kept; secrets are masked.
- [x] A second sync at the same commit does nothing; a new commit rewrites the blocks, gives only the changed modules to the agent, and marks removed modules.
- [x] `code_read` reads only files in the repository at the synced commit, at most 400 lines, masked; it refuses `..`, missing and binary files.
- [x] `fathom code add|list|sync|remove` work and fail clearly; `--explain` needs the plugin and asks the code-analyst agent.
- [x] `code.schedule` adds a job to `fathom serve`; the scheduled sync never raises.
- [x] `fathom demo` binds and reads a Tidepool repository.
- [ ] Owner live check: bind one real repository, sync it, and run `--explain`.

## Out of scope
- Reading a repository through an MCP server without a local clone; the plugin can add one later.
- Tree-sitter parsing (no new dependency): languages other than Python are read by patterns.
- Specification against implementation, delivery trace, hotspots and drift: F-027.

## Open questions
- Whether interface and decision pages should be pages of their own rather than sections of the repository page.

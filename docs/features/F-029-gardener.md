# F-029: Gardener (nightly consolidation and schema proposals)

| | |
|---|---|
| **Status** | Shipped (a few nights on the real vault is an owner check) |
| **Phase** | 3 (second brain) |
| **Depends on** | F-024, F-025, F-015 |
| **Decisions** | None |

## Summary
A wiki kept by agents drifts between sessions: new pages never reach the index, a newer source changes a fact but the old line stays current, and the vault's own conventions (`AGENTS.md`) fall behind the page types and folders in use. Every night the gardener reads the vault, **without a model**, and proposes one change set: index lines, older facts struck through, additions to `AGENTS.md`. Nothing changes until the owner accepts it, in Waiting for you or on the command line; the accepted changes land in one commit, so one undo takes them all back.

## Why
Research on agent memory points the same way. Generative Agents and A-Mem consolidate memories in a separate step, and sleep-time compute moves that work to when the owner is away. Karpathy's LLM Wiki gist treats the schema file as something the owner and the agent evolve together. Fathom already measures what is wrong (F-024 health, F-025 fact checks); the gardener turns the fixable findings into changes, and leaves the owner one decision a day instead of a lint report to work through.

## User stories
- As the owner, I find a "Wiki tidy-up" in Waiting for you in the morning, tick off the changes I want, and accept them in one click.
- As the owner, I see a fact a newer meeting replaced struck through on its page, pointing to the newer fact, instead of two facts that disagree.
- As the owner, my `AGENTS.md` lists the page types and folders the vault really uses, so a new agent reads the right conventions.
- As the owner, a change I turned down is not proposed again.

## Behaviour
- **Schedule:** `fathom serve` runs the gardener every night at 02:30 (`gardener:` in `config.yaml`: `enabled`, `schedule`, `notify`). It is on by default because it only proposes. `fathom garden run`, or **Propose a tidy-up** on Notes → Wiki health, runs it now.
- **What it proposes** (in this order; at most 100 changes a set, the rest next time):
  - **Older facts** (`supersede`): two current claim lines (F-025) that the fact check finds alike, with different figures and different as-of dates. The older one is struck through and gets `(superseded by c-<newer id>)`; it is never deleted. Facts on source and meeting pages are left alone.
  - **AGENTS.md** (`schema`): a page `type` used in the wiki that the frontmatter example (`type: a | b | …`) does not list is appended to that line; a `wiki/` folder in use that the layout does not show gets a layout line with its page count and "describe it". Vaults whose `AGENTS.md` lacks those anchors get no schema changes.
  - **Index lines** (`index`): a page that health finds missing from `wiki/index.md` gets a line `- [[page]]: <summary>` under the heading for its folder (Initiatives, Platforms, Communities, People and orgs, Concepts, Sources and analyses, Meetings, Systems, Code; anything else under Other pages). The summary is the page's `summary`, `description`, `purpose` or `goal`, else its first prose line, at most 100 characters. A missing heading is added at the end.
- **For a later look:** what it cannot fix itself is listed with the set (at most 30): facts a newer source may change, orphan pages and broken links.
- **The set:** kept in `<home>/gardener.json` (mode 0600). Each change has a stable key (`index:<page>`, `supersede:<old>:<new>`, `schema:type:<t>`, `schema:folder:<f>`), a reason and a diff. A new run replaces a set still waiting.
- **Accept:** every ticked change is re-applied to the file as it is then, so an edit made since is kept; a change that no longer applies (the fact line was edited) is skipped. Only `AGENTS.md` and pages under `wiki/` are ever written. Derived pages are refreshed, `log.md` gets a `garden` entry listing the changes, and one commit is made (`fathom: gardener, N changes (...)`). If a chat turn holds the vault, the set keeps waiting.
- **Reject or leave out:** a rejected set, and every change left out of an accepted one, are remembered and not proposed again. `fathom garden reset` forgets them.
- **Notice:** when a set is waiting, a one-line notice with counts only (no page names) is sent through `notify:` if it has a URL.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom garden run [--json]`, `fathom garden show [--diff] [--json]`, `fathom garden accept ID [--skip KEY]...`, `fathom garden reject ID`, `fathom garden reset` |
| Web UI | Waiting for you → Wiki tidy-up (tick, Show the change, Accept, Reject all; the badge counts a waiting set as one); Notes → Wiki health → Propose a tidy-up |
| API | `GET /api/gardener`, `POST /api/gardener/run`, `POST /api/gardener/{id}` (`{"decision": "accept"|"reject", "skip": [keys]}`) |
| Config | `gardener: {enabled: true, schedule: "30 2 * * *", notify: true}` |

## What it touches
- **Vault:** `wiki/index.md`, claim lines on subject pages, `AGENTS.md`, `log.md` (only on accept).
- **Home:** `gardener.json` and its lock file.
- **Code:** `core/gardener.py` (new), `core/config.py`, `core/scheduler.py`, `cli/app.py`, `web/app.py`, `web/src/components/Gardener.tsx` (new), `web/src/screens/Approvals.tsx`, `web/src/components/WikiHealth.tsx`, `web/src/App.tsx`, `resources/vault_template/AGENTS.md` (lists the `worklog`, `repository`, `module` and `code-analysis` types and the `worklog/` folder).

## Acceptance criteria
- [x] A run proposes index lines, a struck older fact and `AGENTS.md` additions, and writes nothing (`tests/test_gardener.py`).
- [x] A struck line still parses as a superseded claim with the same text and sources.
- [x] Accept applies the ticked changes in one commit and keeps an edit made meanwhile; a change that no longer applies is skipped; nothing outside `wiki/` and `AGENTS.md` is written.
- [x] Rejected and left-out changes are not proposed again until reset; a new run replaces a waiting set; a busy vault keeps the set waiting; the state file is private and a broken one holds nothing.
- [x] The schedule is on by default; the notice carries counts only; the CLI and API answer a set.
- [x] The web list ticks, accepts and rejects; Propose a tidy-up runs it (Vitest).
- [ ] Owner check: a week of nightly sets on the real vault, accepted or rejected, and the index and `AGENTS.md` read right afterwards.

## Not in this feature
- Model-written consolidation (rewriting a page around a newer source): the gardener lists those facts for the librarian or the owner; a model step can come later once live runs are allowed.
- Theme pages from graph communities (F-030).

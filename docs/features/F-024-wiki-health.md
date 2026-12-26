# F-024: Wiki health and evaluation

| | |
|---|---|
| **Status** | Shipped (the live evaluation run is an owner check) |
| **Phase** | 3 (second brain) |
| **Depends on** | F-001, F-010, F-011, F-015 |
| **Decisions** | [ADR-0001](../decisions/0001-llm-wiki-pattern.md) |

## Summary
A health report of the compiled wiki, measured from the pages themselves with no model: how many pages cite a source, how many are linked and indexed, how many links resolve, how many status pages and concepts are fresh, and how that changed week by week. An evaluation set of the owner's own questions measures whether the agents answer from the wiki well.

## Why
Every agent in Fathom writes into the wiki, but nothing showed whether the result is any good. Research on agent memory measures this explicitly: [LongMemEval](https://arxiv.org/abs/2410.10813) tests extraction, multi-session reasoning, temporal reasoning, knowledge updates and abstention; [ALCE](https://arxiv.org/abs/2305.14627) checks that citations support the claims. Every later second-brain feature (F-025 to F-032) is judged by this report. (Principles 3 and 4: readable by humans, every fact traceable to a source.)

## User stories
- As the owner, I open Notes and see at a glance how well the wiki is kept, and which pages need a source, a link or an update.
- As the owner, I see whether the wiki is getting better or worse, week by week.
- As the owner, I write questions I expect the wiki to answer, run them after a change of model, prompt or agent, and see which fail.

## Behaviour
- **Measures** (each a share from 0 to 100%, higher is better; the score is their mean):
  - *Pages that cite a source:* subject pages (people, orgs, initiatives, platforms, communities, concepts, analyses and any other folder except sources, meetings, digests, systems and the worklog) whose `sources` field is set, or whose own text (outside generated blocks) links to a source page, a meeting page or a raw file. Source and meeting pages are records themselves and are not counted.
  - *Pages linked from another page:* the complement of `lint_scan`'s orphans.
  - *Pages listed in the index:* pages linked from `wiki/index.md`.
  - *Links that resolve:* `[[links]]` that name a page by its file name or its title (as the graph reads them) or a raw source.
  - *Status pages and concepts updated in the last 90 days:* initiatives, platforms and communities that are not closed, concepts and analyses, by their newest `updated`, `status_date`, `created` or `date`. Pages with none of these are not counted.
- **Lists:** pages with no source, pages not updated in 90 days, orphans, pages not in the index, broken links (50 of each; the CLI says how many more).
- **History:** one point per week (default 8, at most 52), read from the last commit of each week's last day; weeks before the first commit are left out. The current point reads the working tree, so an edit not yet committed counts at once. Nothing is stored.
- *Facts with a source and a date* (added by [F-025](F-025-claims.md)): current claim lines that link a source and carry an as-of date; left out of the score when the wiki has none.
- **`lint_scan`** now uses the same rules, so a link to a page's title (`[[Ana Silva]]` for `ana-silva.md`) is no longer reported as broken, and `attention` is never an orphan.
- **Evaluation set:** a YAML list in `<home>/evals.yaml` (or `--file`). Each question has an `id`, a `category` (`extraction`, `multi-session`, `temporal`, `knowledge-update`, `abstention`), the `question`, and what a good answer shows: `expect` (terms that must appear), `cite` (pages that must be cited as `[[page]]`, by file name or title, so a dated meeting page can be named by its title) or `abstain: true` (the answer must say the wiki has nothing). `fathom demo` writes nine questions about the demo vault there; `fathom eval --demo` uses the bundled copy.
- **Scoring** (no model): terms and citations are matched after folding case and accents, and a page cited by its title counts as cited by its file name; every cited page must exist; each sentence that cites a page must share a word of four letters or more with it (a cheap check that the citation is about the claim, not proof); an abstention must say it found nothing. A question whose turn stops for an approval fails and names the thread.
- **Running** asks each question in a fresh thread with a fixed prompt ("answer from the wiki only, cite, do not write"), so it calls the model: it is the owner's run. Results are saved to `<home>/evals/<timestamp>.json` with the answers; the newest is shown with the health report.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom health [--weeks N] [--json]`; `fathom eval [--file F] [--demo] [--only ID] [--check]` |
| Web UI | Notes opens on **Wiki health** (also a button above the page list): score, evaluation result, five measures, score by week, citations by folder, the lists (click to open a page), questions the last evaluation failed |
| API | `GET /api/wiki-health?weeks=N` |
| MCP | none yet |

## What it touches
- **Vault:** nothing written. Reads `wiki/` and `raw/` and the git history.
- **Home:** `evals.yaml` (the owner's questions), `evals/*.json` (results).
- **Agents:** none changed. `lint_scan` shares the link rules (`core/health.py: link_report`).
- **Configuration:** none. See [configuration](../architecture/configuration.md) for the two files in the home.
- **Approvals:** none. An evaluation run's turns go through the policy as any chat turn.

## Acceptance criteria
- [x] The five measures, the lists and the score are computed from a fixture wiki as specified (`tests/test_health.py`).
- [x] The history reads past weeks from git, leaves out weeks before the first commit, and counts uncommitted edits now.
- [x] `lint_scan` resolves links by title and reports the same orphans and broken links.
- [x] `fathom health` prints the report and `--json` the data; `/api/wiki-health` needs the token and checks `weeks`.
- [x] Question files are checked (category, question, expect or cite or abstain, unique ids); the bundled demo set covers all five categories.
- [x] Scoring finds missing terms, missing, unknown and off-topic citations, and failed abstentions (`tests/test_evals.py`).
- [x] `fathom eval` runs every question in a fresh thread with the scripted model, prints pass and fail, saves the run, exits with status 1 when a question fails, and `fathom health` shows it.
- [x] The web UI shows the report and the last evaluation (`web/src/test/wikihealth.test.tsx`).
- [ ] Owner live check: the demo questions (live check R1, [live checks](../process/live-checks.md)), then `fathom eval` with the owner's own questions on the real vault.

## Out of scope
- Judging answers with a model (an LLM judge). The checks here are deterministic on purpose.
- Running the evaluation from the web UI (it calls the model; the owner runs it).

## Open questions
- Whether people and org pages should need a source. They are counted today and are often the least cited.

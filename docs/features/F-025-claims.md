# F-025: Facts with provenance and time

| | |
|---|---|
| **Status** | Shipped |
| **Phase** | 3 (second brain) |
| **Depends on** | F-001, F-024 |
| **Decisions** | [ADR-0001](../decisions/0001-llm-wiki-pattern.md) |

## Summary
A fact in the wiki can be written as a **claim line**: one fact, the source it comes from, the date it was true as of, and a stable id. A fact a newer source changes is struck through and points to the one that replaced it, so the history stays on the page. Fathom checks the facts with no model (no source, no date, old, possibly changed by a newer source, possibly contradicting another) and can say what the wiki held on any earlier day.

## Why
Pages said *what* was true but not *since when* or *from where*, line by line. Agent-memory research treats facts as time-bound: [Zep / Graphiti](https://arxiv.org/abs/2501.13956) keeps when a fact was true and invalidates it instead of erasing it; [LongMemEval](https://arxiv.org/abs/2410.10813) tests knowledge updates and temporal questions, which F-024's evaluation now measures. Contradictions and stale claims were left to the model's prose during lint; now the candidates come from the pages themselves. (Principles 3 and 4: readable by humans, every fact traceable to a source.)

## User stories
- As the owner, I see where each figure on a page came from and how old it is.
- As the owner, I see which facts have no source, are old, or may have been changed by a newer meeting or source, and which two pages disagree.
- As the owner, I ask "what did we know about Tidepool's spend a month ago?" and get the facts held then.

## Behaviour
- **Claim line** (see [vault format](../architecture/vault-format.md#claim-line)): `- <fact> [[source]] 📅 YYYY-MM-DD ^c-<id>`; superseded: `- ~~<fact>~~ [[source]] 📅 <date> (superseded by c-<id>) ^c-<id>`. Task lines, lines inside code fences and generated blocks are never claims. Links after the fact are its sources; a source is a page in `wiki/sources/` or `wiki/meetings/` (by file name or title) or a file in `raw/` (`[[invoice]]` or `[[invoice.pdf]]`).
- **Checks** (`claims_check`, `fathom claims --check`), on current facts only:
  - *no source*, *no date*;
  - *old*: as of more than 180 days ago;
  - *a newer source may have changed it*: a source or meeting dated after the fact (by its `date`, or `created` when it has none; never `updated`, since editing a source page does not make it newer) links the fact's page and shares three or more words with it;
  - *may contradict another*: two facts about the same subject (the same page, or a non-source page the fact links) share at least half their words but have different numbers. These are candidates: different periods are not contradictions, and the lint skill says to judge each pair;
  - *broken supersede* (`superseded by` an id that does not exist) and *id used twice* (also on struck lines).
- **As of** (`claims_as_of`, `fathom claims --as-of DAY`): a fact counts from its date until the fact that replaced it became true. Undated facts, and struck ones with no successor, are left out.
- **Wiki health** (F-024) gets a sixth measure, *facts with a source and a date*, counted only when the wiki has claim lines, and a *Facts to check* list on the card and in `fathom health`.
- **Agents:** the librarian gets the `claims` tools. The ingest skill writes facts as claim lines and supersedes instead of overwriting; lint runs `claims_check`; query uses `claims_as_of` for "as of" questions. The agent kit offers `claims` when a new agent's description talks of facts, claims, provenance, contradictions or staleness.
- **Demo:** Tidepool and Kelp have `## Facts` sections with a superseded figure, a fact with no source, an old one that the Kelp cost review changed, and the two pages disagreeing on how far over budget storage is.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom claims [--page P] [--check] [--as-of DAY] [--json]` (`--check` exits 1 when something is found) |
| Web UI | Notes → Wiki health: the *Facts with a source and a date* meter and the *Facts to check* list (click to open the page) |
| API | `GET /api/wiki-health` has `facts` (findings) and the `facts` measure |
| Agent tools | `claims_check(page="")`, `claims_as_of(day, page="")` (tool group `claims`) |
| MCP | none yet (F-028 adds writing from coding agents) |

## What it touches
- **Vault:** nothing written by Fathom; the claim line is a new page convention (`AGENTS.md` in new vaults, `page-conventions` skill).
- **Agents:** librarian (`claims` tools, prompt), skills `page-conventions`, `ingest`, `lint`, `query`.
- **Approvals:** `claims_check` and `claims_as_of` are read-only and added to the default builtin allow rule.
- **Code:** `core/claims.py` (parsing, checks, as of), `core/health.py` (the measure), `core/tools.py`, `core/registry.py`, `cli/app.py`, `web/src/components/WikiHealth.tsx`.

## Acceptance criteria
- [x] Claim lines parse (sources, date, superseded marker, links read as labels), and task and action lines never do (`tests/test_claims.py`).
- [x] Each check finds its case on a fixture wiki, and superseded facts are never flagged for source, date or age.
- [x] One page can be checked by file name, title or `[[link]]`; an unknown page is an error.
- [x] "As of" returns the facts held on a day, following `superseded by`.
- [x] Wiki health counts facts only when there are some; the card lists the findings.
- [x] `fathom claims` prints, checks, filters by page and day, and prints JSON; the tools answer the same.
- [x] `fathom demo` has facts that show each kind of finding.

## Out of scope
- Rewriting existing pages into claim lines (the gardener, F-029, may propose it).
- Judging contradictions with a model; the checks are deterministic candidates.
- A separate claims store or graph edges for facts (F-031 may use claims in search).

## Open questions
- Whether claim ids should be minted by a tool (as `add_note` does for notes) rather than by the agent.

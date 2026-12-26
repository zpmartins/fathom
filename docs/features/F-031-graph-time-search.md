# F-031: Graph- and time-aware search

| | |
|---|---|
| **Status** | Shipped (a week of real questions on the real vault is an owner check) |
| **Phase** | 3 (second brain) |
| **Depends on** | F-010, F-009, F-024, F-025 |
| **Decisions** | None |

## Summary
Search (F-010) ranks pages by how well their words match the question. It did not see two things the wiki knows: which pages belong together, from their links, and when a page was last true. Every search now ranks its results again with both. The results seed a walk over the page graph (personalized PageRank), so the pages the other good results link to rise, and a page that matched one word in passing sinks. Up to three closely linked pages that did not match are added after the results, marked "linked to …". Newer pages get a small bonus, or a strong one on request. A new `until` filter joins `since`, so a search can cover a period. No model is called.

## Why
HippoRAG (Gutiérrez et al., NeurIPS 2024) showed that a personalized PageRank over a knowledge graph, seeded by the passages that match a question, finds connected evidence that plain retrieval misses, in one step and without an LLM. LongMemEval (Wu et al., 2024) found that assistants with long-term memory fail most at time: questions about what is current, or what was true in a period. Fathom's links are written by its agents and the owner, and its pages carry dates (F-025 facts carry an as-of date). Both are signals that cost nothing to use.

## User stories
- As the owner, I ask "where are we on storage costs?" and get the initiative, the platform and the cost review first, not the action list and the log that mention the words.
- As the owner, I ask "what is the latest on the certificate incident?" and the newest pages come first (`recent`).
- As the owner, I search "what did we decide about Atlas between October and November?" with `since` and `until`.

## Behaviour
- **Where:** every search: the agents' `search_wiki` tool, `fathom search`, the web search, and the MCP `search_knowledge` tool, both hybrid and keyword-only. The raw layer is not re-ranked.
- **Graph:** the page graph is read from `graph/graph.json` (rebuilt from the pages when it is missing or broken), undirected, weighted by the number of links. Index, log, overview, actions, inbox and attention are left out, because they link to everything. The top 10 results are the seeds, each weighted by its search score. The result is a personalized PageRank (damping 0.85, pure Python), scaled to 0..1.
- **Score:** `(1 - graph_weight) × search + graph_weight × graph`, the search score spread over 0.1..1 between the weakest and the best match (fused scores sit close together, so dividing by the best alone would let the graph decide by itself), the graph score scaled to 0..1, times `1 + recency_weight × freshness`. Freshness is 1 for a page dated today and halves every `recency_half_life_days`; a page with no date gets 0. The date is the page's `updated`, `status_date`, `created` or `date`.
- **Added pages:** at most 3 pages that did not match, the ones with the highest graph score, each shown as `linked to [[result]]` and always placed after every page that matched. None are added when a filter is given (type, initiative, platform, community, person or `since`), so a filtered search returns only what matches the filter.
- **`recent`:** the recency weight becomes 1, so the newest pages lead.
- **`until`:** only pages dated on or before the day. Undated pages are left out, as `since` does.
- **Settings:** `search:` in `config.yaml` gets `graph_weight` (0.3), `recency_weight` (0.1) and `recency_half_life_days` (90). Set either weight to 0 to turn that signal off.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom search QUERY [--since D] [--until D] [--recent]` |
| Agent tool | `search_wiki(..., until=, recent=)` |
| MCP | `search_knowledge(..., until, recent)` |
| Config | `search: {graph_weight, recency_weight, recency_half_life_days}` |

## What it touches
- **Code:** `core/search/rerank.py` (new), `core/search/indexer.py`, `core/tools.py`, `core/mcp_server.py`, `core/config.py`, `cli/app.py`.

## Acceptance criteria
- [x] Pages linked by the other results rank above a page that only shares the word. A linked page that did not match is added after them with "linked to" (`tests/test_search_rerank.py`).
- [x] With both weights at 0 the order is the search's own. No pages are added when a filter is given.
- [x] `until` keeps only pages up to the day. `recent` puts the newest first. Freshness halves at the half-life.
- [x] The settings are read from `search:`. Keyword-only search is ranked the same way. A broken `graph.json` is rebuilt from the pages.
- [x] `fathom search --until/--recent` work. The existing search, tool and MCP tests still pass.
- [ ] Owner check: a week of real questions on the real vault; tune `graph_weight` if needed.

## Not in this feature
- Reading dates from the question ("last month"): the agent passes `since`, `until` or `recent` itself.
- Ranking by fact as-of dates inside a page (F-025 `claims_as_of` answers "as of" questions).

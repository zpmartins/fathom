# F-010: Vector and hybrid search

| | |
|---|---|
| **Status** | Shipped |
| **Phase** | 1 |
| **Depends on** | F-001, F-014 |
| **Decisions** | [ADR-0010](../decisions/0010-sqlite-vector-store.md) |

## Summary
Search by meaning and by keyword over the whole knowledge base, plus "related pages" and duplicate detection.

## Why
Searching with `index.md` and grep stops scaling after a few hundred pages, and it misses things phrased differently.

## Behaviour
- **Store:** one SQLite file, `vault/.index/index.sqlite` (sqlite-vec for vectors, FTS5 for keywords). It is gitignored and sits behind a `VectorStore` interface. **Markdown stays the source of truth**, and `fathom reindex` rebuilds everything.
- **Embeddings:** the `search.embedding_profile` setting, which can point to a cloud or local model. The index records which model built it, and changing the model (or its address) triggers a full rebuild. A server that refuses 64 texts at once is asked for fewer.
- **Setting it up:** the search model is chosen apart from the chat model, local or remote, with its own address, key and name: `fathom setup --search`, or Settings → Keys & models → **Search model**. The wizard lists the server's models with those named like embedding models first, says when the text of the pages leaves the computer, never replaces the chat model's key, and offers to build the index at once. The settings page shows whether the index fits the model. One sync of an index runs at a time (`.index/sync.lock`), and a session opened with another search model leaves the index alone, so no change sends the pages twice. A search model changed in a terminal reaches a running `fathom serve` at the next turn or owner edit.
- **Indexed:** wiki pages and raw sources, split into chunks by heading (with a size cap). Each chunk carries metadata: `path`, `type`, `title`, `initiatives`, `platforms`, `communities`, `people`, `date`, `layer`, `hash`.
- **Updates** are incremental, by content hash. They run after agent sessions, after saves in the UI, and after commits.
- **Tools:**
  - `search_wiki(query, filters)`: hybrid vector and keyword search, reranked, then ranked again by the links between the results and by page dates ([F-031](F-031-graph-time-search.md))
  - `related(path)`: pages similar to a given page
  - a duplicate scan, used by lint and by contacts

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom search "<q>" [--initiative --platform --community --type --person --since]`, `fathom reindex [--full]`, `fathom setup --search [--server ollama\|lmstudio\|compatible\|openai\|off --url --model]` |
| Web UI | Global search box; "Related" panel on every page; Settings → Keys & models → **Search model** (`GET`/`PUT /api/settings/search`, `POST /api/settings/search/reindex`) |
| MCP | `search_knowledge`, `related_pages` (read) |

## What it touches
- **Configuration:** the `search` section and the embedding model profile.
- **Vault:** `.index/`, which is gitignored.

## Acceptance criteria
- [x] Deleting `.index/` and running `fathom reindex` gives the same search results.
- [x] A query phrased with synonyms finds the relevant page, while plain grep would not.
- [x] Editing one page re-embeds only that page's chunks.
- [x] The search model is set up, changed and turned off without changing the chat model or its key, and the other way round (`tests/test_search_model_setup.py`).

## Known limits
- With `search.embedding_profile: null`, or when the embedding endpoint cannot be reached, search falls back to keyword search and says so in one line. A session never fails because of the index.
- The MCP tools (`search_knowledge`, `related_pages`) wait for Phase 2. The CLI, `search_wiki`, `related` and the web UI search (Ctrl+K or ⌘K, `GET /api/search`) are built. The web search does not sync the index first (every turn and owner edit does), and it lists the generated pages (`actions`, `attention`, `overview`, `index`, `log`) after the real ones.

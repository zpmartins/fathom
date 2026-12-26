# F-030: Themes from graph communities

| | |
|---|---|
| **Status** | Shipped (reading the themes of the real vault is an owner check) |
| **Phase** | 3 (second brain) |
| **Depends on** | F-009, F-024, F-015 |
| **Decisions** | None |

## Summary
Pages answer questions about one subject. A question such as "what runs across everything?" or "what are my main threads of work?" needs structure above the page. Fathom already builds the graph of the wiki (F-009). It now splits that graph into **communities**: groups of pages that link to each other more than to the rest. Each one big enough to matter becomes a **theme page** in `wiki/themes/`, with a generated summary of what it runs across, its central pages, its pages by kind, its latest meetings, its open to-dos and the themes it connects to. No model is called. The pages refresh every night.

## Why
GraphRAG (Microsoft Research, 2024) answers "global" questions over a corpus by detecting communities in its entity graph and summarising each one. Plain retrieval misses those questions, because no single chunk holds the answer. Fathom's graph is built from the owner's own links and frontmatter, so its communities are the owner's real threads of work. Theme pages are ordinary wiki pages, so search, chat and the MCP read tools find them with no new tool.

## User stories
- As the owner, I open Connections and see the themes of my work beside the graph; clicking one centres the graph on it.
- As the owner, I ask Fathom "what runs across my initiatives?" and the theme pages are found and cited.
- As the owner, I rename a theme and add my own paragraph; the next refresh keeps both.

## Behaviour
- **Detection:** wiki pages and their links (the F-009 graph), as an undirected graph weighted by how many links join two pages. Index, log, overview and other view pages, worklog days, digests, code pages, raw files and theme pages themselves are left out. Communities come from Louvain modularity with a fixed seed, so the same graph always gives the same split. A community is a theme when it has at least 4 pages and at least one initiative, platform, community or concept. At most 12 themes.
- **Theme page:** `wiki/themes/<slug>.md`, `type: theme`, named after its two most central anchors (for example "Project Atlas and Tidepool"). The generated `theme` block holds:
  - a summary sentence: the initiatives, platforms, communities and concepts it runs across, and the people most involved;
  - pages, links between them, last activity (the latest date on its pages) and open to-dos;
  - central pages (the most linked inside the theme), pages by kind (at most 12 each), the latest 5 meetings, and the themes it connects to, with link counts.
- **Keeping pages:** a new community takes over the theme page it shares the most pages with, when it shares at least 30% of them (Jaccard). Then the page, its slug and the owner's title stay. Text outside the block is never touched. A page whose block was removed is left alone. A theme that no longer stands out keeps its page, with a note in the block that it faded; the owner can delete it.
- **Graph:** a theme page's links to its pages are `theme` edges in the graph (F-009). Connections hides theme pages until the Themes chip is turned on or a theme is picked, so the full graph is not drawn around them.
- **Index:** `wiki/index.md` gets a generated `themes-index` block under `## Themes`.
- **Health:** theme pages are generated views. They are not subjects that need a source, and a link from a theme page does not make a page "linked" (F-024).
- **When:** `fathom serve` refreshes the themes every night at 02:15 (`themes:` in `config.yaml`). `fathom themes --write` refreshes them now. Each refresh is one commit, `themes: N themes`, and only happens when something changed.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom themes` (show), `fathom themes --write` (save), `--json` |
| Web UI | Connections: **Themes** beside the graph when no page is picked; a theme centres the graph on its page, and **Open the page** opens it |
| API | `GET /api/themes` |
| Config | `themes: {enabled: true, schedule: "15 2 * * *"}` |
| Vault | `wiki/themes/*.md`; the `themes-index` block in `wiki/index.md` |

## What it touches
- **Code:** `core/themes.py` (new), `core/config.py`, `core/scheduler.py`, `core/health.py`, `core/graph.py`, `cli/app.py`, `web/app.py`, `web/src/components/Themes.tsx` (new), `web/src/screens/Graph.tsx`, `resources/vault_template/AGENTS.md` (the `themes/` folder, the `theme` type and the two block names), `resources/skills/query/SKILL.md` (broad questions start from the theme pages).

## Acceptance criteria
- [x] Two clusters with one link between them become two themes, split the same way every time, with titles, open to-dos, last activity and links between them (`tests/test_themes.py`).
- [x] Saving writes the pages and the index block in one commit. A second refresh with nothing new makes no commit. The owner's title and text are kept, and a new page joins its theme.
- [x] A faded theme keeps its page with a note. A vault with no links has no themes.
- [x] Theme pages do not count as links in wiki health.
- [x] The schedule is on by default. The CLI and API list the themes. The graph screen lists them (Vitest).
- [ ] Owner check: the themes of the real vault read as the owner's real threads of work.

## Not in this feature
- Model-written theme summaries (a librarian pass can add prose outside the block once live runs are allowed).
- Hierarchical themes (communities of communities).

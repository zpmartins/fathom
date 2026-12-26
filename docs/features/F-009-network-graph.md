# F-009: Network graph and diagrams

| | |
|---|---|
| **Status** | Shipped |
| **Phase** | 1 (interactive web graph: phase 2, built) |
| **Depends on** | F-001 |

## Summary
The whole knowledge base shown as a network of people, initiatives, platforms, communities, meetings, technologies and systems: an interactive graph, plus a small diagram on each initiative, platform and community page.

## Why
Everything is connected. Seeing those connections answers questions like "who's involved in what?" and "what does this decision affect?".

## Behaviour
- The graph builder parses `[[links]]` and the relationship fields in frontmatter into a `networkx` graph. Nodes are typed by `type`. Edges are typed by field, or are a generic `links` edge.
- It outputs:
  - `graph/graph.json`
  - `graph/network.html` (standalone)
  - a **Mermaid diagram** in each initiative and platform page, inside a `<!-- graph:start -->…<!-- graph:end -->` block
- It is rebuilt after every compile step.
- The graph also works in Obsidian's graph view, because the links are standard.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom graph [--focus <initiative, platform or community>]` |
| Web UI | Graph screen (Connections / Network / Star chart, by naming style): show or hide node types, find a page and centre on it with 1 to 3 steps around it, click a node to see its links, open its page |
| MCP | `graph_neighbors(node, depth)` (read) |

## Acceptance criteria
- [x] A link from A to B produces an edge in `graph.json`.
- [x] Team, scope, technology and repository edges: a platform's `team` gives a `team` edge to the person (with the role), an initiative's `platforms` give `scope` edges and its contacts give `contact` edges, and `technologies` and `repositories` give `uses` and `repo` edges.
- [x] Status-page diagrams are regenerated without touching any content outside the generated block.

## Known limits
- Built: `graph/graph.json`, `graph/network.html` (standalone, no network access), the Mermaid block in initiative and platform pages, `graph_neighbors` and `fathom graph`, the MCP tool `graph_neighbors`, and the web Graph screen.
- The web Graph screen (`GET /api/graph?focus=&depth=&types=`) builds the graph from the pages as they are, so an edit shows without `fathom graph`. It draws its own force layout in SVG (no graph library). Over 400 nodes, the best connected are kept and the rest are counted; pages with no link to anything shown are left out and counted.
- A technology without a page becomes the node `tech:<folded name>`; a repository becomes `repo:<value>`. If a `technology` or `concept` page has that stem or title, the edge goes to the page. Links inside generated blocks are not edges.
- The diagram shows at most 25 nodes and summarises the rest as "+N more"; repositories are left out.
- An initiative page with malformed `graph` markers is skipped and gets a warning (`! ...`) on every turn until the markers are fixed.

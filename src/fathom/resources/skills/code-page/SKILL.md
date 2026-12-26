---
name: code-page
description: Write the "What it does" section of a repository or module page, or the "Reading it" section of an analysis page, under wiki/code/; answer impact and code-health questions from those pages.
---

# Explain a repository or module page

Pages under `/vault/wiki/code/<repo>/` are written by `fathom code sync`:
`<repo>-repo.md` for the repository and `<repo>-mod-<module>.md` for each
module. Each has a generated block (`<!-- code:start -->` … `<!-- code:end -->`)
that is rewritten on every sync. Never edit inside it.

For each page you are given:

1. Read the page. The block lists the module's files, key symbols with their
   first doc line, the modules it uses and that use it, owners, who works on
   it, work items and the number of recent changes.
2. If the symbols and doc lines are not enough to say what it is for, read
   one or two of its main files with `code_read(repo, path, start, end)`
   (the entry point, the file named like the module, the one with the most
   symbols). Do not read the whole module.
3. Replace the text under `## What it does` (above `## From the code`) with
   three to six sentences: what the module is for, its main parts by name,
   how it fits with the modules it uses and that use it, and anything
   notable (an external service it calls, a schema it owns). For the
   repository page: what the system does, its main modules and how a request
   or job flows through them, how it is built and run if the facts show it,
   and which platform it belongs to (`[[platform]]`).
4. Link people by their person pages when the authors match one, and the
   platform, concepts and other modules by `[[link]]`.
5. Facts a reader may want to check later (a dependency version, who owns a
   module) can be claim lines (see `page-conventions`, "Facts"), citing the
   repository page as the source and the sync date.
6. Keep `updated` current. Report the pages you changed, one line each.

## The analysis page

`<repo>-analysis.md` has a generated `code-analysis` block under
`## Findings` (specification against implementation, delivery trace,
hotspots, knowledge risk, test presence, dependencies, architecture drift).
Write `## Reading it` above it: three to six sentences on the findings that
matter most and why, each citing the module page or the platform page it is
about. A work item with no commit may simply not be started; an undocumented
endpoint may be internal. Say what to check, not what is wrong. Never
invent a finding that is not in the block. `code_analysis(repo)` gives the
same findings worked out now, if the page looks stale.

## Impact questions

For "what breaks if X changes", start at the module or interface named,
follow **Used by** on the module pages and `connects_to` on the platform
pages (`graph_neighbors`), and cite the module pages and the file links at
the line. Say which links come from the code (imports, dependencies) and
which from the wiki (the map), and what you could not see (calls over HTTP
between repositories are not read from the code).

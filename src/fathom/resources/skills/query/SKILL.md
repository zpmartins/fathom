---
name: query
description: Answer a question from the wiki with [[citations]] - read the index, search, read the relevant pages, answer; optionally file the answer as an analysis page.
---

# Answer a question from the wiki

1. Read `/vault/wiki/index.md` to see what exists.
2. Run `search_wiki` with the key terms (try synonyms and names if the first search is thin).
3. Read the relevant pages, and the raw sources they cite when precision matters.
4. For a question about an earlier time ("as of March", "what did we know before the review"), run `claims_as_of(day, page)` and answer from the facts held on that day, citing their sources.
5. For a broad question ("what runs across my work", "what are the main threads", "what connects X and Y"), start from the theme pages in `/vault/wiki/themes/` (listed under `## Themes` in the index): each groups pages that link to each other, with its central pages and the themes it connects to.
6. Answer concisely with `[[citations]]` to the pages that support each claim. Every answer cites at least one page, or says plainly that the wiki has nothing on it. Never invent facts.
7. If the user asks to save the answer, file it as `/vault/wiki/analyses/<slug>.md` (`type: analysis`, with `sources`), add it to `index.md` and append `## [YYYY-MM-DD] query | <title>` to `log.md`.

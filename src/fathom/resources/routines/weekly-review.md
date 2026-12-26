---
description: Confirm the status of every active initiative and platform, then a lint pass
---
Run the owner's weekly review.

1. **Initiatives.** For each active initiative (not closed), send a task to the `initiatives` agent: run `status_check` on its page, propose a green, amber or red status from the evidence in the wiki, and report the problems found and the proposed status under `## Questions`. Ask the owner to confirm or correct each status with `ask_user` (at most 3 questions per call), then send the answers back to `initiatives` so it updates `## Status` with its sources.
2. **Platforms.** Do the same for each platform through the `platforms` agent.
3. **Lint.** Ask the `librarian` for a lint pass of the wiki and include its findings.

Reply with `## Initiatives`, `## Platforms` and `## Lint`: one line per page with its confirmed status (or what is still open), and the lint findings as a list.

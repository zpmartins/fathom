---
name: lint
description: Health-check the wiki - run lint_scan and claims_check, then review flagged and related pages for contradictions, stale claims, orphans, missing pages and links, and duplicates; report proposed fixes without applying them.
---

# Lint the wiki

1. Run `lint_scan` for the structural findings: orphans, pages missing from the index, broken links. Run `claims_check` for the facts: no source, no date, old, possibly changed by a newer source, possible contradictions (judge each pair: different periods or subjects are not contradictions).
2. Read the flagged pages and their neighbours. Look also for:
   - contradictions between pages (different facts for the same thing),
   - stale claims (superseded by a newer source or status),
   - concepts mentioned repeatedly without their own page,
   - missing links (a page names an entity that has a page but does not link it),
   - suspected duplicates (two pages for the same person, platform, initiative, community or concept). Also call `find_duplicates` for people and orgs.
3. Report each finding with the page(s) involved and a proposed fix. **Do not apply fixes unless asked**; the user picks which to apply.
4. When fixes are applied, append `## [YYYY-MM-DD] lint | <summary>` to `/vault/wiki/log.md` and update `index.md` if pages were added or renamed.

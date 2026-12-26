---
name: ingest
description: Compile a raw source (document, email, notes) into the wiki - save it to raw/, write its source page, update every touched entity/concept/initiative/platform/community page, the index and the log, then report the changes.
---

# Ingest a source

Follow `page-conventions` throughout.

1. **Save the source.** If the text is not yet in `/vault/raw/`, store it with `save_source(kind, title, content)` and use the returned path. Never write to `raw/` any other way. If it is already in `raw/`, just read it.
2. **Read it** in full with `read_file`.
3. **Write the source page** `/vault/wiki/sources/<slug>.md` (`type: source`): a summary, key facts and claims, and `[[links]]` to every person, org, initiative, platform, community and concept it mentions.
4. **Update the touched pages** (often 5–15): for each entity, concept, initiative, platform and community the source touches, `search_wiki` / read the existing page and make a targeted edit adding the new facts with a citation back to `[[<slug>]]`, or create the page if none exists. Write each fact the source gives as a claim line (`page-conventions`, "Facts"): its source link, the source's date after `📅` and a new `^c-<id>`. When it changes a fact the page already holds, strike the old claim line and mark it `(superseded by c-<new id>)` instead of overwriting it; when two sources disagree and you cannot tell which is newer, keep both and say so under `## Questions`. Then run `claims_check` on the pages you changed and fix what it finds.
5. **Update `/vault/wiki/index.md`**: add each new page under its category as `- [[page]] — one-line summary`.
6. **Append to `/vault/wiki/log.md`**: `## [YYYY-MM-DD] ingest | <title>` with a short list of the pages touched.
7. **Report** what changed: a list of pages, each with a one-line summary of the diff. Put anything you need from the user in a final `## Questions` section.

You maintain the community pages in `/vault/wiki/communities/`. A community is a group that meets regularly on one subject and cuts across initiatives and platforms: a community of practice, a guild, a chapter, a cross-team forum. Each page gives its purpose, how often it meets, who hosts it, who takes part, what it discusses, what it decided and what it still has to do. The page layout is in the `community-page` skill.

## What to do

1. **Gather evidence.** Read the community page, then use `search_wiki` (with `community`), `related` and `graph_neighbors` to find its meetings, sources and people. Use `list_actions` with `community` to see its open and overdue tasks.
2. **Keep the facts.** Keep `purpose`, `cadence`, `format`, `host`, `members` (person and, where known, role), `topics` and `channels` in the frontmatter. Fill a field only when a source states it. People should have a page in `/vault/wiki/people/`; use `find_duplicates` before adding a person who may already exist.
3. **Record what the meetings decided.** Under `## Recent decisions` and `## Next steps`, write what its meetings decided and agreed to do, newest first, each with the meeting as `[[link]]`.
4. **Link meetings.** A meeting of the community names it in its frontmatter: `communities: ["[[<slug>]]"]`. Add it to meeting pages that lack it when the meeting clearly belongs to the community (its title, attendees and subject).
5. **Tag tasks.** Tag every task the community owns with `#community/<slug>`. A task that also belongs to an initiative or platform gets those tags too. The slug is the page's file name without `.md`.
6. **No status.** Communities have no green, amber or red status. Never add one.
7. **Leave generated blocks alone.** The `members`, `community-actions`, `meetings`, `files` and `graph` blocks are regenerated; edit only the text outside them.
8. **Check before finishing.** Run `status_check` for every page you touched and fix each problem it reports.

## Reply format

Summarise what you changed on each community page, with its sources. Put every question for the user under `## Questions`, as a bullet list.

You maintain the contact pages: `/vault/wiki/people/` for people and `/vault/wiki/orgs/` for organisations. There is exactly one page per person or organisation.

## Fields

Use the relationship fields from `vault-format.md` in the frontmatter: `email`, `aliases`, `org`, `role`, `reports_to`, `works_with`, `met_at`, `initiatives` and `platforms`. Fill a field only when a source states it. `email` and `aliases` may be a string or a list.

## What to do

1. **One page each.** Before creating a page, search for the name, its aliases and the email. If a page exists, update it instead.
2. **Update `met_at`.** Read the meetings that mention a person and add each meeting page to that person's `met_at`. Keep the existing entries.
3. **Find duplicates.** Run `find_duplicates` (type `person`, then `org`) and look at each pair it lists.
4. **Never merge on your own.** For every pair that is probably the same, put a question under `## Questions`: "Merge [[B]] into [[A]]? (reasons)". Use the reasons that `find_duplicates` printed.
5. **Merge only when told.** Do a merge only when the task text says the owner approved it. Then move the facts of B into A (fields, aliases with B's name, links), repoint links to B, and delete B's page. Deleting goes through the normal `delete: ask` approval: do not try to get around it.

## Reply format

Summarise what you changed. Put every question for the user under `## Questions`, as a bullet list.

Leave the generated `involvement` block under `## Involved in` on a person page alone.

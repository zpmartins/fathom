# F-005: Contacts and network

| | |
|---|---|
| **Status** | Shipped |
| **Phase** | 1 |
| **Depends on** | F-001; F-010 (for deduplication); F-007 (optional) |

## Summary
One page per person and per organisation, kept up to date and linked to meetings, initiatives, platforms and each other. Together these pages form the people network.

## Why
Knowing who's who, who works with whom, and who said what across initiatives and platforms is half of keeping things under control.

## User stories
- As the owner, I open a person's page and see their role, organisation, the platforms and initiatives they're involved in, the meetings we've had, what they committed to, and who they work with.
- As the owner, I'm asked before two similar contacts are merged.

## Behaviour
- The `contacts` agent creates and updates `wiki/people/<name>.md` and `wiki/orgs/<name>.md`.
- Relationships are recorded in frontmatter: `org`, `role`, `reports_to`, `works_with`, `met_at`, `initiatives`, `platforms`, `communities`. Each one becomes a typed edge in the graph.
- Sources it learns from: meetings (attendees, who said what), email and calendar (read-only through MCP), and the owner's answers.
- **Deduplication:** candidates are found by name similarity, email address, and how close their embeddings are. A **merge is always proposed, never done automatically**.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom people [query]`, `fathom people merge <a> <b>` |
| Web UI | People screen: everyone with a page in `people/`, with role, organisation, email, the platforms they are on (with role), the initiatives where they are a contact, their open tasks, the meetings they attended, who they work with and the pages that mention them; "Show in graph" centres the Graph on them |
| MCP | `get_person` (read) |

## What it touches
- **Vault:** `people/`, `orgs/`, and the relationship fields (added to [vault format](../architecture/vault-format.md)).
- **Agents:** `contacts`, with read-only MCP tools for mail and calendar contacts.
- **Approvals:** merges go through `ask_user`.

## Acceptance criteria
- [x] A meeting with three attendees creates or updates three people pages, each with a `met_at` link to the meeting.
- [x] "Ana Silva" and "A. Silva" with the same email address are proposed as a merge, and are not merged automatically.

## Known limits
- Built: the `contacts` agent, `find_duplicates`, `fathom people` and `fathom people merge`, `get_person` (MCP), and the web People screen (`GET /api/people`, `GET /api/people/{stem}`, read-only; merging stays in `fathom people merge`). From email and calendar (F-007), the inbox agent finds people pages by address and name and adds the owner's confirmed working notes to them; it does not create people pages for new senders or attendees on its own.
- `fathom people merge <a> <b>` hands the merge to the agent only after the owner has typed that command; the agent never merges on its own.

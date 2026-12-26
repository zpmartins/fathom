# F-XXX: <Feature name>

| | |
|---|---|
| **Status** | Idea · Draft · Ready · In progress · Shipped · Dropped |
| **Phase** | 1 · 2 · Later |
| **Depends on** | F-… |
| **Decisions** | ADR-… (if any) |

## Summary
One or two sentences: what the user gets.

## Why
The problem it solves, and for whom. Link to the [vision](../product/vision.md) principle it serves.

## User stories
- As the owner, I want … so that …

## Behaviour
What happens, step by step, from the user's point of view. Include edge cases: empty, failure, partial answers.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom …` |
| Web UI | screen / panel |
| MCP | tools / resources exposed (and which group: read / write / agents) |

## What it touches
- **Vault:** new folders, page types, frontmatter fields. Update [vault format](../architecture/vault-format.md) too.
- **Agents:** new or changed agents and their tools.
- **Configuration:** new settings. Update [configuration](../architecture/configuration.md) too.
- **Approvals:** new tools and their default decision. Update [approval policy](../architecture/approval-policy.md) defaults too.

## Acceptance criteria
- [ ] Testable statement …

## Out of scope

## Open questions

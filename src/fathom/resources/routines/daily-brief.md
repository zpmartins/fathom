---
description: Today's calendar, actions due or overdue, and what needs your attention
---
Prepare the owner's daily brief for today. Read only: change nothing in the vault.

1. **Calendar.** Ask the `inbox-calendar` agent for today's calendar events: time, title and attendees (with their `[[people]]` pages). If the calendar cannot be read, say so in one line and go on.
2. **Actions.** List the open action items that are overdue or due today with `list_actions`, overdue first, each with its owner, due date and `^a-` id.
3. **Attention.** Summarise `/vault/wiki/attention.md` in a few bullets (questions and approvals waiting, emails not placed, notes learned). If the page does not exist yet, say "No attention page yet."

Do not check the inbox here: new email is handled by the `inbox` routine.

Reply with three sections, `## Calendar`, `## Actions` and `## Attention`, each `- None.` when empty.

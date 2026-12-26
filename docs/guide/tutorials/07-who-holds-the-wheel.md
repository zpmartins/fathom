# 7. Who holds the wheel

*In which Marina decides what the crew may do alone, what needs her nod, and what is forbidden, and then undoes one of her own mistakes with a single command.*

**You learn:** `fathom approvals list`, `explain` and `tools`, the five answers (a, r, e, A, D), comments, locked rules, `audit.jsonl`, and undoing a session with git.

## The story

A good crew works alone on small things and comes to the captain for big ones. Fathom works the same way, through **one file**, `~/.fathom/approvals.yaml`. Every tool call gets one of three decisions:

```mermaid
flowchart LR
  allow([allow<br/>the crew just does it]) --- ask([ask<br/>the captain nods first]) --- deny([deny<br/>never, the crew is told no])
```

## Step 1: see who may do what

```bash
fathom approvals list
fathom approvals tools
```

`list` shows the rules. `tools` shows every tool each agent can use, with its decision. Here are the defaults for some of them:

| Tool | Decision | Why |
|---|---|---|
| `search_wiki`, `list_actions`, reading mail | allow | reading is harmless |
| `edit_file` in the wiki | allow | git can undo it |
| sending, replying, forwarding mail | **ask** | it leaves the ship |
| creating or changing calendar events | **ask** | other people see it |
| `http_request` GET inside a system's fence | allow | read-only, and limited |
| `http_request` POST, PUT or DELETE | **ask** | it changes something |
| deleting mail | **deny** | never |
| any tool Fathom hasn't seen before | **ask** | when in doubt, ask |

Curious about one tool?

```bash
fathom approvals explain send_reply --source mcp:mail
```

It tells you what would happen to that call: which rule matches, and why. Add `--agent` or `--args` to try a more exact case.

## Step 2: the five answers

When a call needs you, Fathom stops and shows it:

```
Approval needed
  tool:   create_event
  args:   {"title": "Galley trial run", "start": "2026-12-18T09:00", "attendees": ["barnaby@harbourline.example"]}
  agent:  inbox-calendar
  rule:   mcp:calendar *create* -> ask
  reason: changes to the calendar
[a]pprove [r]eject [e]dit [A]lways allow [D]always deny
```

| Key | Means | When to use it |
|---|---|---|
| `a` | approve once | the usual yes |
| `r` | reject once | no. Your comment tells the agent why |
| `e` | edit, then approve | right idea, wrong details: retype the args as JSON |
| `A` | always allow | "stop asking me about this", which saves a rule |
| `D` | always deny | "never do this again", which saves a rule |

After each answer comes `Comment (optional):`. Use it, because the agent reads it:

- `a`, then "approve, but put Isla in too": the agent adds Isla now.
- `r`, then "not before the tide check": the agent is told why, and can propose a note so it remembers.

Marina presses `e` and moves the trial run to 10:00, because 09:00 is when the fish arrives:

```
> e
replacement args (JSON object): {"title": "Galley trial run", "start": "2026-12-18T10:00", "attendees": ["barnaby@harbourline.example"]}
Comment (optional): fish arrives at 9
```

## Step 3: rules nobody can loosen

Some rules are **locked**. No `approvals.yaml`, saved "always allow" or clever agent can weaken them:

```mermaid
flowchart TD
  w[An agent wants to write a file] --> r{Under raw/ or<br/>Fathom's own files?}
  r -->|yes| d[deny, always:<br/>the ship's log is never rewritten]
  r -->|no| s{Under wiki/systems/?}
  s -->|yes| a[at least ask, always:<br/>these pages decide where keys are sent]
  s -->|no| n[the normal rules apply]
```

Why the second one? A system page says which host gets a system's key. If an email could trick an agent into writing one, a secret could sail away. So every agent change to a system page asks you, even after you answered `A` once.

Paths are normalised before the check, so `wiki/Systems/x.md`, `wiki//systems/x.md` and `wiki/people/../systems/x.md` are all caught.

## Step 4: the logbook of decisions

Every decision lands in `~/.fathom/audit.jsonl`: the tool, the agent, where the tool came from (`builtin`, `custom`, `mcp:mail`, `system:tide-api`), the rule that matched, your answer and your comment. Arguments with secret-looking names, such as a token or password field, are masked.

## Step 5: man overboard, undo a session

Every session ends with exactly **one git commit** in your vault. So if a session did something you don't like, undo all of it at once:

```bash
cd ~/Knowledge
git log --oneline -5
git revert <commit>
```

`git revert` adds a new commit that reverses the old one, so nothing is lost and the history stays honest. Your own hand edits are committed separately, as "owner edits", before an agent session starts. A revert of an agent's session never takes your writing with it.

## Behind the scenes

```mermaid
sequenceDiagram
  participant Agent as inbox-calendar
  participant MW as Approval middleware
  actor Marina
  participant Cal as calendar server
  participant Log as audit.jsonl
  Agent->>MW: create_event(... 09:00 ...)
  MW->>MW: rule: mcp:calendar *create* -> ask
  MW->>Marina: Approval needed
  Marina-->>MW: e (10:00) + "fish arrives at 9"
  MW->>Cal: create_event(... 10:00 ...)
  MW->>Log: ask -> edit, comment "fish arrives at 9"
  MW-->>Agent: done, with Marina's comment
```

## Try it yourself

1. Run `fathom approvals tools` and find one tool you'd rather was `ask`.
2. Next time it asks, answer `D`. Then run `fathom approvals list` and find the rule it saved.
3. Find yesterday's session in `git log` in your vault, and read its diff with `git show`.

Next: put it all together in [a working day aboard](a-working-day.md).

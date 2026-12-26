# Vision

## The problem

A knowledge worker running several initiatives across several platforms at once has their knowledge spread across meeting notes, email, calendar, contacts and corporate systems. Nothing connects these. Action items get lost. Initiative and platform status lives in someone's head. Preparing for a meeting means digging through all of it again.

## The idea

There is one knowledge base, owned by the user, that **AI agents keep organised continuously**. It follows Andrej Karpathy's [LLM Wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f) pattern:

- **Raw sources** (meeting captures, emails, documents, query results) are stored and never changed.
- A **wiki** of linked markdown pages (people, initiatives, platforms, meetings, topics) is written and kept current by agents. The knowledge is compiled once, not looked up again on every question.
- A **schema** (`AGENTS.md`) holds the conventions. The user and the agents refine it together.

Specialised agents each handle one kind of work. New agents can be added at any time.

## Who it is for

The primary user works on several initiatives and platforms at once. They attend many meetings, work in corporate systems, and want to stay on top of everything without doing the clerical work themselves.

## Principles (every feature must respect these)

1. **The user owns the data.** It lives in local files under git. Markdown is the source of truth, and every index or cache can be rebuilt from it.
2. **Human in control.** Every tool call is allowed, needs approval, or is denied, according to a policy the user writes. Unknown tools need approval.
3. **Readable by humans.** The wiki has to be pleasant to read and browse, for example in Obsidian. Noise readable only by machines is a failure.
4. **Sources are immutable.** Every fact can be traced back to a raw source that has not been changed.
5. **Extensible by addition.** New agents and features are added as new parts, without rewriting the core.
6. **Provider-neutral.** Any LLM, embedding model or MCP server can be swapped in through configuration.
7. **Ask, don't guess.** When information is incomplete (who said what, who owns an action), the agents ask the user.

## Anti-goals (a failure even if it "works")

- An agent changes or deletes raw sources.
- Something is sent, scheduled or written to an external system without the approval the policy requires.
- Secrets end up in the wiki, the logs or git.
- Adding an agent requires changing core code.

## Out of scope (for now)

- Hosted, multi-user or mobile versions.
- Recording meeting audio (planned for later; see [F-003](../features/F-003-live-meeting-capture.md)).

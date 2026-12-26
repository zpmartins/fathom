# F-034: Dummy mode

| | |
|---|---|
| **Status** | Shipped |
| **Phase** | 4 (real use) |
| **Depends on** | F-011, F-013, F-015, F-033 |
| **Decisions** | None |

## Summary
`--dummy` (or `FATHOM_DUMMY=1`) runs Fathom with no model and no MCP server: no key, no model profile and no `mcp.json` entry is needed. Every screen, routine, approval and vault tool works; the replies are placeholders. A chat line `call <tool> {"arg": "value"}` makes the placeholder model call that tool, so the approval flow and the tool's real answer can be tried without a model.

## Why
A first run can stop at a refused API key or a search model server that is not running ([F-033](F-033-setup-check.md)). Dummy mode starts the application before any model or MCP server is configured, to look around, try the screens and check the plumbing. `fathom demo` already has a scripted model, but only inside its fictional vault; dummy mode works on the owner's own vault and config.

## User stories
- As the owner, I want to start `fathom serve` before I have a working key, so that I can use the web UI and my vault.
- As the owner, I want to trigger a tool and see its approval without a model, so that I can check my approval rules.
- As the owner, I want it to be obvious that I am in dummy mode, so that I never mistake a placeholder for an answer.

## Behaviour

```mermaid
flowchart LR
  A["fathom serve --dummy<br/>or FATHOM_DUMMY=1"] --> B{"chat message"}
  B -- "plain text" --> C["placeholder reply<br/>listing the tools"]
  B -- "call tool {json}" --> D["tool call"] --> E{"approval rules"}
  E -- "run / you approve" --> F["the tool runs for real"] --> G["placeholder reply<br/>quoting its answer"]
  E -- "blocked / you reject" --> G
```

- **Turn it on:** `fathom --dummy <command>` (for example `fathom --dummy ask "hi"`), `fathom serve --dummy`, or `FATHOM_DUMMY=1` in the environment (`1`, `true`, `yes`, `on`).
- **Model:** every chat model becomes a placeholder model that never calls out. A plain message gets a reply that says so and lists the tools the agent has. A line `call <tool> {json}` (the JSON object is optional) becomes a call to that tool if the agent has it; bad JSON or an unknown tool gets a reply saying so. After the tool answers, the reply quotes the answer. Placeholder turns are not metered.
- **Search:** embeddings come from an offline word-hash model, so indexing and search work without a server. The search index notices the different model and rebuilds with it; the next real run rebuilds it with the real model again.
- **Config:** no model profile is needed; `config.yaml` model checks are skipped.
- **MCP servers:** none is started; their tools are absent.
- **Capture from email** ([F-037](F-037-mail-capture.md)) reads a **dummy mailbox** (`dummy-mailbox.json` in the Fathom home) instead of a mail server. `fathom capture-mail send "[fathom] …" [--from …]` (or **Send test mail** in Settings → Integrations → Capture from email) puts a test mail in it; `fathom --dummy capture-mail` captures it, and a mail from someone not on the safe senders list is skipped, as for real. The default sender, `you@dummy.example`, is always trusted in dummy mode, so it works before any safe sender is set; it is never trusted for real mail.
- **Web UI:** a banner under the header says dummy mode is on and how to try a tool (`/api/health` returns `"dummy": true`).
- **Setup check:** `fathom doctor` and Settings → Setup check show a **Dummy mode** note, skip the model checks and `--connect`, and say "Ready to try in dummy mode". `fathom first-run` refuses to start in dummy mode, because its steps need a real model.

## Out of scope
- Scripted or recorded answers (see the review's "record and replay" step).
- Faking MCP servers: their tools are simply absent.

## Tests
`tests/test_dummy.py` (switch parsing, placeholder reply, `call` to tool call to answer, bad JSON, embeddings, config without models, MCP servers not started, CLI `--dummy ask`, doctor and first-run, `/api/health`); `web/src/test/doctor.test.tsx` (dummy verdict).

![Chat in dummy mode](../guide/images/dummy-mode/1-chat-dummy.png)

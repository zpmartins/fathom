# The setup check and your first real run

Two commands take you from "installed" to "known to work":

1. **`fathom doctor`** checks that everything a real run needs is in place, and tells you how to fix what is not. No model is called.
2. **`fathom first-run`** then runs the live checks with you, one step at a time, asking before each.

```mermaid
flowchart LR
  a["fathom doctor<br/>(or Settings → Setup check)"] -->|"✗ lines?"| fix["do the → fix<br/>on each line"] --> a
  a -->|"no ✗"| b["fathom doctor --connect<br/>key, model id, MCP servers<br/>(no tokens)"]
  b -->|"no ✗"| c["fathom first-run<br/>one step at a time"]
  c --> d["fathom first-run --list<br/>share the results"]
```

## 1. Check the setup

```bash
uv run fathom doctor
```

You see the checks in four groups, each line marked ✓ ok, ! warning, ✗ fix this, or · note. Under every line that needs something, an arrow gives the fix:

```
Models
 ✗ Model main: no model chosen yet (used by default model)
     → uv run fathom setup (or Settings → Keys & models → Set up a model): any OpenAI-compatible server, Anthropic, OpenAI or a local model
 ! Monthly budget: no monthly cap: a runaway routine could spend without limit
     → Settings → Usage → Monthly budget (and a price for each model)

Not ready: fix the ✗ lines first. 11 ok, 1 warning, 1 failed
```

Each fix is spelt the way you run Fathom: `uv run fathom ...` from your clone, or `fathom ...` when the command is installed on your PATH. The same check is in the web UI: **Settings → Setup check**.

![Settings → Setup check: a red "Not ready" banner, then the Setup group all green and the Models group with the model still to choose and its fix](images/setup-check/1-setup-check.png)

A ✗ means a real run would stop there. A ! means it would run, but not as you want (for example, with no spending cap). A · is only for your information.

## 2. Check that your key and servers answer

```bash
uv run fathom doctor --connect
```

or **Check connections too** in Settings → Setup check. This adds a **Connections** group:

- Anthropic and OpenAI: Fathom asks the provider about your model (`GET /v1/models/<id>`). A refused key or an unknown model id shows as ✗. **No tokens are spent.**
- Any OpenAI-compatible server, a local one such as Ollama included: Fathom asks for its list of models and checks yours is there. If the search model's server is not running, that line is a warning, not a stop: search works by words until you start it (`ollama serve`, then `ollama pull nomic-embed-text`).

When a key is refused, the line says what the provider answered (for example `401 invalid x-api-key`) and where the key came from: `~/.fathom/.env`, or your shell. A key in `.env` wins; one only in your shell (an old `export OPENAI_API_KEY=...` in `~/.zshrc`, for example) is used when `.env` has none. Fix it with the `fathom secret set` line it prints, and remove the old one from your shell.
- Each MCP server is started and its tools are listed and recorded, as **Test** does in Settings → MCP servers. Those servers sign in to their services.

## 3. Your first real runs

```bash
uv run fathom first-run
```

Each step shows four lines, then asks:

```
3. First question
   Proves: a real model answers through Fathom, reading your wiki with its tools
   Runs: uv run fathom ask 'In three sentences, what is in my wiki, and what changed last?'
   Costs: one short model turn (a few cents)
   Look for: an answer that names real pages from your vault; no error
   Run it? [y]es, [s]kip, [q]uit:
```

| Answer | What happens |
|---|---|
| `y` | The step runs in this terminal (approval prompts work as usual). Then: **Did it look right?** and an optional note. |
| `s` | Skipped; it is offered again next time. |
| `q` | Stops here. Run `fathom first-run` again later to go on. |

The steps: the setup check, the connections, a first question, the daily brief, the inbox (only with a mail integration), the [live checks](../process/live-checks.md) on a made-up vault (only from your clone of the repository), the browser control server (only with npx) and the Docker image (only with docker). A step that passed is not offered again (`--again` offers it). If the setup or connection check fails, it stops so you can fix it first.

## 4. Share the results

```bash
uv run fathom first-run --list
```

```
 1. Setup check: ✓ passed (2026-12-18T09:02:11)
 2. Keys and servers answer: ✓ passed (2026-12-18T09:03:40)
 3. First question: ✗ looked wrong (2026-12-18T09:05:02)
    named no pages
 4. Daily brief routine: ○ not run
```

Paste it to Claude to get the docs updated and what failed fixed. The results are kept in `~/.fathom/first-run.json`; `fathom first-run --reset` forgets them.

More detail: [F-033](../features/F-033-setup-check.md).

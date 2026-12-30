# F-033: Setup check and guided first run

| | |
|---|---|
| **Status** | Shipped (live check open: the owner runs `fathom first-run`) |
| **Phase** | 4 (real use) |
| **Depends on** | F-014, F-015, F-011, F-013 |
| **Decisions** | None |

## Summary
`fathom doctor` (and Settings → **Setup check**) says, without a model turn, whether everything a real run needs is in place, and gives the fix for each problem in one line. `fathom first-run` then walks the owner through the live checks one step at a time, asking before each, and keeps the results.

## Why
Every Fathom test runs offline against a scripted model. Until this feature nothing had run against a real model, a real MCP server or a built Docker image, so the first real run would surface problems in many features at once. The setup check finds the problems that need no model (a missing key, a model id the provider does not know, an MCP server whose command is not installed) before the owner spends a turn on them, and the guided first run turns the roadmap's list of owner live checks into something the owner can run in one sitting.

## User stories
- As the owner, I want one command that tells me what is missing before I try a real run, so that the first run works.
- As the owner, I want to know my API key and model id are accepted without spending tokens.
- As the owner, I want the live checks in order, each saying what it proves and costs, and to run only the ones I choose, so that I stay in control of cost and of what touches my accounts.
- As the owner, I want my results kept, so that I can stop, pick up later and share what failed.

## Behaviour

### The checks (`fathom doctor`)
Each check gives **ok**, **warning**, **fix this** or **note**, a line of detail and, when something is wrong, the fix. A failed check means a real run would stop there; a warning means it would run, but not as intended. `fathom doctor` exits 1 when a check fails.

| Group | Checks |
|---|---|
| Setup | Python 3.11 or newer; git on the PATH; the Fathom home exists and only you can read it; `config.yaml` and `mcp.json` are valid; the vault is a git repository with `wiki/`; `approvals.yaml` loads; every agent loads |
| Models | each chat profile a run uses (the default model and each agent's own) exists, has a model chosen (if not, the fix is `fathom setup`), is a chat profile, has its provider's package installed and its key set (a local OpenAI-compatible server needs none); profiles nobody uses are listed as a note; the search embeddings profile (its fix is `fathom setup --search`); a monthly budget is set and every model in use has a price; whether one request has a token limit (a note) |
| Tools | each MCP server: its secrets are set, its command is on the PATH, its tools have been recorded (a server never started asks for every tool); each integration plugin that is on has its secrets |
| Running | the web app is built; the web address is not open to the network (the Docker image is exempt); routines named in `config.yaml` exist, and which run on a timer, in which time zone; `sqlite-vec` loads |

If the home or `config.yaml` is broken, the check stops there: the other checks would only repeat the same problem.

**Check connections too** (`fathom doctor --connect`) adds a **Connections** group. No model turn is started and no tokens are spent:
- For each Anthropic or OpenAI profile in use: `GET /v1/models/<model id>` with the key. A 401 or 403 means the key is refused; a 404 means the provider has no such model.
- For each OpenAI-compatible profile (Ollama, for example): `GET <base_url>/models`, and whether the model is in the list.
- Anthropic profiles with a custom base URL, and other providers, are not probed: the first turn tells.
- A refused key shows the provider's status and message (the key masked) and where the key came from (`~/.fathom/.env` or the shell's environment); the search embeddings profile failing is a warning, since search falls back to words.
- Each MCP server is started and its tools listed and recorded, as Settings → MCP servers → **Test** does.

URLs are shown without a query string, fragment or user part, and secret values never appear in a check. Fixes and first-run hints spell the command as it is typed here: `fathom ...` when it is on the PATH, else `uv run fathom ...`.

### The guided first run (`fathom first-run`)
When no model is chosen yet, it first offers `fathom setup` ([F-014](F-014-configuration.md)). The steps, in order:

| # | Step | Runs | Model turn |
|---|---|---|---|
| 1 | Setup check | `fathom doctor` | no |
| 2 | Keys and servers answer | `fathom doctor --connect` | no |
| 3 | First question | `fathom ask "..."` | yes, one short turn |
| 4 | Daily brief routine | `fathom run daily-brief` | yes |
| 5 | Inbox routine (only with a mail integration) | `fathom run inbox` | yes |
| 6 | Live checks on a made-up vault (only from a clone) | `uv run python tests/live` ([live checks](../process/live-checks.md)) | yes |
| 7 | Browser control server (only with npx, from a clone) | `FATHOM_LIVE=1 uv run pytest -m llm -q` | no |
| 8 | Docker image (only with docker, from a clone) | `docker compose build` | no |

For each step it shows what a pass proves, the command, what it may cost and what to look for, then asks **Run it? [y]es, [s]kip, [q]uit**. A step runs as an ordinary command in the same terminal, so approval prompts work as usual. After a step that succeeds it asks **Did it look right?** and for an optional note; after one that fails, for a note. If the setup check or the connection check fails, it stops: the later steps would fail for the same reason.

Answers go to `<home>/first-run.json`. A step that passed is not offered again (`--again` offers it), so the owner can stop and pick up later. A step that cannot run here (no mail integration, not in a clone, no docker) is recorded as skipped with the reason. `fathom first-run --list` prints the steps and their results, ready to share; `--step <id>` runs one step; `--reset` forgets every result.

```mermaid
flowchart TD
  start(["fathom first-run"]) --> next{"next step"}
  next -->|already passed| next
  next -->|cannot run here| skip["recorded: skipped, with the reason"] --> next
  next --> show["shows: proves · runs · costs · look for"]
  show --> ask{"Run it?"}
  ask -->|s| skipped["recorded: skipped"] --> next
  ask -->|q| report
  ask -->|y| run["runs the command<br/>in this terminal"]
  run --> ok{"exit 0?"}
  ok -->|no| failed["recorded: failed + note"]
  failed -->|setup or connection step| report
  failed --> next
  ok -->|yes| right{"Did it look right?"}
  right --> rec["recorded: passed or looked wrong + note"] --> next
  next -->|no more steps| report(["results, and fathom first-run --list to share"])
```

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom doctor [--connect] [--json]`; `fathom first-run [--list] [--step ID] [--again] [--reset]` |
| Web UI | Settings → **Setup check**: the checks by group, **Check again** and **Check connections too** |
| API | `GET /api/doctor[?connect=true]` (bearer token; the JSON is redacted like every response) |
| MCP | none |

## What it touches
- **Vault:** nothing.
- **Agents:** none. The settings guard keeps agents away from `/api/doctor` like any other Fathom web route.
- **Configuration:** nothing new to set. `<home>/first-run.json` holds the first-run results ([configuration](../architecture/configuration.md)).
- **Approvals:** no new tools.
- **CI:** a new *Docker image builds* job builds the image, runs `fathom --version` and `fathom doctor` inside it, and checks the web app and `tzdata` are there.

## Acceptance criteria
- [x] `fathom doctor` reports a missing home, a broken config, an uninitialised vault, a missing key, an unknown agent model, a chat profile used for embeddings, no budget or no prices, an MCP command not on the PATH or a secret not set, a plugin secret not set, an unknown routine and an open web address, each with its fix; it exits 1 when a check fails.
- [x] Without `--connect`, nothing leaves the computer.
- [x] `--connect` sends only `GET` requests to the providers (no tokens), reports a refused key and an unknown model, a local server that is down or lacks the model, and starts each MCP server.
- [x] No secret value appears in a check; URLs lose their query and user part.
- [x] Settings → Setup check shows the same checks and checks connections only when asked.
- [x] `fathom first-run` asks before each step, records each outcome and note, stops when the setup or connection check fails, skips steps that cannot run here, and never runs a step the owner did not answer `y` to.
- [x] CI builds the Docker image.
- [ ] The owner runs `fathom first-run` with real keys and accounts (live check).

## Out of scope
- Recording real model and MCP exchanges to replay them in CI.
- Fixing problems automatically: the check says what to do; the owner does it.

## Open questions
- Whether recorded real exchanges, once that step is built, may be committed to the repository after the owner's review.

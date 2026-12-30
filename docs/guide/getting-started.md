# Getting started

This page takes you from nothing to your first answer. It takes about ten minutes.

## What you need

- Python 3.11 or newer
- [uv](https://docs.astral.sh/uv/)
- git
- [Node.js](https://nodejs.org/) 22, to build the web app
- A chat model: any OpenAI-compatible server (its address, a key and a model name), an Anthropic or OpenAI API key, or a model on your computer, such as with Ollama.

## Install

```bash
git clone https://github.com/zpmartins/fathom.git && cd fathom
uv sync                                 # install Fathom
(cd web && npm ci && npm run build)     # build the web app, once per version
```

You then run it from this folder as `uv run fathom ...`.

## Run it in Docker

Instead of `uv`, you can run Fathom from one Docker image. The image holds no data. Your vault and the Fathom home stay on your computer and are mounted into the container.

From the Fathom code folder, build the image:

```bash
docker compose build
```

Create the two folders first, or Docker creates them owned by root:

```bash
mkdir -p ~/Knowledge ~/.fathom
```

By default the vault is `~/Knowledge` and the Fathom home is `~/.fathom`. To use other folders, set `FATHOM_VAULT_DIR` and `FATHOM_HOME_DIR` before you run `docker compose`. If your user id is not 1000, also set `FATHOM_UID` and `FATHOM_GID`, so that files in the vault belong to you.

To type `fathom ...` as usual, add an alias (replace `<repo>` with the path to the Fathom code folder):

```bash
alias fathom='docker compose -f <repo>/compose.yaml run --rm fathom'
```

Then `fathom init`, `fathom ask "..."` and `fathom chat` work as in the rest of this guide. Inside the container the vault is `/vault` and the Fathom home is `/fathom-home`; you do not need to change `vault:` in `config.yaml`.

Things to know:

- Secrets still live in `.env` in the Fathom home, on your computer. The image never contains them.
- A model server on your computer, such as Ollama, is reached at `http://host.docker.internal:11434`. Use that address in `base_url:` instead of `localhost`.
- The image bundles no MCP servers. Under Docker, reach an MCP server over the network (streamable HTTP in `mcp.json`), or extend the image with your own.
- `docker compose up -d` runs `fathom serve`, which runs your scheduled routines in the background (see [daily use](daily-use.md#run-a-routine)) and the web UI on `http://127.0.0.1:8765` (see [the web UI](#the-web-ui)); `docker compose logs fathom` shows its address; the logs never hold the token, so open the address and paste the token from `web_token` in your Fathom home (`~/.fathom/web_token` by default). For one-off commands, use the alias above. Check on it with `docker compose logs -f`, or read `routines.log` in the Fathom home.
- Schedules use the container's clock, which is UTC. To use your own time zone, add `environment: ["TZ=Europe/Lisbon"]` (with your zone) to the service in `compose.yaml`.
- `docker compose stop` lets a running routine finish first (up to 5 minutes), so the vault is never left half-written.

The decision is recorded in [ADR-0012](../decisions/0012-docker-deployment.md).

## Create your vault

```bash
uv run fathom init --vault ~/Knowledge
```

This does two things:

- It writes `~/.fathom/config.yaml`.
- It creates the vault, a normal folder that is also a git repository.

You will see: `Vault ready at /Users/you/Knowledge`.

## Set up a chat model

```bash
uv run fathom setup
```

Fathom asks where your model runs, its address and its key, shows the models the server offers and saves the one you pick. The key is not shown. It is saved in `~/.fathom/.env`, outside the vault, so it never goes into git. The same wizard is in the web UI: Settings → Keys & models → **Set up a model**. [Choose your model](choose-a-model.md) says what to answer for a company gateway, Azure OpenAI, Anthropic, OpenAI, Ollama and others.

To add more models, use the web UI's Settings → Keys & models → **Add model**, or edit the `models:` section of `~/.fathom/config.yaml`. There you also choose the **default model**. Each agent can use its own model: Settings → Agents → **Model**, or `fathom agents model <agent> <profile>` (see [choosing a model for each agent](../architecture/configuration.md#choosing-a-model-for-each-agent)). After editing the file, check it:

```bash
uv run fathom config check
uv run fathom config show
```

`config show` prints each secret as "set" or "not set". It never prints the value.

## Try it before a model is set up

You can start Fathom before you have a working key or any MCP server, in dummy mode:

```bash
uv run fathom serve --dummy
```

No model is called and no MCP server is started. Every screen works on your own vault, and a banner says dummy mode is on. Chat replies are placeholders; to try a tool and its approval, send a line such as `call ls {"path": "/vault/wiki"}`. `uv run fathom --dummy ask "hi"` does the same on the command line, and `FATHOM_DUMMY=1` turns it on for any command. See [F-034](../features/F-034-dummy-mode.md).

![Chat in dummy mode](images/dummy-mode/1-chat-dummy.png)

## Check your setup

Before the first real run, ask Fathom whether everything is in place:

```bash
uv run fathom doctor
```

It checks the vault, each model you use and its key, the search model, your monthly budget, each MCP server and the web build, and prints the fix for anything wrong. No model is called. Add `--connect` to also ask your model provider whether the key works and the model exists (this spends no tokens) and to start each MCP server. The same check is in the web UI under Settings → **Setup check**.

Then let Fathom walk you through the first real runs, one step at a time:

```bash
uv run fathom first-run
```

Each step says what it proves, what it runs and what it may cost, and runs only if you answer `y`. Your answers are kept, so you can stop and pick up later, and `uv run fathom first-run --list` shows them. See [the setup check, in pictures](setup-check.md).

## Set up search (optional)

Fathom searches by meaning and by keyword. Meaning needs an embedding model. The default config points at a local Ollama server with `nomic-embed-text`. Start Ollama and pull that model, and search works by meaning. To use another model, on your computer or on a server, whatever your chat model is:

```bash
uv run fathom setup --search
```

or Settings → Keys & models → **Search model**. See [the search model](choose-a-model.md#the-search-model).

If you do not set this up, nothing breaks. Search falls back to keywords only, and says so in one line:

```
(keyword search: index is empty (run fathom reindex); keyword search used)
```

To turn meaning search off on purpose, run `uv run fathom setup --search --server off`. To rebuild the search index at any time:

```bash
uv run fathom reindex
```

## Your first ingest

Put a note or document in any folder, then:

```bash
uv run fathom ingest ~/Documents/atlas-kickoff.md
```

Fathom copies the file into `raw/docs/` in the vault. The librarian agent then reads it, writes a summary page, and updates the pages it touches. The raw copy is never changed again.

## Your first question

```bash
uv run fathom ask "What do we know about Atlas?"
```

The answer cites the wiki pages it came from. For a back-and-forth conversation, use `uv run fathom chat`.

## The web UI

```bash
uv run fathom serve
```

prints `Web UI: http://127.0.0.1:8765/#token=…` in a terminal (elsewhere, such as in logs, only the address: paste the token from `web_token` on the page). Open that address: the browser keeps the token, so afterwards `http://127.0.0.1:8765` is enough. From there you can search (Ctrl+K or ⌘K), chat (you see each step and the reply as Fathom works, and **Stop** ends a turn after its current step), capture meetings, tick off tasks, answer what is waiting for you (also what a scheduled routine is waiting on), read and edit wiki pages (each save is an `owner edit` commit), look at people and the graph, follow progress on the dashboards, see what changed this week and undo a change (History), import a notes archive, and change settings and secrets. Labels follow the naming style you pick in Settings → Appearance (plain, formal, nautical, Galaxy, Epic quest or Pirates), where you can also pick a colour theme (Ocean, Forest, Sunset, Twilight, Graphite, Starfield, Old map or Black flag); the sun/moon switch in the top bar flips between light and dark. The server listens on your computer only; the token is in `web_token` in the Fathom home, and deleting that file makes a new one on the next start. `fathom serve --no-web` runs the routines without it.

If the page says the web app is not built, build it as in [Install](#install) (Docker does this for you).

### Keep it running

`fathom serve` stops when you close its terminal. To have it start at every login and come back after a crash:

```bash
uv run fathom service install      # macOS: a launchd agent; Linux: a systemd user service
uv run fathom service status       # is it running?
uv run fathom service logs         # its output
```

Stop a `fathom serve` you started yourself first: both use the same port. After changing `config.yaml` or pulling a new version, run `uv run fathom service restart`. `uv run fathom service uninstall` removes it. Keys stay in `.env` in the Fathom home, never in the service file. See [F-035](../features/F-035-login-service.md).

### Only on this computer

Fathom answers only the computer it runs on: open it there, at `http://127.0.0.1:8765`. A request from another device, or for another address name, gets "Fathom answers only the computer it runs on", even with the token, and `web.host` must stay `127.0.0.1` ([ADR-0017](../decisions/0017-local-only-web-server.md)). To capture from your phone, mail yourself: see [capture from email](daily-use.md#from-your-phone-by-email).

## Where the files live

There are two folders. Keep them apart in your mind.

| Folder | What is in it | Default |
|---|---|---|
| The vault | Your knowledge: `raw/`, `wiki/`, `graph/`. A git repository. | The path you gave to `init` |
| The Fathom home | Settings: `config.yaml`, `.env` (secrets), your own agents. | `~/.fathom/` |

To use a different home, set `FATHOM_HOME` before you run Fathom:

```bash
FATHOM_HOME=~/work-fathom uv run fathom config show
```

You can open the vault in Obsidian or any editor. See [how it fits together](how-it-fits-together.md) for what is inside.

Next: [daily use](daily-use.md).

# Choose your model

Fathom needs a chat model to answer. It works with **any server that speaks the OpenAI API**, with **Anthropic (Claude)** and **OpenAI** directly, and with models that run **on your own computer**. A new Fathom has none chosen: until you choose one, every screen works, but chat and routines answer "no chat model is set up yet".

```mermaid
flowchart LR
  s["fathom setup<br/>(or Settings → Keys & models →<br/>Set up a model)"] --> w["1. Where does<br/>your model run?"]
  w --> k["2. Its address<br/>and key"]
  k --> l["Fathom asks the server<br/>which models it has<br/>(no tokens)"]
  l --> m["3. Pick a model"]
  m --> d["fathom doctor --connect"]
```

## The wizard

**In the web UI.** Press the **Set up a model** button in the bar at the top (it shows while no model can answer), or Settings → **Keys & models**. Pick where the model runs, give its address and key, press **Check and list its models**, pick one, and press **Save and use it**.

![Settings → Keys & models: the wizard with "Any OpenAI-compatible server" picked, the address and key filled in, and the server's four models to choose from](images/model-setup/1-wizard.png)

**In the terminal.** The same questions:

```bash
uv run fathom setup
```

```
Where does your model run?
  1. Any OpenAI-compatible server
  2. Ollama, on this computer
  3. LM Studio, on this computer
  4. OpenAI
  5. Anthropic (Claude)
  6. OpenRouter
Number [1]: 1
Server address (it usually ends in /v1): https://llm.example.com/v1
API key (hidden; Enter if it needs none):
Asking the server for its models (no tokens are spent)…
  llm.example.com answered: 4 models.
  1. coder-large
  2. general-large
  …
Model (number or name): 2

Saved: the default model (main) is general-large at https://llm.example.com/v1.
```

Your key goes to `~/.fathom/.env` (only you can read it), never to `config.yaml` or the vault, and is not shown again. The wizard never sends a stored key to a new address: when you change the address, give the key for the new one.

`fathom init` and `fathom first-run` offer the wizard when no model is set up. Run `fathom setup` again whenever you want to change the model; a running `fathom serve` takes up a first model at the next message, and needs `fathom service restart` (or a stop and start) after a later change made in the terminal.

## What to answer

| Your model | Pick | Address | Key | Model name |
|---|---|---|---|---|
| A company gateway, LiteLLM, vLLM | Any OpenAI-compatible server | From whoever runs it; usually ends in `/v1` | From whoever runs it (some need none) | As the server lists it |
| Azure OpenAI | Any OpenAI-compatible server | `https://<your-resource>.openai.azure.com/openai/v1` | A key of the Azure resource | Your **deployment** name, not the model's |
| Google Gemini | Any OpenAI-compatible server | `https://generativelanguage.googleapis.com/v1beta/openai` | A Gemini API key | As in Google's model list |
| Another hosted service | Any OpenAI-compatible server | Its "OpenAI-compatible base URL", from its documentation | An API key from its website | As in its documentation |
| OpenRouter | OpenRouter | Filled in | [openrouter.ai/keys](https://openrouter.ai/keys) | `provider/model` |
| OpenAI | OpenAI | Not asked | [platform.openai.com/api-keys](https://platform.openai.com/api-keys) | Pick from the list |
| Claude | Anthropic (Claude) | Not asked | See below | Pick from the list |
| Ollama | Ollama, on this computer | Filled in | None | A model you pulled, such as `qwen3:32b` |
| LM Studio | LM Studio, on this computer | Filled in | None | The model you loaded |

Pick a model that can **call tools** (also named function calling): Fathom's agents read and write your wiki that way. Small local models often cannot, or do it badly.

If the server cannot list its models (some gateways, and Azure lists more than your deployments), type the name yourself.

### Anthropic (Claude)

1. Sign in to the [Claude Console](https://platform.claude.com/) and add credit under Billing. A Claude Pro or Max subscription does not include API use.
2. Create a key under [API keys](https://platform.claude.com/settings/keys) and copy it: it is shown once.
3. Run `uv run fathom setup`, choose **Anthropic (Claude)** and paste the key.
4. Pick a model from the list.

The key is stored as `ANTHROPIC_API_KEY`. Nothing in Fathom asks for that key unless you choose Anthropic.

### OpenAI

The same steps with a key from [platform.openai.com](https://platform.openai.com/api-keys). It is stored as `OPENAI_API_KEY`. A ChatGPT subscription does not include API use.

### A model on your own computer

Nothing leaves your computer, and no key is needed. For [Ollama](https://ollama.com/):

```bash
ollama serve            # if it is not running already
ollama pull qwen3:32b   # a model that can call tools; pick a size your computer can hold
uv run fathom setup --server ollama
```

For LM Studio, load a model and start its local server first. When Fathom runs in Docker, use `http://host.docker.internal:11434/v1` instead of `localhost` (choose **Any OpenAI-compatible server**).

## Check it

```bash
uv run fathom doctor --connect
```

This asks the server whether the key works and the model exists, without spending tokens. Then `uv run fathom first-run` walks you through the first real questions.

| You see | Do this |
|---|---|
| `… refused the key (401)` | Paste the key again; check it belongs to this server. |
| `Cannot reach …` | Check the address, that the server is running, and your VPN or proxy. |
| `… has no list of models at …/models` | The address is probably missing its last part: most end in `/v1`. |
| `no model chosen yet` | Run `fathom setup`. |

## More than one model

The wizard sets the **default model**. To add another (a cheap one for simple agents, say), use Settings → Keys & models → **Add model**, or:

```bash
uv run fathom setup --name fast --no-default
uv run fathom agents model librarian fast      # this agent uses it
```

See [choosing a model for each agent](../architecture/configuration.md#choosing-a-model-for-each-agent). To set a monthly cap, give the model its price in Settings → **Usage**: Fathom ships no prices.

## The search model

Fathom's search finds pages by **meaning** as well as by words. Meaning needs a second, much smaller model, an **embedding model**, with its own address, key and name. It is independent of the chat model: chat can run on a server while search runs on your computer, or the other way round, and changing one never changes the other. Without one, search still works, by words only.

**In the web UI.** Settings → Keys & models → **Search model** → **Set up the search model**. Pick where it runs, check the server, pick a model, save. Then press **Build the index now**. **Search with** switches between the embedding models you have added, or to **Words only**.

![Settings → Keys & models → Search model: the wizard with a server's address and key filled in and its two embedding models to choose from](images/model-setup/2-search-model.png)

**In the terminal.**

```bash
uv run fathom setup --search                                               # asks each question
uv run fathom setup --search --server ollama --model nomic-embed-text      # on this computer
uv run fathom setup --search --server compatible --url https://vectors.example.com/v1
uv run fathom setup --search --server off                                  # words only
```

| It runs on | Pick | Before you start |
|---|---|---|
| This computer | Ollama | `ollama pull nomic-embed-text` |
| This computer | LM Studio | Load an embedding model and start the local server |
| Another computer or a gateway | Any OpenAI-compatible server | Its address, a key if it needs one, and the name of an **embedding** model |
| OpenAI | OpenAI | An API key; for example `text-embedding-3-small` |

Anthropic has no embedding models, so it is not offered. Leave the key empty when the server is the one your chat model uses and the same key works for both.

**Local or remote?** To build the index, Fathom sends the search model the text of every page and of the sources you added, then each change and each search. With a local model that text stays on your computer. A remote server receives all of it, and may charge for it; Fathom does not count search calls in Usage or the monthly budget.

**When you change it**, the whole search index has to be built again, because the numbers of two models cannot be compared. That is also so when only the address changes. Build it at once with the button or `uv run fathom reindex`, or let Fathom do it at your next message. Until it is done, search matches words only; your pages are not touched. If the new server does not answer, the old index stays in place, ready if you switch back.

## Without questions

`--server`, `--url` and `--model` answer the questions in advance; only the key is still asked, so that it never stays in your shell's history. Or edit `~/.fathom/config.yaml` yourself, with the key under a name of your choice:

```yaml
models:
  main: {provider: openai-compatible, base_url: "https://llm.example.com/v1", model: general-large, api_key_env: MODEL_API_KEY}
  embedding: {provider: openai-compatible, base_url: "https://vectors.example.com/v1", model: bge-m3, api_key_env: EMBEDDING_MODEL_API_KEY, kind: embedding}

search:
  embedding_profile: embedding   # null: words only
```

```bash
uv run fathom secret set MODEL_API_KEY
uv run fathom config check
```

# Troubleshooting

**Start with `fathom doctor`** (or Settings → **Setup check**). It checks keys, models, the vault, MCP servers and the web build without calling a model, and prints the fix for each problem. `fathom doctor --connect` also asks your model provider whether the key works and the model exists, and starts each MCP server. See [the setup check](setup-check.md).

After a session, Fathom may print lines that start with `!`. They are warnings. Nothing is lost. Each one tells you what to look at. Search adds a note in brackets instead, such as `(keyword search: ...)`. Each entry below shows the line you see.

## No chat model is set up yet

You see:

```
error: no chat model is set up yet: run fathom setup, or open Settings → Keys & models → Set up a model
```

Fathom has no model to answer with. Run `fathom setup`: see [choose your model](choose-a-model.md). A message that asks for `ANTHROPIC_API_KEY` means the config of an older version still names Anthropic; `fathom setup` replaces it with the model you choose.

## The embedding server is down

You see:

```
(keyword search: ... keyword search used)
```

Search still works, but by keywords only. Start your embedding server (for example Ollama), then run `fathom reindex`. `fathom doctor --connect` says whether the server, the key and the model are right; `fathom setup --search` chooses another ([the search model](choose-a-model.md#the-search-model)). To search by keywords on purpose, run `fathom setup --search --server off`.

`index was built with another model` means you changed the search model: run `fathom reindex`, or press **Build the index now** in Settings → Keys & models.

## Malformed block markers

You see:

```
! [[cloud-migration]]: malformed scope block markers; not regenerated
```

A generated block has a missing, doubled or misordered `<!-- name:start -->` or `<!-- name:end -->` line. Fathom skips that block and warns every turn until you fix it.

What to do: open the page. Make sure each block has exactly one start line and one end line, in that order. Delete the broken pair if you like. Fathom adds the block back under its heading on the next session. The [list of blocks](how-it-fits-together.md#what-is-generated-and-what-you-write) says which names exist.

## `actions.md` was edited by hand

You see:

```
! wiki/actions.md was edited by hand; it was regenerated (the edit is in git history)
```

`wiki/actions.md` is generated. Your edit was overwritten. To keep the change, make it at the task's source line, not in `actions.md`. To get your edit back, see [undo with git](#undo-a-change-with-git).

## A status with no citation

You see:

```
! [[cloud-migration]]: status has no cited source
```

Every status must say where it comes from. Add a `[[link]]` to a meeting or source page under `## Status`. For example: "Amber. CRM has not started ([[2026-12-04-steering]])."

Related warnings use the same pattern. They are `status_reason is missing`, `status_date is missing`, `goal is missing` and `missing section: ## ...`. Add the missing item to the page.

## A task tagged with a platform that is not listed

You see:

```
! [[cloud-migration]]: task tagged [[crm]] but crm is not in platforms
```

A task carries `#platform/crm`, but the initiative's `platforms:` list does not include CRM. The task is still shown, in its own row. To fix it, either add CRM to the initiative's `platforms:` list, or correct the tag on the task.

If the tag names a page that does not exist, you get `has no platform page`. Check the spelling, or create the page.

## Two pages share a name

You see:

```
! [[billing]]: pages of two kinds (initiative, platform, community) share the stem billing
```

Page names must be unique across initiatives, platforms and communities. Rename one of the files, and update the links and tags that name it. Fathom also warns when a technology has the same name as a platform.

## Other things you may see

- `invalid phase` means `phase:` is not `planned`, `active` or `closed`.
- `invalid state` means a platform `state:` is not `not-started`, `in-progress` or `closed`.
- `team entry ... has no role` means a team member needs a `role:`.
- `connects_to ... has no platform page` means the linked platform does not exist yet.
- On a community (guild) page: `purpose is missing` and `cadence is missing (how often it meets)` ask for those two fields, `no members or host` means nobody is named yet, and `members entry has no person` means a `{person: ..., role: ...}` entry lost its person. A community has no status, so it is never flagged for one.
- `error: cannot reach the model provider` means the chat model is down or the API key is not set. Run `fathom doctor --connect` to check the key and the model id (no tokens are spent), and `fathom config check` to check the file.

## An MCP server failed

You see:

```
! MCP server 'mail' failed: <reason>
```

The server named in the line could not start or stopped answering. The other servers and agents keep working. A call that hangs ends after `mcp_timeout_s` seconds (60 by default, in `config.yaml`) with an error. Check the server's entry in `~/.fathom/mcp.json`, then run:

```bash
fathom mcp-servers test
```

It starts every configured server and shows a `✗` line for each one that fails, with the reason. `secret NAME is not set` means the server's entry refers to `${NAME}`: set it with `fathom secret set NAME`.

A server that no agent uses is not started in a session, so a broken one does not show up as a warning. `fathom mcp-servers test` still finds it.

## Extra approval prompts after upgrading

If your Fathom home was made before email and corporate systems arrived, your `approvals.yaml` does not have the new default rules. You are then asked before Fathom reads working notes or proposes one, before each `GET` to a corporate API, and before each calendar read. To stop that, copy the new rules from the shipped defaults (see [approval policy](../architecture/approval-policy.md)) into `~/.fathom/approvals.yaml`, or move your file aside so Fathom writes the current defaults, then add your own rules back.

## An email was skipped

You see, after `fathom run inbox`:

```
! inbox: skipped a message with an unusable id
```

The mail server gave an email an id that is not a plain token (it has spaces, a line break or odd characters, is empty, or is longer than 256 characters). Fathom puts each id into its own instructions, so it only accepts ids made of letters, digits and `. _ @ < > + = / : -`. That email was not handled; the others were. The warning comes back on every run for as long as that email is in the inbox, since each run lists the inbox again. Nothing is lost: the email is still in your mailbox. Ask about it in `fathom chat` ("file the email from Ana about the budget"). If it happens often, check what ids your mail server's search or list tool returns (`fathom mcp-servers test` shows its tools); a server that returns a subject or a sentence instead of an id needs a different tool, or a note in `~/.fathom/routines/inbox.md` saying which field is the id.

## A routine is waiting

You see:

```
Routine 'daily-brief' is waiting for approval; answer it in fathom chat.
```

The routine needs your yes (or an answer). Run `fathom chat` and answer it; it continues from where it stopped. Until then, a scheduled run does not start it again. The inbox is different: only the emails that need you wait.

## Undo a change with git

Your vault is a git repository. Every session ends with one commit, and your own edits are committed first as `owner edits`. So nothing is ever lost.

The easiest way is the web UI: open **Activity**, click a change under Vault history to see what it did, file by file, and press **Undo this change**. Fathom makes a new commit that reverses it. Sources saved under `raw/` are kept, and generated pages are rebuilt. If a later change edited the same lines, Fathom refuses and changes nothing: undo that later change first, or edit the page.

From the command line, go to the vault folder and look at the history:

```bash
cd ~/Knowledge
git log --oneline -10
```

To undo the last session and keep a record of it:

```bash
git revert HEAD
```

To see what an edit changed, or to get an old version of one page back:

```bash
git show <commit> -- wiki/actions.md
git checkout <commit>~1 -- wiki/actions.md
```

Commits that end with `(paused)` or `(incomplete)` mean the session stopped early. The work up to that point is saved.

## Docker

- **Fathom cannot reach Ollama.** Inside the container `localhost` is the container. Use `http://host.docker.internal:11434` in `base_url:`.
- **Files in the vault belong to the wrong user.** Set `FATHOM_UID` and `FATHOM_GID` to your own ids (`id -u`, `id -g`) before you run `docker compose`.
- **git says "dubious ownership".** The image trusts `/vault`. If you mounted the vault somewhere else, mount it at `/vault`.
- **It cannot find my vault or settings.** Check `FATHOM_VAULT_DIR` and `FATHOM_HOME_DIR`. Run `fathom config show` and look for `(from FATHOM_VAULT)`.
- **The vault or home folder belongs to root.** Docker created it because it did not exist. Create both folders yourself before the first `docker compose up`, or change their owner back with `sudo chown -R "$(id -u):$(id -g)" <folder>`.
- **Routines run at the wrong hour.** The container runs in UTC. Add `TZ` to the service in `compose.yaml` (`environment: ["TZ=Europe/Lisbon"]`, with your own zone) and run `docker compose up -d` again.
- **An MCP server works with `uv` but not in Docker.** The image has no MCP servers in it. Use a server reached by `url`, or extend the image. See [ADR-0012](../decisions/0012-docker-deployment.md).

See [getting started](getting-started.md) for the full steps.

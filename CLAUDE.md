# Fathom: notes for Claude Code sessions

Start with the [documentation map](docs/README.md). The [roadmap](docs/product/roadmap.md) lists every feature and its status, and [adding a feature](docs/process/adding-a-feature.md) says how work is done.

## Rules that always apply

- **This repository is public.** Never commit, or write in a pull request, a personal mail address, quotes from a conversation, a link to a chat, a path or name of somebody's computer, or anything about an account. The owner's own notes are kept outside the repository.
- **No live-model runs.** Never run real-model checks, `python tests/live` ([live checks](docs/process/live-checks.md)), `pytest -m llm`, `FATHOM_LIVE=1`, or anything in the web UI that starts a model turn. The owner starts those by hand. Tests run offline with the fake chat model.
- **Fathom names no outside service** (mail, chat, issue tracker, wiki ...): everything goes through MCP servers the owner picks, never vendor names or code ([ADR-0018](docs/decisions/0018-platform-independent-connections.md)). A test checks the source.
- **UI words come from `web/src/naming.ts`** (`useNames()`; the words are in `src/fathom/resources/names/`: plain, formal, nautical, galaxy, epic-quest, pirates; owners add their own, so add a new word to all six files, the `Names` type and the editor's `WORD_GROUPS`); the vault keeps the formal names ([ADR-0015](docs/decisions/0015-ui-naming-styles.md)).
- **Commits:** author and `Signed-off-by` as the owner with the GitHub no-reply address (copy both from the latest `Signed-off-by` on `main`), `git commit -s`, plus the Claude co-author trailer. No session link in commits or pull requests.
- **Pull requests:** one per feature, squash merged, owner (`zpmartins`) assigned. Merge only after a thorough code review with findings fixed, the checks green, and the owner's go-ahead.
- **Keep the docs current** in the same pull request: the spec, roadmap, shared architecture pages, `CHANGELOG.md` and the architecture maps.
- **Screenshots** for every UI change (light and dark, several naming styles and colour themes), made with the demo vault only.

## Commands

```bash
uv sync                      # Python deps (3.11)
uv run ruff check .
uv run pyright               # type check of src/ (basic mode)
uv run pytest -q -n auto     # offline tests in parallel (pytest-xdist); drop -n auto to run in order
cd web && npm ci && npm test # Vitest
npm run build && npm run e2e # Playwright on a fresh `fathom demo` vault
uv run fathom demo           # demo vault (Brightwater Labs)
uv run fathom serve          # routines + web UI on 127.0.0.1:8765
```

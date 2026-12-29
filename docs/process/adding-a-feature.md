# Adding a feature

Every new feature follows the same short path. Whether it's a whole capability or a small improvement, the documentation stays organised the same way.

```
1 Idea ──► 2 Spec ──► 3 Decide ──► 4 Plan ──► 5 Build ──► 6 Ship & update docs
 roadmap   features/   decisions/   plan file   code+tests   status = Shipped
```

## 1. Capture the idea
Add a row to the [roadmap](../product/roadmap.md) under **Later / ideas**, with the next free `F-` number and status `Idea`. One line is enough.

## 2. Write the spec
1. Copy [`features/_template.md`](../features/_template.md) to `features/F-<nnn>-<slug>.md`.
2. Fill in Summary, Why, User stories, Behaviour, Interfaces, What it touches, Acceptance criteria and Open questions.
3. Check it against the [vision principles](../product/vision.md#principles-every-feature-must-respect-these). If it breaks one, change the feature or explicitly revisit the principle.
4. Set the status to `Draft` in the roadmap and pick a phase.

**Before writing anything new, check:**
- **Can it be just an agent?** If the feature is "a new kind of task", it's probably a new agent folder (see [adding an agent](adding-an-agent.md)) plus maybe a routine, with no core changes.
- **Can it be a routine?** For recurring work, add `routines/<name>.md`.
- **Can it be an MCP server or system?** For connecting to something new, add it to `mcp.json` or register a system.
- Only if none of these fit does the feature need core changes.

## 3. Record significant decisions
If the feature makes a choice that would be expensive to reverse, such as a new storage format, a new dependency, a new interface or a security trade-off, write an ADR in [`decisions/`](../decisions/README.md) and link it from the spec.

## 4. Plan
When the spec is `Ready`, write an implementation plan with small, testable steps, mapped to the acceptance criteria.

## 5. Build
- Tests first, for each acceptance criterion. Use the fake chat model and temporary vaults, so tests run offline.
- Web UI work gets tests too. In `web/`: `npm test` runs the unit and component tests (Vitest with jsdom, `src/**/*.test.ts(x)`; stub `fetch` for API calls), and `npm run build && npm run e2e` runs the browser checks in `web/e2e/` (Playwright) against `fathom serve` on a fresh `fathom demo` vault, which `e2e/server.sh` makes in `web/e2e/.home` (its own `FATHOM_HOME`, with search set to keyword-only). Every screen in the top bar, then every Settings tab, is opened in each naming style (light and dark), once its API calls have answered, and must show no error box, no console error and no 5xx from the API. A new screen or Settings tab is covered by that loop, and also gets its own check in `web/e2e/screens.spec.ts` that it shows the demo's content and its main control works (read-only; shared helpers in `e2e/helpers.ts`); add a spec for a new flow. Neither calls a model. (Where Playwright's own Chromium is missing, set `PW_CHROMIUM` to a Chromium binary.)
- CI (`.github/workflows/ci.yml`) runs only when started by hand (Actions → CI → Run workflow), so run the checks yourself before you push. It type-checks `src/` with pyright (basic mode, `uv run pyright`; where a library's types are wrong, end the line with `# pyright: ignore[rule] (reason)`), runs ruff (including its security rules `S`: fix a finding, or mark a safe one `# noqa: S… (reason)`) and the offline Python tests (in parallel), audits the locked dependencies for known vulnerabilities, builds the web app and runs `npm test`, and runs the end-to-end checks.
- New tools must have a default approval decision. Add it to the default policy and to the "What it touches" section of the spec.

## 6. Ship and update the docs
A feature is **done** only when:
- [ ] All acceptance criteria pass.
- [ ] The spec status is `Shipped` in both the spec and the roadmap.
- [ ] Every shared page it changed is updated: [vault format](../architecture/vault-format.md) (new folders or fields), [configuration](../architecture/configuration.md) (new settings), [approval policy](../architecture/approval-policy.md) (new default rules), [agent contract](../architecture/agent-contract.md) (new built-in agents).
- [ ] `CHANGELOG.md` has an entry.

## Changing an existing feature
Edit its spec directly. Git keeps the history. If the change reverses an accepted decision, add a new ADR that supersedes the old one.

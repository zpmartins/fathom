"""Generated files kept current after every session (F-010)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

from fathom.core.actions import regenerate_actions
from fathom.core.blocks import block_error
from fathom.core.decisions import ALL_BLOCK, LOG
from fathom.core.graph import build_graph, update_status_diagrams, write_graph
from fathom.core.status_pages import (
    FILES,
    INVOLVEMENT,
    KINDS,
    Portfolio,
    kind_pages,
    load_portfolio,
    people_pages,
    status_check,
    update_overview,
    update_status_blocks,
)
from fathom.core.vault import Vault

_GENERATED = {"wiki/actions.md"}


def _triggers(changed: set[str]) -> bool:
    return any(p.startswith("wiki/") and p not in _GENERATED for p in changed)


def _malformed(vault: Vault, rel: str, names: list[str], label: str) -> list[str]:
    page = vault.root / rel
    if not page.is_file():
        return []
    text = page.read_text(encoding="utf-8", errors="replace")
    return [
        f"[[{label}]]: malformed {n} block markers; not regenerated"
        for n in names
        if block_error(text, n)
    ]


def _status_pages(vault: Vault) -> list[tuple[str, list[str]]]:
    """``(vault-relative path, block names)`` for every page with generated blocks."""
    out = []
    for kind in KINDS.values():
        names = [n for n, _ in kind.blocks] + [FILES[0]]
        out += [
            (f"wiki/{kind.folder}/{p.name}", names) for p in kind_pages(vault, kind)
        ]
    out += [(f"wiki/people/{p.name}", [INVOLVEMENT[0]]) for p in people_pages(vault)]
    out.append((LOG, [ALL_BLOCK[0]]))
    return out


def refresh_derived(
    vault: Vault, changed: set[str], today: date | None = None
) -> list[str]:
    """Regenerate actions, graph, status-page blocks and overview; return warnings."""
    if not _triggers(changed):
        return []
    warnings: list[str] = []

    def step(name: str, fn: Callable[[], list[str] | None]) -> None:
        try:
            warnings.extend(fn() or [])
        except Exception as e:  # noqa: BLE001
            warnings.append(f"{name} failed: {e}")

    def actions() -> list[str]:
        if regenerate_actions(vault, today).hand_edited:
            return [
                (
                    "wiki/actions.md was edited by hand; it was regenerated "
                    "(the edit is in git history)"
                )
            ]
        return []

    pages = _status_pages(vault)
    portfolio: list[Portfolio] = []
    regenerated: set[str] = set()

    def malformed(names: set[str]) -> None:
        for rel, blocks in pages:
            stem = rel.rsplit("/", 1)[1][:-3]
            warnings.extend(
                _malformed(vault, rel, [n for n in blocks if n in names], stem)
            )

    def graph() -> None:
        malformed({"graph"})
        g = build_graph(vault)
        write_graph(vault, g)
        update_status_diagrams(vault, g)

    def blocks() -> None:
        malformed({n for _, names in pages for n in names} - {"graph"})
        for page in update_status_blocks(vault, current()):
            regenerated.add(page.relative_to(vault.root).as_posix())

    def current() -> Portfolio:
        if not portfolio:
            portfolio.append(load_portfolio(vault, today))
        return portfolio[0]

    def overview() -> None:
        names = [k.portfolio_block[0] for k in KINDS.values()]
        warnings.extend(_malformed(vault, "wiki/overview.md", names, "overview"))
        update_overview(vault, current())

    def checks() -> list[str]:
        out = []
        folders = tuple(f"wiki/{k.folder}/" for k in KINDS.values())
        # pages changed in the turn, and pages whose blocks the turn changed
        for path in sorted(changed | regenerated):
            if path.startswith(folders) and path.endswith(".md"):
                stem = path.rsplit("/", 1)[1][:-3]
                if (vault.root / path).is_file():
                    problems = status_check(vault, path, current())
                    out += [f"[[{stem}]]: {p}" for p in problems]
        return out

    step("actions", actions)
    step("graph", graph)
    step("status blocks", blocks)
    step("overview", overview)
    step("status check", checks)
    return warnings

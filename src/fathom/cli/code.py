"""``fathom`` commands moved out of ``fathom.cli.app`` (C1): code."""

from __future__ import annotations

import contextlib
import json
from pathlib import Path

import typer
from rich.console import Console

from fathom.cli.app import (
    _fail,
    clean_errors,
    code_app,
)
from fathom.core.config import (
    fathom_home,
    load_config,
)
from fathom.core.vault import Vault


@code_app.command("list")
@clean_errors
def code_list(
    as_json: bool = typer.Option(False, "--json", help="Print as JSON."),
) -> None:
    """The bound repositories, their platform and the commit last read."""
    from fathom.core import code

    home = fathom_home()
    rows = code.status(home, load_config(home))
    if as_json:
        print(json.dumps(rows, ensure_ascii=False))
        return
    out = Console()
    if not rows:
        out.print("No repositories. Bind one: fathom code add PATH --platform NAME")
        return
    for r in rows:
        read = f"{r['sha'][:12]} on {r['synced']}" if r["sha"] else "not read yet"
        plat = f", platform {r['platform']}" if r["platform"] else ""
        out.print(
            f"{r['name']}: {r['path']}{plat}; {read}; {r['modules']} modules"
            f" (page {r['page']})",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )


@code_app.command("add")
@clean_errors
def code_add(
    path: Path = typer.Argument(..., help="A local clone of the repository."),
    platform: str | None = typer.Option(
        None, "--platform", help="The platform page it belongs to (file name)."
    ),
    name: str | None = typer.Option(None, "--name", help="Default: the folder name."),
    branch: str | None = typer.Option(
        None, "--branch", help="Read this branch (default: the clone's HEAD)."
    ),
    url: str | None = typer.Option(
        None, "--url", help="https address to browse it, for links to files."
    ),
) -> None:
    """Bind a local clone as a source. Fathom only reads it, with git."""
    from fathom.core import code
    from fathom.core.settings import SettingsError

    home = fathom_home()
    repo = (name or code.module_slug(Path(path).expanduser().resolve().name)).lower()
    if platform:
        cfg = load_config(home)
        if not (Path(cfg.vault) / "wiki" / "platforms" / f"{platform}.md").exists():
            raise _fail(f"no platform page wiki/platforms/{platform}.md")
    try:
        sha = code.bind_repo(home, repo, path, platform, branch, url)
    except (code.CodeError, SettingsError) as e:
        raise _fail(str(e)) from None
    Console().print(
        f"bound {repo} at {sha[:12]}. Read it with: fathom code sync {repo}",
        markup=False,
        highlight=False,
        soft_wrap=True,
    )


@code_app.command("remove")
@clean_errors
def code_remove(name: str = typer.Argument(...)) -> None:
    """Unbind a repository. Its pages stay in the wiki."""
    from fathom.core import code

    home = fathom_home()
    if not code.unbind_repo(home, name):
        raise _fail(f"no repository named {name!r}")
    cfg = load_config(home)
    with contextlib.suppress(code.CodeError):  # a broken index block stays as is
        code.refresh_index(Vault(cfg.vault), cfg.code.repos)
    Console().print(
        f"removed {name}; its pages stay in wiki/code/{name}/", markup=False
    )


def _code_analyse(names: list[str] | None, as_json: bool) -> None:
    from fathom.core import code
    from fathom.core import code_analysis as ca

    home = fathom_home()
    cfg = load_config(home)
    repos = cfg.code.repos
    if not repos:
        raise _fail("no repositories. Bind one: fathom code add PATH --platform NAME")
    vault = Vault(cfg.vault)
    reports: list[dict] = []
    errors: list[tuple[str, str]] = []
    out = Console()
    for name in names or sorted(repos):
        rc = repos.get(name)
        if rc is None:
            errors.append((name, f"no repository named {name!r}"))
            continue
        try:
            r, commit = ca.analyse_repo(home, vault, name, rc, repos)
        except code.CodeError as e:
            errors.append((name, str(e)))
            continue
        reports.append({**r, "commit": commit})
        if not as_json:
            f, d = r["functional"], r["drift"]
            risky = sum(bool(k.get("risk")) for k in r["knowledge"])
            out.print(
                f"{name}: {len(f['no_code'])} work items with no commit, "
                f"{f['keyless_commits']} of {f['commits']} commits with no work item, "
                f"{len(f['undocumented'])} undocumented API operations, "
                f"{len(r['hotspots'])} hotspots, {risky} single-person modules, "
                f"{len(r['untested'])} untested modules, "
                f"{len(d['technologies_missing']) + len(d['unmapped']) + len(d['cycles'])}"
                f" drift findings. Page [[{r['page']}]]"
                + ("" if commit else " (unchanged)"),
                markup=False,
                highlight=False,
                soft_wrap=True,
            )
    if as_json:
        print(
            json.dumps(
                {
                    "reports": reports,
                    "errors": [{"name": n, "error": e} for n, e in errors],
                },
                ensure_ascii=False,
            )
        )
    else:
        for n, e in errors:
            out.print(f"{n}: {e}", markup=False, highlight=False, soft_wrap=True)
    if errors:
        raise typer.Exit(1)


@code_app.command("analyse")
@clean_errors
def code_analyse(
    names: list[str] = typer.Argument(None, help="Repositories (default: all)."),
    as_json: bool = typer.Option(False, "--json", help="Print as JSON."),
) -> None:
    """Functional and technical analysis against the wiki as it is now (no model)."""
    _code_analyse(names, as_json)


@code_app.command("analyze", hidden=True)
@clean_errors
def code_analyze(
    names: list[str] = typer.Argument(None),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Same as `fathom code analyse`."""
    _code_analyse(names, as_json)

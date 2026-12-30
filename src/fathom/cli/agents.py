"""``fathom`` commands moved out of ``fathom.cli.app`` (C1): agents."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table
from rich.text import Text

from fathom.cli.app import (
    _mcp_hub,
    agents_app,
    clean_errors,
)
from fathom.core.config import (
    fathom_home,
    load_config,
)
from fathom.core.factory import (
    agent_search_path,
    hub_error_entries,
)
from fathom.core.registry import (
    discover_agents,
    referenced_mcp_servers,
    resolve_tools,
)
from fathom.core.session import FathomSession
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault


@agents_app.command("list")
@clean_errors
def agents_list(
    deep: bool = typer.Option(
        False, "--deep", help="Also build the agents (builds models) to find failures."
    ),
) -> None:
    """List agents and any that failed to load."""
    home = fathom_home()
    cfg = load_config(home)
    result = discover_agents(agent_search_path(cfg, home))
    errors = list(result.errors)
    core = make_core_tools(Vault(cfg.vault))
    with _mcp_hub(home, cfg) as hub:
        hub.start(referenced_mcp_servers(result.agents))
        for a in result.agents:
            try:
                resolve_tools(a, core, hub)
            except Exception as e:  # noqa: BLE001 - report, never crash the listing
                errors.append((a.dir, str(e)))
        errors.extend(hub_error_entries(home, hub, errors))
    if deep:
        with FathomSession(home) as session:
            errors.extend(err for err in session.agent_errors if err not in errors)
    console = Console()
    table = Table("name", "description", "model", "enabled")
    for a in result.agents:
        table.add_row(
            Text(a.name),
            a.description,
            a.model or cfg.orchestrator.model,
            "yes" if a.enabled else "no",
        )
    console.print(table)
    for folder, msg in errors:
        console.print(
            f"[red]✗ {escape(Path(folder).name)}: {escape(msg)}[/]", highlight=False
        )


@agents_app.command("model")
@clean_errors
def agents_model(
    name: str = typer.Argument(..., help="The agent."),
    profile: str | None = typer.Argument(
        None, help="A chat model profile from config.yaml, or 'default'."
    ),
) -> None:
    """Show or set the model one agent uses ('default' follows the default)."""
    from fathom.core.settings import list_agents, save_agent

    home = fathom_home()
    agents = {a["name"]: a for a in list_agents(home)["agents"]}
    if name not in agents:
        raise ValueError(f"no agent named {name!r}")
    default = load_config(home).orchestrator.model
    if profile is None:
        current = agents[name]["model"]
        typer.echo(current or f"default ({default})")
        return
    model = None if profile == "default" else profile
    out = save_agent(home, name, {"model": model})
    typer.echo(f"{name} now uses {out['model'] or f'the default ({default})'}")


def _limit(text: str, option: str) -> int | None:
    """``500000``, ``500k``, ``2m``, or ``none`` to remove the limit."""
    s = text.strip().lower().replace(",", "").replace("_", "")
    if s == "none":
        return None
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([km]?)", s)
    n = round(float(m[1]) * {"": 1, "k": 1_000, "m": 1_000_000}[m[2]]) if m else 0
    if n < 1:
        raise ValueError(
            f"{option} takes a number of tokens (500000, 500k, 2m) or none"
        )
    return n


@agents_app.command("limit")
@clean_errors
def agents_limit(
    name: str | None = typer.Argument(
        None,
        help="The agent (orchestrator is the main one). Without it: every request.",
    ),
    month: str | None = typer.Option(
        None, "--month", help="Tokens the agent may use in a month, or none."
    ),
    request: str | None = typer.Option(
        None, "--request", help="Tokens one request may use, or none."
    ),
) -> None:
    """Show or set token limits (F-052), for one agent or for every request."""
    from fathom.core.settings import limited_agents, set_limits

    home = fathom_home()
    if name is not None and name not in limited_agents(home):
        raise ValueError(f"no agent named {name!r}")
    if name is None and month is not None:
        raise ValueError(
            "--month needs an agent; the month's cap for all of them is in "
            "dollars: budget.monthly_usd, or Settings → Usage"
        )
    changes: dict[str, int | None] = {}
    if month is not None:
        changes["monthly_tokens"] = _limit(month, "--month")
    if request is not None:
        changes["request_tokens"] = _limit(request, "--request")
    if changes:
        set_limits(home, changes, name)
    budget = load_config(home).budget

    def show(n: int | None) -> str:
        return f"{n:,} tokens" if n else "no limit"

    if name is None:
        typer.echo(f"every request, all agents together: {show(budget.request_tokens)}")
        for agent, own in sorted(budget.agents.items()):
            typer.echo(
                f"{agent}: {show(own.monthly_tokens)} a month, "
                f"{show(own.request_tokens)} per request"
            )
        return
    own = budget.agents.get(name)
    typer.echo(
        f"{name}: {show(own.monthly_tokens if own else None)} a month, "
        f"{show(own.request_tokens if own else None)} per request"
    )


def _show_draft(d: dict) -> None:
    console = Console()
    console.print(
        f"[bold]{escape(d['name'])}[/]  {escape(d['description'])}", highlight=False
    )
    console.print(
        f"  tools: {escape(', '.join(d['tools']) or '(none)')}", highlight=False
    )
    console.print(f"  model: {escape(d['model'] or 'default')}", highlight=False)
    if d["schedule"]:
        console.print(
            f"  schedule: {escape(d['schedule'])} ({escape(d['schedule_text'])}), "
            f"routine task: {escape(d['task'])}",
            highlight=False,
        )
    for r in d["approvals"]:
        console.print(
            f"  approval: {r['decision']} {escape(r['tool'])}"
            f" from {escape(r.get('source') or 'any source')}"
            + (f" ({escape(r['why'])})" if r.get("why") else ""),
            highlight=False,
        )
    for n in d["notes"]:
        console.print(f"  [yellow]note:[/] {escape(n)}", highlight=False)
    if d["prompt"].strip():
        console.print("  prompt.md:", highlight=False)
        for line in d["prompt"].strip().splitlines():
            console.print(f"    {escape(line)}", highlight=False)


@agents_app.command("new")
@clean_errors
def agents_new(
    name: str | None = typer.Argument(
        None, help="The agent's name (optional with --describe)."
    ),
    describe: str | None = typer.Option(
        None, "--describe", "-d", help="What it should do, in plain words."
    ),
    template: str | None = typer.Option(
        None,
        "--template",
        "-t",
        help="Start from a template (see `fathom agents templates`).",
    ),
    ai: bool = typer.Option(
        False, "--ai", help="Ask the orchestrator's model to draft it (one model call)."
    ),
    from_draft: str | None = typer.Option(
        None,
        "--from-draft",
        help="Create a draft saved from chat (`fathom agents drafts`).",
    ),
    no_schedule: bool = typer.Option(
        False, "--no-schedule", help="Leave out the schedule."
    ),
    no_approvals: bool = typer.Option(
        False, "--no-approvals", help="Leave out the suggested approval rules."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Create without asking."),
) -> None:
    """Draft a new agent, show it, and create it once you say yes.

    `fathom agents new -d "every Friday at 4pm, write release notes from
    merged tickets"` drafts the name, tools, schedule and approval rules; `fathom
    agents new my-agent -t writer` starts from a template; with nothing
    given it asks what the agent should do.
    """
    from fathom.core import agent_kit

    home = fathom_home()
    if name and not (describe or template or from_draft or ai):
        # a name alone: the folder template to fill in by hand, as before
        from fathom.core.settings import create_agent, user_agents_dir

        create_agent(home, name, {})
        typer.echo(
            f"Created {user_agents_dir(home)}/{name}: edit agent.yaml and prompt.md, "
            'or use --describe "what it should do" to have it drafted.'
        )
        return
    if from_draft:
        d = agent_kit.get_draft(home, from_draft)
        if d is None:
            raise ValueError(
                f"no agent draft {from_draft!r} (see `fathom agents drafts`)"
            )
    elif template:
        d = agent_kit.clean_draft(
            home, agent_kit.from_template(template, name or "", describe or "", home)
        )
    else:
        if not describe:
            if not sys.stdin.isatty():
                raise ValueError("say what the agent should do with --describe")
            describe = typer.prompt("What should the agent do")
        make = agent_kit.draft_with_model if ai else agent_kit.draft_from_words
        d = make(home, describe or "")
    if name and not from_draft:
        d = agent_kit.clean_draft(home, agent_kit.renamed(d, d["name"], name))
    if no_schedule:
        d = {**d, "schedule": None, "task": "", "schedule_text": ""}
    if no_approvals:
        d = {**d, "approvals": []}
    _show_draft(d)
    if not yes and not typer.confirm("Create this agent?", default=True):
        typer.echo("Nothing created.")
        return
    out = agent_kit.create_from_draft(home, d)
    if from_draft:
        agent_kit.discard_draft(home, from_draft)
    msg = f"Created agent {out['agent']['name']}"
    if out["routine"]:
        msg += f", routine {out['routine']} ({d['schedule_text']})"
    if out["rules"]:
        msg += f", {out['rules']} approval rule(s)"
    typer.echo(msg + ". It is used from the next message.")


@agents_app.command("templates")
def agents_templates() -> None:
    """The templates `fathom agents new -t` starts from."""
    from fathom.core import agent_kit

    table = Table("template", "what it is", "tools", "schedule")
    for t in agent_kit.templates():
        table.add_row(
            t["id"], t["hint"], ", ".join(t["tools"]) or "-", t["schedule"] or "-"
        )
    Console().print(table)


@agents_app.command("drafts")
@clean_errors
def agents_drafts(
    discard: str | None = typer.Option(None, "--discard", help="Discard this draft."),
) -> None:
    """Agents drafted from chat, waiting for you to create or discard them."""
    from fathom.core import agent_kit

    home = fathom_home()
    if discard:
        if not agent_kit.discard_draft(home, discard):
            raise ValueError(f"no agent draft {discard!r}")
        typer.echo(f"Discarded {discard}.")
        return
    found = agent_kit.list_drafts(home)
    if not found:
        typer.echo("No agent drafts.")
        return
    table = Table("id", "name", "description", "created")
    for d in found:
        table.add_row(d["id"], d["name"], d["description"], d.get("created", ""))
    Console().print(table)
    typer.echo("Create one with `fathom agents new --from-draft <id>`.")


@agents_app.command("import")
@clean_errors
def agents_import(
    path: Path = typer.Argument(
        ...,
        help="A .agent.yaml file, a .zip, an agent folder or a folder of agent folders.",
    ),
    name: str | None = typer.Option(None, "--name", help="Import under this name."),
    replace: bool = typer.Option(
        False, "--replace", help="Replace an agent of the same name."
    ),
    allow_code: bool = typer.Option(
        False,
        "--allow-code",
        help="Allow Python code (tools.py); only from a source you trust.",
    ),
    with_approvals: bool = typer.Option(
        False, "--with-approvals", help="Also add the approval rules the file carries."
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Only check it."),
) -> None:
    """Register an agent someone shared, or one you keep elsewhere."""
    from fathom.core import agent_files

    home = fathom_home()
    bundles = agent_files.read_path(path)
    if name and len(bundles) > 1:
        raise ValueError("--name works for one agent at a time")
    infos = [agent_files.check(home, b, name) for b in bundles]
    console = Console()
    for b, info in zip(bundles, infos, strict=True):
        console.print(
            f"[bold]{escape(info['name'])}[/]  {escape(info['description'])}",
            highlight=False,
        )
        console.print(
            f"  tools: {escape(', '.join(info['tools']) or '(none)')}", highlight=False
        )
        if b.has_code:
            console.print(
                "  [yellow]includes Python code (tools.py)[/]", highlight=False
            )
        if info["conflict"]:
            console.print(
                f"  [yellow]exists already ({info['conflict']})[/]", highlight=False
            )
        for r in info["approvals"]:
            console.print(
                f"  approval in the file: {r['decision']} {escape(r['tool'])}"
                f" from {escape(r.get('source') or 'any source')}",
                highlight=False,
            )
        for w in info["warnings"]:
            console.print(f"  [yellow]note:[/] {escape(w)}", highlight=False)
    if dry_run:
        return
    for b in bundles:
        out = agent_files.install(
            home,
            b,
            name=name,
            replace=replace,
            allow_code=allow_code,
            with_approvals=with_approvals,
        )
        extra = f", {out['rules']} approval rule(s)" if out["rules"] else ""
        typer.echo(f"Imported {out['name']}{extra}.")


@agents_app.command("export")
@clean_errors
def agents_export(
    name: str = typer.Argument(...),
    out: Path | None = typer.Option(
        None, "--out", "-o", help="File to write (default: here)."
    ),
    as_zip: bool = typer.Option(False, "--zip", help="The whole folder as a .zip."),
) -> None:
    """Save an agent as one file (or a .zip) to share or keep."""
    from fathom.core import agent_files
    from fathom.core.redaction import secret_values

    home = fathom_home()
    filename, data = agent_files.export_agent(
        home, name, as_zip=True if as_zip else None, secrets=secret_values(home)
    )
    target = out or Path(filename)
    if target.is_dir():
        target = target / filename
    if target.exists():
        raise FileExistsError(f"{target} exists")
    target.write_bytes(data)
    typer.echo(f"Wrote {target}")


@agents_app.command("copy")
@clean_errors
def agents_copy(
    source: str = typer.Argument(..., help="The agent to copy (any, built-in too)."),
    name: str = typer.Argument(..., help="The new agent's name."),
) -> None:
    """Duplicate an agent under a new name, with its approval rules."""
    from fathom.core import agent_files

    out = agent_files.copy_agent(fathom_home(), source, name)
    typer.echo(f"Created {out['name']} from {source}.")

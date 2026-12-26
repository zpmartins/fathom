"""``fathom`` commands moved out of ``fathom.cli.app`` (C1): systems."""

from __future__ import annotations

import json

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table
from rich.text import Text

from fathom.cli.app import (
    _fail,
    clean_errors,
    systems_app,
)
from fathom.core.config import (
    ConfigError,
    fathom_home,
    load_config,
)
from fathom.core.models import model_key_names
from fathom.core.secrets import Secrets
from fathom.core.systems import (
    NAME_RE,
    SystemInputError,
    check_auth_name,
    load_systems,
    proposed_rules,
    register_system,
    secret_names,
    systems_dir,
)
from fathom.core.vault import Vault


@systems_app.command("list")
@clean_errors
def systems_list() -> None:
    """List registered systems and any invalid system pages."""
    home = fathom_home()
    cfg = load_config(home)
    secrets = Secrets(home)
    systems, errors = load_systems(Vault(cfg.vault))
    console = Console()
    table = Table("name", "kind", "base URL", "auth", "limits")
    for s in systems.values():
        env = s.auth_env
        auth = (
            Text("-")
            if env is None
            else Text(f"{env} ({'set' if secrets.is_set(env) else 'not set'})")
        )
        limits = (
            f"{s.explore_mode}, {s.max_requests} requests, {s.max_pages} pages, "
            f"{'/'.join(s.methods)}"
        )
        table.add_row(Text(s.name), s.kind, Text(str(s.base_url)), auth, Text(limits))
    console.print(table)
    for page, msg in errors:
        console.print(
            f"[red]invalid: {escape(page.name)}: {escape(msg)}[/]",
            highlight=False,
            soft_wrap=True,
        )


@systems_app.command("add")
@clean_errors
def systems_add() -> None:
    """Register a corporate system: write its page, commit, propose approval rules."""
    home = fathom_home()
    cfg = load_config(home)
    vault = Vault(cfg.vault)
    name = typer.prompt("Name (lowercase, hyphens)").strip()
    if not NAME_RE.fullmatch(name):
        raise _fail("name must match ^[a-z][a-z0-9-]{0,63}$")
    if (systems_dir(vault) / f"{name}.md").exists():
        raise _fail(f"system '{name}' already exists")
    url = typer.prompt("Base URL (https://...)").strip()
    kind = typer.prompt("Kind (api, web or mcp)", default="api").strip()
    description = typer.prompt("Description (what it holds, how to search it)").strip()
    secrets = Secrets(home)
    auth_env: str | None = None
    if kind == "api":
        answer = typer.prompt(
            "Name of the environment variable that holds the API key (for example CRM_TOKEN)",
            hide_input=True,  # a pasted key must never be echoed
        )
        try:
            var = check_auth_name(
                answer, secrets, secret_names(vault, model_key_names(cfg))
            )
        except SystemInputError as e:
            raise _fail(str(e)) from None
        # A pasted key is never the name of a set variable. Never echo ``var``.
        if not secrets.is_set(var) and not typer.confirm(
            "No secret is set under that name yet. Is it the variable's name "
            "(not the key itself)?",
            default=False,
        ):
            raise _fail(
                "store the key with 'fathom secret set NAME' and give NAME here"
            )
        auth_env = var
    mcp_server = (
        typer.prompt("MCP server name (as in mcp.json)").strip()
        if kind == "mcp"
        else None
    )
    try:
        spec = register_system(
            vault,
            secrets,
            model_key_names(cfg),
            name=name,
            url=url,
            kind=kind,
            description=description,
            auth_env=auth_env,
            mcp_server=mcp_server,
        )
    except SystemInputError as e:
        raise _fail(str(e)) from None
    typer.echo(f"Registered {name} (wiki/systems/{name}.md)")
    rules = proposed_rules(spec)
    if not rules:
        return
    typer.echo("Proposed approval rules:")
    for r in rules:
        typer.echo(f"  {json.dumps(r)}")
    if not typer.confirm("Save these rules?", default=True):
        return
    from fathom.core.policy_edit import add_rules

    try:
        add_rules(home, rules)
    except ConfigError as e:
        raise _fail(
            f"{name} is registered, but the rules were not saved: {e}"
        ) from None
    typer.echo(f"Saved {len(rules)} rules")

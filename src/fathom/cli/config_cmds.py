"""``fathom`` commands moved out of ``fathom.cli.app`` (C1): config_cmds."""

from __future__ import annotations

import re

import typer
import yaml
from rich.console import Console
from rich.table import Table
from rich.text import Text

from fathom.cli.app import (
    clean_errors,
    config_app,
    secret_app,
)
from fathom.core.config import (
    check_config,
    fathom_home,
    load_config,
    vault_from_env,
)
from fathom.core.models import key_env_for
from fathom.core.secrets import secret_status, set_secret


@config_app.command("show")
@clean_errors
def config_show() -> None:
    """Print the config; secrets appear only as set / not set."""
    home = fathom_home()
    cfg = load_config(home)
    data = cfg.model_dump(mode="json")
    text = yaml.safe_dump(data, sort_keys=False).rstrip()
    if vault_from_env() is not None:
        text = re.sub(
            r"(?m)^vault:.*$",
            lambda m: f"{m.group(0)}  (from FATHOM_VAULT)",
            text,
            count=1,
        )
    typer.echo(text)
    refs = [n for p in cfg.models.values() if (n := key_env_for(p))]
    typer.echo("secrets:")
    for name, is_set in secret_status(home, refs).items():
        typer.echo(f"  {name}: {'set' if is_set else 'not set'}")


@config_app.command("models")
@clean_errors
def config_models() -> None:
    """List the model profiles and what uses each one."""
    from fathom.core.settings import model_profiles

    console = Console()
    table = Table("profile", "model", "kind", "key", "used by")
    for m in model_profiles(fathom_home()):
        key = "-"
        if m["key_env"]:
            key = f"{m['key_env']} ({'set' if m['key_set'] else 'not set'})"
        table.add_row(
            Text(m["name"]),
            Text(f"{m['provider']}:{m['model']}" if m["model"] else "not chosen yet"),
            m["kind"],
            Text(key),
            Text(", ".join(m["used_by"]) or "-"),
        )
    console.print(table)


@config_app.command("default-model")
@clean_errors
def config_default_model(
    profile: str | None = typer.Argument(None, help="A chat model profile."),
) -> None:
    """Show or set the default model (the orchestrator, and every agent
    without a model of its own)."""
    from fathom.core.settings import set_default_model

    home = fathom_home()
    if profile is None:
        typer.echo(load_config(home).orchestrator.model)
        return
    set_default_model(home, profile)
    typer.echo(f"default model: {profile}")


@config_app.command("check")
@clean_errors
def config_check() -> None:
    """Validate config.yaml; exit 1 when there are errors."""
    errors = check_config(fathom_home())
    for e in errors:
        typer.echo(str(e))
    if errors:
        raise typer.Exit(1)
    typer.echo("config OK")


@secret_app.command("set")
@clean_errors
def secret_set(name: str = typer.Argument(...)) -> None:
    """Store a secret in .env (value is prompted, never echoed)."""
    value = typer.prompt(f"Value for {name}", hide_input=True)
    set_secret(fathom_home(), name, value)
    typer.echo(f"{name} saved")

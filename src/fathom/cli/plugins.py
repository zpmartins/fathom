"""``fathom`` commands moved out of ``fathom.cli.app`` (C1): plugins."""

from __future__ import annotations

import sys

import typer
from rich.console import Console

from fathom.cli.app import (
    _fail,
    clean_errors,
    plugins_app,
)
from fathom.core.config import (
    fathom_home,
)
from fathom.core.secrets import Secrets


@plugins_app.command("list")
@clean_errors
def plugins_list() -> None:
    """The integration plugins, and which are on."""
    from fathom.core.plugins import status

    console = Console()
    for p in status(fathom_home()):
        mark = "on " if p["enabled"] else "off"
        console.print(f"{mark}  {p['name']:<18} {p['title']}", markup=False)
        if p["enabled"] and p["missing_secrets"]:
            console.print(
                f"     missing secrets: {', '.join(p['missing_secrets'])}",
                markup=False,
                style="yellow",
            )


@plugins_app.command("show")
@clean_errors
def plugins_show(name: str = typer.Argument(..., help="Plugin name.")) -> None:
    """What a plugin adds: servers, approval rules, agents, and how to sign in."""
    from fathom.core.plugins import PluginError, get

    try:
        p = get(name)
    except PluginError as e:
        raise _fail(str(e)) from None
    console = Console()
    out = [p.title, "", " ".join(p.description.split()), ""]
    if p.needs:
        out.append(f"Needs: {p.needs}")
    if p.homepage:
        out.append(f"More: {p.homepage}")
    if p.servers:
        out.append(f"MCP servers: {', '.join(p.servers)}")
    out.append(f"Agents: {', '.join(p.agents) or '(none)'}")
    for key, spec in p.settings.items():
        default = f" (default {spec['default']})" if spec.get("default") else ""
        out.append(f"Setting {key}: {spec.get('help', '')}{default}")
    for key, spec in p.secrets.items():
        out.append(f"Secret {key}: {spec.get('help', '')}")
    out.append("Approval rules:")
    out += [
        f"  {r.get('source')} {r.get('tool')} -> {r.get('decision')}" for r in p.rules
    ]
    if p.setup:
        out += ["", p.setup.rstrip()]
    console.print("\n".join(out), markup=False, highlight=False)


@plugins_app.command("enable")
@clean_errors
def plugins_enable(
    name: str = typer.Argument(..., help="Plugin name (fathom plugins list)."),
    setting: list[str] = typer.Option(
        [],
        "--set",
        help="A setting as key=value (fathom plugins show NAME lists them).",
    ),
    replace: bool = typer.Option(
        False, "--replace", help="Replace MCP servers or agents of the same name."
    ),
) -> None:
    """Turn a plugin on: its MCP servers, approval rules and agents."""
    from fathom.core.plugins import PluginError, enable, get

    try:
        plugin = get(name)
    except PluginError as e:
        raise _fail(str(e)) from None
    values = {}
    for item in setting:
        key, sep, value = item.partition("=")
        if not sep:
            raise typer.BadParameter(f"--set takes key=value, not {item!r}")
        values[key.strip()] = value.strip()
    secrets = {}
    home = fathom_home()

    for key, spec in plugin.secrets.items():
        if Secrets(home).is_set(key):
            continue
        if sys.stdin.isatty():
            secrets[key] = typer.prompt(
                f"{spec.get('help', key)} ({key}; Enter to skip)",
                default="",
                hide_input=True,
                show_default=False,
            )
    try:
        done = enable(home, name, values, secrets, replace=replace)
    except PluginError as e:
        raise _fail(str(e)) from None
    console = Console()
    servers = f"MCP servers {', '.join(done['servers'])}; " if done["servers"] else ""
    console.print(
        f"{name} is on: {servers}"
        f"{done['rules']} approval rules; agents {', '.join(done['agents']) or '(none)'}.",
        markup=False,
    )
    if done["missing_secrets"]:
        console.print(
            "Still to set: "
            + ", ".join(f"fathom secret set {s}" for s in done["missing_secrets"]),
            markup=False,
            style="yellow",
        )
    if plugin.setup:
        console.print(plugin.setup.rstrip(), markup=False, highlight=False)
    console.print("Check it with: fathom mcp-servers test", markup=False, style="dim")


@plugins_app.command("disable")
@clean_errors
def plugins_disable(name: str = typer.Argument(..., help="Plugin name.")) -> None:
    """Turn a plugin off: removes its MCP servers, rules and agents (secrets stay)."""
    from fathom.core.plugins import PluginError, disable

    try:
        done = disable(fathom_home(), name)
    except PluginError as e:
        raise _fail(str(e)) from None
    Console().print(
        f"{name} is off: removed MCP servers {', '.join(done['servers']) or '(none)'} "
        f"and agents {', '.join(done['agents']) or '(none)'}.",
        markup=False,
    )

"""``fathom remote-agents``: remote agents over A2A (F-042).

Registered on the main app by ``fathom.cli.app`` (``register``).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import typer
from rich.console import Console

from fathom.core import remote_agents as ra
from fathom.core.config import fathom_home

remote_app = typer.Typer(
    help="Remote agents over A2A: trusted agents elsewhere that Fathom can hand a task to.",
    no_args_is_help=True,
)
SETTING = {None: "asks (not set)", "run": "runs", "ask": "asks", "block": "blocked"}


def _say(console: Console, text: str) -> None:
    console.print(text, markup=False, highlight=False, soft_wrap=True)


def register(app: typer.Typer, clean_errors: Callable[..., Any]) -> None:
    app.add_typer(remote_app, name="remote-agents")

    @remote_app.command("list")
    @clean_errors
    def list_cmd() -> None:
        """The remote agents you listed, with their setting."""
        console = Console()
        agents = ra.load(fathom_home())
        if not agents:
            _say(console, "No remote agents. Add one with: fathom remote-agents add NAME URL")
        for a in agents.values():
            about = a.description or a.card_description
            checked = f"checked {a.checked}" if a.checked else "not checked yet"
            _say(console, f"{a.name}  {SETTING[a.permission]}  {a.url}  ({checked})  {about}")

    @remote_app.command("add")
    @clean_errors
    def add_cmd(
        name: str,
        url: str = typer.Argument(..., help="Its Agent Card address, or its base https:// address."),
        description: str = typer.Option("", "--description", "-d", help="What it is for."),
        token: str = typer.Option("", "--token", help="Name of the secret with its bearer token."),
        setting: str = typer.Option("", "--setting", help="run, ask or block (default: not set, it asks)."),
        replace: bool = typer.Option(False, "--replace", help="Change an agent already listed."),
    ) -> None:
        """List a remote agent. Nothing is sent to it until a call is approved."""
        agent = ra.add(
            fathom_home(), name, url, description=description, token=token or None,
            permission=setting or None, replace=replace,
        )
        _say(Console(), f"Listed {agent.name} ({SETTING[agent.permission]}). Check it with: fathom remote-agents check {agent.name}")

    @remote_app.command("remove")
    @clean_errors
    def remove_cmd(name: str) -> None:
        ra.remove(fathom_home(), name)
        _say(Console(), f"Removed {name}.")

    @remote_app.command("set")
    @clean_errors
    def set_cmd(
        name: str,
        setting: str = typer.Argument(..., help="run, ask, block, or unset."),
    ) -> None:
        """Run, Ask me or Block for one remote agent (unset: it asks)."""
        agent = ra.set_permission(fathom_home(), name, None if setting == "unset" else setting)
        _say(Console(), f"{agent.name}: {SETTING[agent.permission]}.")

    @remote_app.command("check")
    @clean_errors
    def check_cmd(name: str) -> None:
        """Read its Agent Card: its name, skills and address. Sends no task."""
        a = ra.check(fathom_home(), name)
        console = Console()
        _say(console, f"{a.name}: {a.card_name}  (A2A {a.version}, {a.endpoint})")
        if a.card_description:
            _say(console, a.card_description)
        if a.skills:
            _say(console, "Skills: " + ", ".join(a.skills))

    @remote_app.command("ask")
    @clean_errors
    def ask_cmd(
        name: str,
        message: list[str] = typer.Argument(..., help="The task, in words."),
        yes: bool = typer.Option(False, "--yes", help="Send it without asking."),
    ) -> None:
        """Send one task to a remote agent yourself and print its answer."""
        home = fathom_home()
        perm, why = ra.decision(home, name)
        if perm == "deny":
            raise ra.RemoteAgentError(why)
        text = " ".join(message)
        if not yes and not typer.confirm(f"Send this to {name}?\n{text}\n"):
            raise typer.Exit(1)
        reply = ra.send(home, name, text)
        _say(Console(), reply.summary())

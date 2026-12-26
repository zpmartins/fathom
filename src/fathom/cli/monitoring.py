"""``fathom monitoring``: agent runs in LangSmith (F-051)."""

from __future__ import annotations

import typer
from rich.console import Console

from fathom.cli.app import clean_errors, monitoring_app
from fathom.core.config import TracingCfg, fathom_home, load_config
from fathom.core.secrets import Secrets


def _say(text: str) -> None:
    Console().print(text, highlight=False, markup=False, soft_wrap=True)


@monitoring_app.command("status")
@clean_errors
def monitoring_status() -> None:
    """Whether agent runs are sent to LangSmith, where, and what is sent."""
    from fathom.core import tracing

    home = fathom_home()
    t = load_config(home).tracing
    if not t.enabled:
        _say("Monitoring is off: agent runs are sent nowhere.")
        return
    _say(f"Monitoring is on: {t.endpoint}, project {t.project}.")
    if why := tracing.problem(t, Secrets(home)):
        _say(f"But {why}, so nothing is sent: fathom secret set {t.api_key_env}")
        return
    _say(tracing.notice(t))


@monitoring_app.command("on")
@clean_errors
def monitoring_on(
    endpoint: str = typer.Option(
        None, "--endpoint", help="The API address (EU, or your own server)."
    ),
    eu: bool = typer.Option(False, "--eu", help="Use LangSmith's EU address."),
    project: str = typer.Option(None, "--project", help="The LangSmith project."),
    workspace: str = typer.Option(
        None, "--workspace", help="Workspace id, for a key of a whole organisation."
    ),
    text: bool = typer.Option(
        None,
        "--text/--no-text",
        help="Send prompts, replies and tool results, or only the steps.",
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask."),
) -> None:
    """Send agent runs to LangSmith, after saying what is sent."""
    from pydantic import ValidationError

    from fathom.core import tracing
    from fathom.core.settings import set_section

    home = fathom_home()
    if eu and endpoint:
        raise ValueError("use --eu or --endpoint, not both")
    given = {
        "endpoint": tracing.EU_ENDPOINT if eu else endpoint,
        "project": project,
        "workspace_id": workspace,
        "content": text,
    }
    changes = {k: v for k, v in given.items() if v is not None} | {"enabled": True}
    now = load_config(home).tracing.model_dump(exclude_unset=True)
    try:
        t = TracingCfg.model_validate(now | changes)
    except ValidationError as e:
        raise ValueError(
            "; ".join(x["msg"].removeprefix("Value error, ") for x in e.errors())
        ) from None
    if why := tracing.problem(t, Secrets(home)):
        raise ValueError(
            f"{why}: make a key in LangSmith, then fathom secret set {t.api_key_env}"
        )
    _say(tracing.notice(t))
    if not yes and not typer.confirm("Turn monitoring on?", default=False):
        _say("Nothing changed.")
        raise typer.Exit(1)
    set_section(home, "tracing", changes)
    _say("Monitoring is on from the next message. Check it: fathom monitoring test")


@monitoring_app.command("off")
@clean_errors
def monitoring_off() -> None:
    """Stop sending agent runs. What was sent stays in LangSmith."""
    from fathom.core.settings import set_section

    set_section(fathom_home(), "tracing", {"enabled": False})
    _say(
        "Monitoring is off from the next message. Runs already sent stay in "
        "LangSmith until you delete them there."
    )


@monitoring_app.command("test")
@clean_errors
def monitoring_test() -> None:
    """Ask LangSmith whether it accepts the key. Sends the key, nothing else."""
    from fathom.core import dummy, tracing

    if dummy.enabled():
        raise ValueError("dummy mode connects to nothing")
    home = fathom_home()
    try:
        _say(tracing.check_connection(load_config(home).tracing, Secrets(home)) + ".")
    except tracing.TracingError as e:
        raise ValueError(str(e)) from None

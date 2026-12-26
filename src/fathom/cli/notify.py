"""``fathom`` commands moved out of ``fathom.cli.app`` (C1): notify."""

from __future__ import annotations

import typer
from rich.console import Console
from rich.markup import escape

from fathom.cli.app import (
    clean_errors,
    notify_app,
)
from fathom.core.config import (
    fathom_home,
    load_config,
)


@notify_app.command("test")
@clean_errors
def notify_test() -> None:
    """Send a test notice to the URL in config.yaml's notify section."""
    from fathom.core.notify import send

    load_config(fathom_home())  # report a broken config.yaml as such
    sent = send(fathom_home(), "test", "test", force=True)
    if not sent.ok:
        Console(stderr=True).print(
            f"[red]error: notice not sent: {escape(sent.detail)}[/]", highlight=False
        )
        raise typer.Exit(1)
    print(f"Test notice sent ({sent.detail}).")

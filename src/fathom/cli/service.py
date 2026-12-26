"""``fathom service``: run ``fathom serve`` at login (launchd or systemd).

Registered on the main app by ``fathom.cli.app`` (``register``).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import typer
from rich.console import Console

from fathom.core import service
from fathom.core.config import fathom_home, load_config
from fathom.core.doctor import as_typed, fathom_command

service_app = typer.Typer(
    help="Run Fathom at login: routines and the web UI, always on.",
    no_args_is_help=True,
)


def _say(console: Console, text: str) -> None:
    console.print(text, markup=False, highlight=False, soft_wrap=True)


def register(app: typer.Typer, clean_errors: Callable[..., Any]) -> None:
    app.add_typer(service_app, name="service")

    @service_app.command("install")
    @clean_errors
    def install_cmd(
        dummy: bool = typer.Option(
            False, "--dummy", help="Run it in dummy mode (no model, no MCP server)."
        ),
        show: bool = typer.Option(
            False, "--print", help="Print the service file; change nothing."
        ),
    ) -> None:
        """Start `fathom serve` now and at every login; restart it if it crashes."""
        if dummy:
            from fathom.core import dummy as dummy_mode

            dummy_mode.turn_on()  # so config.yaml needs no model profile
        home = fathom_home()
        cfg = load_config(home)
        system = service.kind()
        console = Console()
        if system is None:
            _say(console, "A login service needs macOS (launchd) or Linux (systemd).")
            raise typer.Exit(1)
        from fathom.core import dummy as dummy_mode
        from fathom.web.local_only import listen_address_ok

        if not listen_address_ok(cfg.web.host):
            _say(
                Console(stderr=True),
                f"web.host is {cfg.web.host} in config.yaml: Fathom answers only "
                "the computer it runs on. Set it to 127.0.0.1 first.",
            )
            raise typer.Exit(1)
        spec = service.spec_for(
            home, cfg.web.host, cfg.web.port, dummy or dummy_mode.enabled()
        )
        if show:
            typer.echo(service.render(system, spec), nl=False)
            return
        try:
            _, done = service.install(spec, system)
        except RuntimeError as e:
            _say(Console(stderr=True), str(e))
            raise typer.Exit(1) from None
        for line in done:
            _say(console, f"✓ {line}")
        cmd = fathom_command()
        _say(
            console,
            f"\nFathom now runs at login: http://{cfg.web.host}:{cfg.web.port}/ "
            f"(output in {service.log_file(home)}).\n"
            + as_typed(
                "Stop a `fathom serve` you started yourself first: both use the "
                "same port. `fathom service status` checks it, `fathom service "
                "logs` shows its output, `fathom service uninstall` removes it.",
                cmd,
            ),
        )

    @service_app.command("uninstall")
    @clean_errors
    def uninstall_cmd() -> None:
        """Stop the login service and remove it."""
        done = service.uninstall()
        console = Console()
        if not done:
            _say(console, "No login service is installed.")
            return
        for line in done:
            _say(console, f"✓ {line}")

    @service_app.command("status")
    @clean_errors
    def status_cmd() -> None:
        """Is the login service installed and running? Exit 1 if not running."""
        s = service.status()
        console = Console()
        if s.system is None:
            _say(console, "A login service needs macOS (launchd) or Linux (systemd).")
            raise typer.Exit(1)
        if not s.installed:
            _say(
                console,
                as_typed(
                    "Not installed. `fathom service install` runs Fathom at login.",
                    fathom_command(),
                ),
            )
            raise typer.Exit(1)
        _say(console, f"{s.system}: {s.detail} ({s.path})")
        if not s.running:
            _say(
                console,
                as_typed(
                    "`fathom service logs` shows why; `fathom service restart` "
                    "starts it again.",
                    fathom_command(),
                ),
            )
            raise typer.Exit(1)

    @service_app.command("restart")
    @clean_errors
    def restart_cmd() -> None:
        """Restart the login service (after changing config.yaml or upgrading)."""
        if not service.status().installed:
            _say(Console(stderr=True), "No login service is installed.")
            raise typer.Exit(1)
        try:
            service.restart()
        except RuntimeError as e:
            _say(Console(stderr=True), str(e))
            raise typer.Exit(1) from None
        _say(Console(), "✓ restarted")

    @service_app.command("logs")
    @clean_errors
    def logs_cmd(
        lines: int = typer.Option(40, "-n", "--lines", help="How many lines."),
    ) -> None:
        """Show the end of the login service's output."""
        home = fathom_home()
        out = service.tail(home, lines)
        if not out:
            _say(Console(), f"No output yet ({service.log_file(home)}).")
            return
        typer.echo("\n".join(out))

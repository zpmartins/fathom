"""``fathom doctor`` and ``fathom first-run``: is it ready, and does it work?

Registered on the main app by ``fathom.cli.app`` (``register``). Kept out of
``app.py`` so new command groups need not grow that file.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.markup import escape

from fathom.core import doctor, first_run
from fathom.core.config import ConfigError, fathom_home, load_config
from fathom.core.doctor import as_typed

MARK = {"ok": "✓", "warn": "!", "fail": "✗", "info": "·"}
STYLE = {"ok": "green", "warn": "yellow", "fail": "red", "info": "dim"}


def _run_child(argv: list[str], env: dict[str, str]) -> int:
    """Run one step as a child process, in this terminal; its exit code."""
    return subprocess.run(argv, env=env, check=False).returncode


# Tests replace this; it is the only place a step is started.
RUNNER: Callable[[list[str], dict[str, str]], int] = _run_child


def _argv(step: first_run.Step) -> list[str]:
    if step.program == "fathom":
        return [sys.executable, "-m", "fathom", *step.command]
    found = shutil.which(step.program)
    if found is None:
        raise FileNotFoundError(f"{step.program} is not on the PATH")
    return [found, *step.command]


def _n(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def print_checks(console: Console, checks: list[doctor.Check]) -> None:
    group = None
    for c in checks:
        if c.group != group:
            group = c.group
            console.print(f"\n[bold]{escape(group)}[/]", highlight=False)
        console.print(
            f" [{STYLE[c.status]}]{MARK[c.status]} {escape(c.title)}[/]"
            + (f": {escape(c.detail)}" if c.detail else ""),
            highlight=False,
            soft_wrap=True,
        )
        if c.fix and c.status in ("fail", "warn", "info"):
            console.print(
                f"     [dim]→ {escape(c.fix)}[/]", highlight=False, soft_wrap=True
            )
    s = doctor.summary(checks)
    verdict = (
        "[yellow]Ready to try in dummy mode (placeholder replies, no model).[/]"
        if s["ready"] and s["dummy"]
        else "[green]Ready for a real run.[/]"
        if s["ready"] and not s["warn"]
        else "[yellow]Ready, with warnings.[/]"
        if s["ready"]
        else "[red]Not ready: fix the ✗ lines first.[/]"
    )
    console.print(
        f"\n{verdict} {s['ok']} ok, {_n(s['warn'], 'warning')}, {s['fail']} failed",
        highlight=False,
    )


def _print_report(console: Console, rows: list[dict[str, Any]]) -> None:
    marks = {
        "passed": "[green]✓ passed[/]",
        "failed": "[red]✗ failed[/]",
        "looked-wrong": "[red]✗ looked wrong[/]",
        "skipped": "[dim]- skipped[/]",
        None: "[dim]○ not run[/]",
    }
    for i, r in enumerate(rows, 1):
        when = f" ({r['at']})" if r.get("at") else ""
        console.print(
            f" {i}. {escape(r['title'])}: {marks[r['outcome']]}{escape(when)}",
            highlight=False,
            soft_wrap=True,
        )
        if r.get("note"):
            console.print(f"    [dim]{escape(r['note'])}[/]", highlight=False)


def _choose(question: str) -> str:
    """Ask until the answer is y, s or q (the first letter counts)."""
    while True:
        answer = typer.prompt(question, default="", show_default=False)
        letter = answer.strip()[:1].lower()
        if letter in ("y", "s", "q"):
            return letter
        typer.echo("   Answer y, s or q.")


def register(app: typer.Typer, clean_errors: Callable[..., Any]) -> None:
    @app.command("doctor")
    @clean_errors
    def doctor_cmd(
        connect: bool = typer.Option(
            False,
            "--connect",
            help="Also ask each model provider about your key and model (no "
            "tokens) and start each MCP server.",
        ),
        as_json: bool = typer.Option(False, "--json", help="Print JSON."),
    ) -> None:
        """Check that keys, models, vault, MCP servers and the web build are
        ready for a real run (no model is called). Exit 1 if a check fails."""
        checks = doctor.run_checks(fathom_home(), connect=connect)
        if as_json:
            typer.echo(
                json.dumps(
                    {
                        "checks": [c.as_json() for c in checks],
                        "summary": doctor.summary(checks),
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
        else:
            print_checks(Console(), checks)
        if not doctor.summary(checks)["ready"]:
            raise typer.Exit(1)

    @app.command("first-run")
    @clean_errors
    def first_run_cmd(
        list_only: bool = typer.Option(
            False, "--list", help="Show the steps and their results; run nothing."
        ),
        only: str | None = typer.Option(None, "--step", help="Run only this step."),
        again: bool = typer.Option(
            False, "--again", help="Run steps that already passed too."
        ),
        reset: bool = typer.Option(False, "--reset", help="Forget every result."),
    ) -> None:
        """Your live checks, one step at a time: each says what it proves and
        costs, and runs only when you say yes. Results go to first-run.json."""
        home = fathom_home()
        console = Console()
        if reset:
            first_run.reset(home)
            console.print("Results forgotten.", markup=False)
            return
        if list_only:
            _print_report(console, first_run.report(home))
            return
        from fathom.core import dummy

        if dummy.enabled():
            console.print(
                as_typed(
                    "[yellow]Dummy mode is on: the live checks need a real model. "
                    "Run fathom first-run without --dummy (and unset FATHOM_DUMMY).[/]"
                ),
                highlight=False,
            )
            raise typer.Exit(1)
        steps = [first_run.step(only)] if only else list(first_run.STEPS)
        try:
            cfg = load_config(home)
        except ConfigError:
            cfg = None  # the doctor step names the problem
        if cfg is not None and only is None:
            from fathom.cli.setup import offer_setup

            offer_setup(home, ask=True)
            cfg = load_config(home)
        done = first_run.load(home)
        console.print(
            "[bold]Fathom's live checks.[/] Each step says what it proves and what "
            "it may cost, and runs only if you answer y. Your answers are kept in "
            f"{escape(str(home / first_run.STATE_FILE))}.",
            highlight=False,
            soft_wrap=True,
        )
        for n, step in enumerate(steps, 1):
            console.print(f"\n[bold]{n}. {escape(step.title)}[/]", highlight=False)
            prior = done.get(step.id, {})
            if prior.get("outcome") == "passed" and not again:
                console.print(
                    f"   [green]✓ passed on {escape(str(prior.get('at')))}[/] "
                    "(--again to run it again)",
                    highlight=False,
                )
                continue
            why_not = (
                as_typed("fix the setup first (fathom doctor)")
                if cfg is None and step.id != "doctor"
                else step.blocked(cfg, home, Path.cwd())
                if cfg is not None
                else None
            )
            if why_not:
                console.print(f"   [dim]skipped: {escape(why_not)}[/]", highlight=False)
                first_run.record(home, step.id, "skipped", note=why_not)
                continue
            for label, text in (
                ("Proves", step.why),
                ("Runs", step.shown()),
                ("Costs", step.cost),
                ("Look for", step.look_for),
            ):
                console.print(
                    f"   [bold]{label}:[/] {escape(text)}",
                    highlight=False,
                    soft_wrap=True,
                )
            choice = _choose("   Run it? [y]es, [s]kip, [q]uit")
            if choice == "q":
                console.print(
                    as_typed("\nStopped. Run fathom first-run again to go on.")
                )
                break
            if choice == "s":
                first_run.record(home, step.id, "skipped", note="skipped by you")
                continue
            try:
                code = RUNNER(_argv(step), first_run.child_env(step))
            except (OSError, FileNotFoundError) as exc:
                console.print(f"   [red]✗ {escape(str(exc))}[/]", highlight=False)
                first_run.record(home, step.id, "failed", note=str(exc))
                continue
            if code != 0:
                note = typer.prompt(
                    "   It failed. Anything to note (Enter for none)",
                    default="",
                    show_default=False,
                )
                first_run.record(home, step.id, "failed", exit_code=code, note=note)
                if step.id in ("doctor", "connect"):
                    console.print(
                        as_typed(
                            "   [red]Fix the ✗ lines above, then run fathom "
                            "first-run again.[/]"
                        ),
                        highlight=False,
                    )
                    break
                continue
            right = typer.confirm("   Did it look right?", default=True)
            note = typer.prompt(
                "   Anything to note (Enter for none)", default="", show_default=False
            )
            first_run.record(
                home,
                step.id,
                "passed" if right else "looked-wrong",
                exit_code=code,
                note=note,
            )
        console.print("\n[bold]Results[/]", highlight=False)
        _print_report(console, first_run.report(home))
        console.print(
            as_typed(
                "\nShare these with Claude (fathom first-run --list) to update "
                "the docs and fix what failed."
            ),
            highlight=False,
        )

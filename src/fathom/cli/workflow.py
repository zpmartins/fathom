"""``fathom workflow``: agent workflows as a graph (F-043).

Registered on the main app by ``fathom.cli.app`` (``register``).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import typer
import yaml
from rich.console import Console

from fathom.core import workflow_schedules, workflow_versions
from fathom.core import workflows as wfm
from fathom.core.config import fathom_home

workflow_app = typer.Typer(
    help="Agent workflows: chains of agents with branches and approval stops.",
    no_args_is_help=True,
)


def _say(console: Console, text: str) -> None:
    console.print(text, markup=False, highlight=False, soft_wrap=True)


def _show_run(console: Console, run: wfm.RunView) -> None:
    head = "Dry run of" if run.dry else "Run"
    _say(console, f"{head} {run.workflow}: {run.status}  ({run.run_id})")
    for r in run.results:
        who = (
            f" [{r['agent'] or 'Fathom'}]"
            if r["kind"] == "agent"
            else f" [remote {r['agent']}]"
            if r["kind"] == "remote"
            else ""
        )
        _say(console, f"\n• {r['step']}{who}")
        out = (r["output"] or "").strip()
        if out:
            _say(console, "  " + out.replace("\n", "\n  "))
    w = run.waiting
    if w and w.get("kind") == "remote":
        _say(console, f"\nWaiting for you at '{w['step']}': {w.get('text', '')}")
        _say(console, "Message:\n  " + (w.get("last") or "").replace("\n", "\n  "))
        _say(console, f"Send it:  fathom workflow continue {run.run_id}")
        _say(console, f"Stop:     fathom workflow continue {run.run_id} --stop")
    elif w and w.get("kind") == "approval":
        _say(console, f"\nWaiting for you at '{w['step']}': {w.get('text', '')}")
        _say(console, f"Go on:  fathom workflow continue {run.run_id}")
        _say(console, f"Stop:   fathom workflow continue {run.run_id} --stop")
    elif w and w.get("kind") == "tool":
        _say(
            console,
            f"\nA tool in '{w['step']}' is waiting for you: answer it with "
            f"`fathom approvals` (thread {w.get('thread')}), then run "
            f"`fathom workflow continue {run.run_id}`.",
        )
    if run.error:
        _say(console, f"\nFailed: {run.error}")
        _say(console, f"Try again:  fathom workflow continue {run.run_id}")


def register(
    app: typer.Typer,
    clean_errors: Callable[..., Any],
    agent_call: Callable[..., Any],
) -> None:
    app.add_typer(workflow_app, name="workflow")

    @workflow_app.command("list")
    @clean_errors
    def list_cmd() -> None:
        """The workflows in <home>/workflows and any that don't load."""
        console = Console()
        found, errors = wfm.list_all(fathom_home())
        if not found and not errors:
            _say(console, "No workflows yet. Start one with: fathom workflow new NAME")
        for w in found:
            _say(console, f"{w.name}  ({len(w.steps)} steps)  {w.description}")
        for e in errors:
            _say(console, f"{e['name']}  (doesn't load: {e['error']})")

    @workflow_app.command("new")
    @clean_errors
    def new_cmd(name: str = typer.Argument(..., help="small-letters-and-dashes")) -> None:
        """Save the example workflow under NAME, to edit from there."""
        wf = wfm.save(fathom_home(), name, yaml.safe_load(wfm.EXAMPLE), new=True, source="command")
        _say(Console(), f"Saved {wfm.workflows_dir(fathom_home()) / (wf.name + '.yaml')}")

    @workflow_app.command("check")
    @clean_errors
    def check_cmd(
        path: Path = typer.Argument(..., exists=True, dir_okay=False, help="A workflow file."),
        save_it: bool = typer.Option(False, "--save", help="Save it into <home>/workflows."),
    ) -> None:
        """Check a workflow file and print its diagram (Mermaid)."""
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            raise wfm.WorkflowError(f"not valid YAML: {e}") from None
        name = path.stem
        wf = (
            wfm.save(fathom_home(), name, data, source="command")
            if save_it
            else wfm.parse(data, name)
        )
        console = Console()
        _say(console, f"{wf.name}: {len(wf.steps)} steps, all good.")
        _say(console, wf.mermaid())

    @workflow_app.command("show")
    @clean_errors
    def show_cmd(name: str) -> None:
        """Print a workflow's steps and its diagram (Mermaid)."""
        wf = wfm.load(fathom_home(), name)
        console = Console()
        _say(console, wf.to_yaml())
        _say(console, wf.mermaid())

    @workflow_app.command("versions")
    @clean_errors
    def versions_cmd(
        name: str,
        n: int = typer.Argument(None, help="Show this version: its text and its difference."),
    ) -> None:
        """A workflow's versions, newest first, with what changed in each."""
        console = Console()
        if n is not None:
            shown = workflow_versions.detail(fathom_home(), name, n)
            _say(console, shown["text"])
            if shown["diff"]:
                _say(console, f"Changed since version {n - 1}:\n{shown['diff']}")
            return
        for v in workflow_versions.listing(fathom_home(), name):
            source = f"{v['source']} of {v['note']}" if v["note"] else v["source"]
            _say(console, f"{v['n']:>3}  {v['saved']}  ({source})  {'; '.join(v['changes'])}")

    @workflow_app.command("restore")
    @clean_errors
    def restore_cmd(name: str, n: int) -> None:
        """Save an earlier version again, as the newest one (also of a
        deleted workflow)."""
        workflow_versions.restore(fathom_home(), name, n)
        _say(Console(), f"{name} is version {n} again; the versions after it are kept.")

    @workflow_app.command("schedule")
    @clean_errors
    def schedule_cmd(
        name: str,
        cron: str = typer.Argument(..., help='When, as cron: "0 16 * * 5" is Fridays at 16:00.'),
        text: str = typer.Option("", "--input", help="What each run starts with."),
    ) -> None:
        """Run a workflow by itself while `fathom serve` runs."""
        key = workflow_schedules.add(fathom_home(), name, cron, text)
        _say(Console(), f"Saved as {key}. A running `fathom serve` takes it up when it restarts.")

    @workflow_app.command("schedules")
    @clean_errors
    def schedules_cmd() -> None:
        """The workflows on a timer."""
        console = Console()
        found = workflow_schedules.listing(fathom_home())
        if not found:
            _say(console, "No workflow is on a timer. Add one with: fathom workflow schedule NAME CRON")
        for s in found:
            when = f"next {s['next_run']}" if s["enabled"] else "off"
            about = f"  input: {s['input']}" if s["input"] else ""
            _say(console, f"{s['id']}  {s['workflow']}  {s['schedule']}  {when}{about}")
            if s["problem"]:
                _say(console, f"  can't run: {s['problem']}")

    @workflow_app.command("unschedule")
    @clean_errors
    def unschedule_cmd(key: str = typer.Argument(..., help="From `fathom workflow schedules`.")) -> None:
        """Take one schedule away."""
        workflow_schedules.remove(fathom_home(), key)
        _say(Console(), f"Removed {key}. A running `fathom serve` takes it up when it restarts.")

    @workflow_app.command("run")
    @clean_errors
    def run_cmd(
        name: str,
        text: list[str] = typer.Argument(None, help="The workflow's input."),
        dry: bool = typer.Option(
            False, "--dry-run", help="Go through every step as a dry run: nothing goes out."
        ),
        as_json: bool = typer.Option(False, "--json", help="Print the run as JSON."),
    ) -> None:
        """Run a workflow. Each agent step is a model turn (it costs tokens);
        it stops at an approval stop or at a tool that asks you."""
        from fathom.core.session import FathomSession

        home = fathom_home()
        with FathomSession(home) as session, agent_call():
            run = wfm.start(home, session, name, " ".join(text or []), dry=dry)
        if as_json:
            print(json.dumps(run.to_json(), ensure_ascii=False, indent=1))
            return
        _show_run(Console(), run)

    @workflow_app.command("continue")
    @clean_errors
    def continue_cmd(
        run_id: str,
        stop: bool = typer.Option(False, "--stop", help="Stop the run here."),
    ) -> None:
        """Go on with a run that waits for you (or try a failed step again)."""
        from fathom.core.session import FathomSession

        home = fathom_home()
        with FathomSession(home) as session, agent_call():
            run = wfm.resume(home, session, run_id, "stop" if stop else "continue")
        _show_run(Console(), run)

    @workflow_app.command("runs")
    @clean_errors
    def runs_cmd() -> None:
        """The latest runs, newest first."""
        console = Console()
        rows = wfm.runs(fathom_home())
        if not rows:
            _say(console, "No runs yet.")
        for r in rows:
            _say(console, f"{r['started']}  {r['status']:<8}  {r['workflow']}  {r['run_id']}")

    @workflow_app.command("status")
    @clean_errors
    def status_cmd(run_id: str) -> None:
        """Show one run: its steps' replies and what it waits for."""
        _show_run(Console(), wfm.view(fathom_home(), None, run_id))

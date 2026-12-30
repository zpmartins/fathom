"""``fathom`` command line: a thin Typer + Rich wrapper over ``fathom.core``."""

from __future__ import annotations

import contextlib
import functools
import importlib
import json
import re
import signal
import sys
import threading
import uuid
from collections.abc import Callable, Iterator
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table
from rich.text import Text

from fathom import __version__
from fathom.cli.interact import drive, print_warnings, render_interrupt, run_turn
from fathom.core.actions import (
    filter_actions,
    format_item,
    is_hand_edited,
    parse_due_before,
    render_sections,
    scan_actions,
    set_action_done,
)
from fathom.core.attention import attention_data
from fathom.core.backup import BackupError
from fathom.core.capture import (
    Capture,
    CaptureSealed,
    all_captures,
    review_request,
    seal_and_commit,
)
from fathom.core.config import (
    ConfigError,
    fathom_home,
    load_config,
    set_vault,
)
from fathom.core.contacts import load_contacts
from fathom.core.derived import refresh_derived
from fathom.core.graph import (
    build_graph,
    status_mermaid,
    update_status_diagrams,
    write_graph,
)
from fathom.core.importer import ImportError_
from fathom.core.inbox import InboxListError, list_thread, run_inbox
from fathom.core.mcp_hub import McpHub
from fathom.core.registry import (
    new_agent,
)
from fathom.core.routines import discover_routines, routine_thread, run_routine
from fathom.core.scheduler import build_scheduler, scheduled_run, sync_jobs
from fathom.core.search.indexer import SYNC_WAIT_S, open_indexer
from fathom.core.secrets import Secrets
from fathom.core.session import FathomSession, PendingInterrupt
from fathom.core.status_pages import (
    COMMUNITY,
    INITIATIVE,
    PLATFORM,
    PageKind,
    dashboard_data,
    load_portfolio,
    portfolio_rows,
    status_check,
)
from fathom.core.text import fold, split_page
from fathom.core.usage import BudgetExceeded
from fathom.core.vault import Vault, VaultError

app = typer.Typer(help="Fathom: personal knowledge system.", no_args_is_help=True)
agents_app = typer.Typer(help="Manage agents.", no_args_is_help=True)
approvals_app = typer.Typer(
    help="Inspect and edit the approval policy.", no_args_is_help=True
)
config_app = typer.Typer(
    help="Inspect configuration and choose models.", no_args_is_help=True
)
secret_app = typer.Typer(help="Manage secrets (.env).", no_args_is_help=True)
actions_app = typer.Typer(help="Action items.", invoke_without_command=True)
meeting_app = typer.Typer(help="Live meeting capture.", no_args_is_help=True)
mcp_servers_app = typer.Typer(help="MCP servers (mcp.json).", no_args_is_help=True)
systems_app = typer.Typer(help="Corporate systems.", no_args_is_help=True)
routines_app = typer.Typer(help="Routines (prompt files).", no_args_is_help=True)
mcp_app = typer.Typer(
    help="Fathom as an MCP server for other tools (Claude Desktop, IDEs).",
    invoke_without_command=True,
)
app.add_typer(agents_app, name="agents")
app.add_typer(actions_app, name="actions")
app.add_typer(meeting_app, name="meeting")
app.add_typer(approvals_app, name="approvals")
app.add_typer(config_app, name="config")
app.add_typer(secret_app, name="secret")
app.add_typer(mcp_servers_app, name="mcp-servers")
app.add_typer(systems_app, name="systems")
app.add_typer(routines_app, name="routines")
app.add_typer(mcp_app, name="mcp")
notify_app = typer.Typer(
    help="Notices when a scheduled routine needs you.", no_args_is_help=True
)
app.add_typer(notify_app, name="notify")
backup_app = typer.Typer(
    help="Back the vault up to a git remote (config.yaml backup:).",
    no_args_is_help=True,
)
app.add_typer(backup_app, name="backup")
monitoring_app = typer.Typer(
    no_args_is_help=True,
    help="See every agent run in LangSmith. Off until you turn it on.",
)
app.add_typer(monitoring_app, name="monitoring")
plugins_app = typer.Typer(
    help="Plugins: agents and rules for a kind of work (chat, issues and pages, code).",
    no_args_is_help=True,
)
app.add_typer(plugins_app, name="plugins")
code_app = typer.Typer(
    help="Repositories as sources: read local clones into wiki pages (read-only).",
    no_args_is_help=True,
)
app.add_typer(code_app, name="code")
import_app = typer.Typer(
    help="Bring in an existing notes archive (Obsidian, Notion, Markdown).",
    no_args_is_help=True,
)
app.add_typer(import_app, name="import")
garden_app = typer.Typer(
    help="The gardener: a tidy-up of the wiki it proposes and you accept or reject.",
    no_args_is_help=True,
)
app.add_typer(garden_app, name="garden")
drafts_app = typer.Typer(
    help="Replies an agent drafted for you to review and send.", no_args_is_help=True
)
app.add_typer(drafts_app, name="drafts")

_CLEAN_ERRORS = (
    BackupError,
    ImportError_,
    BudgetExceeded,
    ConfigError,
    VaultError,
    ValueError,
    FileExistsError,
    FileNotFoundError,
)


def clean_errors(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Core errors print one red line and exit 1 (no traceback)."""

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except _CLEAN_ERRORS as exc:
            Console(stderr=True).print(
                f"[red]error: {escape(str(exc))}[/]", highlight=False
            )
            raise typer.Exit(1) from None

    return wrapper


def _provider_errors() -> tuple[type[BaseException], ...]:
    """Authentication and connection errors of the installed provider SDKs."""
    errs: list[type[BaseException]] = []
    for mod_name in ("anthropic", "openai"):
        try:
            mod = importlib.import_module(mod_name)
        except ImportError:  # pragma: no cover - both ship with fathom today
            continue
        errs += [mod.AuthenticationError, mod.APIConnectionError]
    return tuple(errs)


_PROVIDER_ERRORS = _provider_errors()


def _model_in_use() -> tuple[str, str | None]:
    """``(what the default model is, the name of its key)``, for an error line."""
    from fathom.core.doctor import _shown_url
    from fathom.core.models import key_env_for

    try:
        cfg = load_config(fathom_home())
        p = cfg.models[cfg.orchestrator.model]
    except Exception:  # noqa: BLE001 - an error line never raises another
        return "the model provider", None
    where = _shown_url(p.base_url) if p.base_url else p.provider
    return where, key_env_for(p)


def _thread_hint(thread_id: str | None) -> None:
    if thread_id is not None:
        Console(stderr=True).print(
            f"thread: {thread_id}  (continue with: fathom chat --thread {thread_id})",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )


@contextlib.contextmanager
def _agent_call(thread_id: str | None = None) -> Iterator[None]:
    """CLI boundary around agent turns: provider auth/connection errors print
    one red line (never the exception text, which may echo request details)
    and exit 1. One-shot commands pass ``thread_id`` so a turn that stops early
    (aborted approval prompt, error) names the thread ``fathom chat`` can continue.
    """
    try:
        yield
    except _PROVIDER_ERRORS as exc:
        _thread_hint(thread_id)
        name = type(exc).__name__
        mod = type(exc).__module__.split(".")[0]
        where, env = _model_in_use()
        if "Authentication" in name:
            fix = (
                f"set it again with: fathom secret set {env}, or change"
                if env
                else "add a key or change"
            )
            msg = (
                f"model provider authentication failed ({mod} {name}): {where}, the "
                f"default model's server, may have refused its key; {fix} the model "
                "with: fathom setup"
            )
        else:
            msg = (
                f"cannot reach the model provider ({mod} {name}); the default model "
                f"is at {where} (fathom doctor --connect checks it)"
            )
        Console(stderr=True).print(
            f"[red]error: {escape(msg)}[/]", highlight=False, soft_wrap=True
        )
        raise typer.Exit(1) from None
    except BaseException:
        _thread_hint(thread_id)
        raise


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"fathom {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool | None = typer.Option(
        None,
        "--version",
        help="Show the version and exit.",
        callback=_version_callback,
        is_eager=True,
    ),
    dummy: bool = typer.Option(
        False,
        "--dummy",
        help="Dummy mode: no model is called and no MCP server is started "
        "(placeholder replies; also FATHOM_DUMMY=1).",
    ),
) -> None:
    """Fathom: personal knowledge system."""
    from fathom.core import dummy as dummy_mode

    if dummy:
        dummy_mode.turn_on()
    _upgrade_home()


def _upgrade_home() -> None:
    """Settings written by 0.1.0 get their new names, once (core/upgrade.py).
    On stderr: ``fathom mcp`` speaks on stdout."""
    from fathom.core import upgrade

    console = Console(stderr=True)
    try:
        lines = upgrade.run(fathom_home())
    except Exception as e:  # noqa: BLE001 - the command itself must still run
        console.print(
            f"The 0.1.0 settings could not be upgraded yet: {e}", markup=False, style="yellow"
        )
        return
    for line in lines:
        console.print(f"Upgraded from 0.1.0: {line}", markup=False, style="dim")


@app.command("connections")
def connections_cmd() -> None:
    """Which MCP server does which job: mail capture, calendar, issues, status
    pages, received files and replies. Settings → Integrations edits them."""
    from fathom.core import connections

    try:
        rows = connections.summary(fathom_home())
    except ConfigError as e:
        raise _fail(str(e)) from None
    for name, title, what in rows:
        Console().print(f"{name:<9} {title:<19} {what or '(not set)'}", markup=False, soft_wrap=True)


def _approvals_path() -> Path:
    return fathom_home() / "approvals.yaml"


def _mcp_hub(home: Path, cfg: Any) -> contextlib.AbstractContextManager[McpHub]:
    """A hub over ``home/mcp.json``, closed on the way out. It masks what the
    session's hub masks (system ``auth`` variables and model keys too)."""
    from fathom.core.doctor import open_hub

    return open_hub(home, cfg)


def _one_shot(text: str, thread_id: str | None = None) -> None:
    console = Console()
    thread_id = thread_id or str(uuid.uuid4())
    with FathomSession() as session, _agent_call(thread_id):
        run_turn(session, console, thread_id, text)


@app.command()
@clean_errors
def prep(
    event: str | None = typer.Argument(
        None,
        help="Calendar event id (fathom agenda lists them); default: the next one.",
    ),
    ai: bool = typer.Option(
        False,
        "--ai",
        help="Ask the agent for a written brief instead (one agent turn).",
    ),
) -> None:
    """What to know before a meeting: who is coming, their open to-dos, the
    last meetings with them and the goals involved.

    Read from today's agenda cache and the vault; no model is called unless
    --ai is given or the event is not on today's agenda."""
    from fathom.core.agenda import find_event, load_agenda
    from fathom.core.prep import build_prep, render

    home = fathom_home()
    console = Console()
    found = None
    if event is None:
        agenda = load_agenda(home, date.today())
        now = datetime.now().strftime("%H:%M")
        upcoming = [
            e for e in (agenda.events if agenda else []) if (e.end or e.start) > now
        ]
        if not upcoming:
            raise _fail(
                "no meeting left on today's agenda (fathom agenda --refresh reads it)"
            )
        found = upcoming[0]
    elif not ai:
        found = find_event(home, event)
    if found is not None and not ai:
        cfg = load_config(home)
        prep_ = build_prep(Vault(cfg.vault), found)
        console.print(render(prep_), markup=False, highlight=False)
        return
    target = event or (found.id if found else "")
    _one_shot(
        f"Prepare a brief for calendar event {target}: attendees (with their people "
        "pages), the status of related initiatives and platforms, open actions, "
        "and our last meeting with them."
    )


# -- setup ------------------------------------------------------------------


@app.command()
@clean_errors
def init(
    vault: Path | None = typer.Option(None, "--vault", help="Vault folder."),
) -> None:
    """Create the config (and vault git repo)."""
    home = fathom_home()
    if vault is not None:
        set_vault(home, vault.expanduser())
    cfg = load_config(home)
    Vault(cfg.vault).init()
    typer.echo(f"Vault ready at {cfg.vault}")
    from fathom.cli.setup import offer_setup

    offer_setup(home)


@app.command()
@clean_errors
def demo(
    vault: Path = typer.Option(
        Path("~/FathomDemo"),
        "--vault",
        help="New (or empty) folder for the demo vault.",
    ),
) -> None:
    """Fill a new vault with a made-up company to try Fathom with (no model needed).

    Creates people, initiatives, platforms, meetings and action items for
    Brightwater Labs, a fictional ocean-buoy maker, plus chat threads, an
    approval and a question waiting for you, a custom agent, a routine and
    example MCP servers. Points this Fathom home's config at the new vault.
    """
    from fathom.core.demo import seed_demo

    home = fathom_home()
    previous = None
    with contextlib.suppress(Exception):
        previous = load_config(home).vault
    console = Console()
    console.print("Creating the Brightwater Labs demo…", markup=False, highlight=False)
    r = seed_demo(home, vault)
    console.print(
        f"Demo vault: {r.vault} ({r.pages} pages, {r.commits} commits)\n"
        f"Chat threads: {len(r.threads)}, {r.waiting} waiting for you\n"
        f"Added: agent release-scribe, routine friday-wins, MCP servers github and "
        f"tracker (off), evaluation questions (fathom eval), "
        f"a code repository for Tidepool (fathom code list)",
        markup=False,
        highlight=False,
        soft_wrap=True,
    )
    for note in r.notes:
        console.print(f"  note: {note}", markup=False, highlight=False)
    if previous is not None and previous.expanduser() != r.vault:
        console.print(
            f"config.yaml now points at the demo vault. To go back: "
            f"fathom init --vault {previous}",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )
    console.print(
        "Next: fathom serve, then open the address it prints. Chat replies need a "
        "model: fathom setup (or Settings → Keys & models → Set up a model).",
        markup=False,
        highlight=False,
        soft_wrap=True,
    )


# -- agent-driven commands ----------------------------------------------------


def _stdin_is_tty() -> bool:
    return sys.stdin.isatty()


def _pending_label(p: PendingInterrupt) -> str:
    """``<tool>`` for an approval, the question text, or the note to confirm."""
    if p.kind == "question":
        return "; ".join(str(q) for q in p.payload.get("questions", [])) or "question"
    if p.kind == "note":
        return f"note on [[{p.payload.get('page')}]]"
    if p.kind == "limit":
        return "token limit: " + "; ".join(str(x) for x in p.payload.get("limits", []))
    return str(p.payload.get("tool"))


def _offer_pending(
    session: FathomSession, console: Console, skip: str, ask: bool
) -> None:
    """List threads waiting for the owner and tasks due; when ``ask``, print the
    summary line and offer to answer the waiting threads now.

    Each accepted thread is resumed through the shared interrupt loop.
    """
    pending = [p for p in session.pending_threads() if p.thread_id != skip]
    try:
        data = attention_data(
            session.vault, pending, date.today(), redact=session.redact
        )
        due = data["tasks_due"]
        questions, approvals = len(data["questions"]), len(data["approvals"])
    except Exception as e:  # noqa: BLE001 - a vault scan error must not stop chat
        Console(stderr=True).print(
            f"warning: could not list tasks due: {e}", markup=False, soft_wrap=True
        )
        due = []
        questions = sum(p.kind in ("question", "note", "limit") for p in pending)
        approvals = len(pending) - questions
    if not pending and not due:
        return
    if pending:
        console.print("Pending items:", markup=False, highlight=False)
    for p in pending:
        console.print(
            session.redact(f"  {p.thread_id}: {_pending_label(p)}"),
            markup=False,
            highlight=False,
            soft_wrap=True,
        )
    if due:
        console.print("Tasks due:", markup=False, highlight=False)
    for item in due:
        console.print(
            f"  {format_item(item)}", markup=False, highlight=False, soft_wrap=True
        )
    if not ask:
        return
    summary = (
        f"{questions} questions, {approvals} approvals, "
        f"{len(due)} tasks due — answer now? [Y/n]"
    )
    answer = typer.prompt(summary, default="", show_default=False)
    if answer.strip().lower() not in ("", "y", "yes"):
        return
    for p in pending:
        console.print(f"-- {p.thread_id}", markup=False, highlight=False)
        value = render_interrupt(console, p)
        drive(session, console, session.resume(p.thread_id, value), p.thread_id)


@app.command()
@clean_errors
def chat(
    thread: str | None = typer.Option(None, "--thread", help="Continue a thread."),
    no_input: bool = typer.Option(
        False, "--no-input", help="Do not offer to answer pending items."
    ),
) -> None:
    """Interactive chat with the orchestrator (/exit or /quit to quit)."""
    console = Console()
    thread_id = thread or str(uuid.uuid4())
    with FathomSession() as session:
        console.print(
            f"thread: {thread_id}  (continue with: fathom chat --thread {thread_id})",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )
        with _agent_call():
            _offer_pending(
                session, console, thread_id, ask=not no_input and _stdin_is_tty()
            )
            pending = session.pending(thread_id)
            if pending is not None:
                value = render_interrupt(console, pending)
                drive(session, console, session.resume(thread_id, value), thread_id)
            while True:
                try:
                    line = typer.prompt("you", default="", show_default=False).strip()
                except typer.Abort:
                    break
                if line in ("/exit", "/quit"):
                    break
                if line:
                    run_turn(session, console, thread_id, line)


@app.command()
@clean_errors
def run(
    name: str = typer.Argument(..., help="Routine name."),
    no_input: bool = typer.Option(
        False,
        "--no-input",
        help="Never prompt: stop at the first approval or question (for cron).",
    ),
) -> None:
    """Run a routine now (answers approvals inline when run in a terminal)."""
    home = fathom_home()
    routines = discover_routines(home)
    routine = routines.get(name)
    if routine is None:
        raise _fail(
            f"unknown routine '{name}'; available: {', '.join(routines) or 'none'}"
        )
    console = Console()
    interactive = not no_input and _stdin_is_tty()
    thread_id = routine_thread(name)
    if name == "inbox":
        _run_inbox(console, interactive)
        return
    with FathomSession(home) as session, _agent_call(thread_id):
        result = run_routine(session, routine)
        if interactive:
            drive(session, console, result, thread_id)
            return
        print_warnings(Console(stderr=True), result)
        if result.interrupt is not None:
            console.print(
                f"Routine '{name}' is waiting for approval; answer it in fathom chat.",
                markup=False,
                highlight=False,
                soft_wrap=True,
            )
        elif result.reply:
            console.print(result.reply, markup=False, highlight=False, soft_wrap=True)


@app.command("dry-run")
@clean_errors
def dry_run_cmd(
    message: list[str] = typer.Argument(
        None, help="What the agent should do, as you would ask it in chat."
    ),
    agent: str = typer.Option(
        "", "--agent", "-a", help="The agent to try (default: Fathom itself)."
    ),
    routine: str = typer.Option(
        "", "--routine", help="Try a routine's prompt instead of a message."
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the report as JSON."),
) -> None:
    """Try an agent without letting it act: see what it would read, call and
    write. Built-in reads of the vault run; every other call is only
    recorded with what a real run would do (run, ask you, or block). Nothing
    is written or sent and nothing waits for you. The model is called, so a
    dry run costs tokens like a chat turn."""
    from fathom.core import dry_run

    home = fathom_home()
    text = " ".join(message or []).strip()
    if routine:
        if text:
            raise _fail("give a message or --routine, not both")
        found = discover_routines(home).get(routine)
        if found is None:
            raise _fail(f"unknown routine '{routine}'")
        text = f"Routine '{found.name}' ({date.today().isoformat()}):\n\n{found.prompt}"
    with FathomSession(home) as session, _agent_call():
        try:
            report = dry_run.run(
                session,
                text,
                agent or None,
                known_agents=lambda: dry_run.enabled_agents(home),
            )
        except dry_run.DryRunError as e:
            raise _fail(str(e)) from None
    if as_json:
        print(json.dumps(report.to_json(), ensure_ascii=False, indent=1))
        return
    console = Console()
    mark = {
        "read": "read ",
        "handoff": "handed on ",
        "run": "would run ",
        "ask": "would ask ",
        "block": "blocked ",
    }
    for st in report.steps:
        kind = st.kind
        why = f"  ({st.reason})" if st.reason and kind in ("ask", "block") else ""
        console.print(
            f"{mark[kind]:<11}{st.agent} · {st.tool} {st.args}{why}",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )
    if report.more:
        console.print(f"... and {report.more} more calls", markup=False)
    c = report.counts()
    console.print(
        f"Dry run: {c['read']} read, {c['run']} would run, {c['ask']} would ask you, "
        f"{c['block']} blocked. Nothing was written or sent.",
        markup=False,
        highlight=False,
    )
    for w in report.warnings:
        Console(stderr=True).print(w, markup=False, highlight=False)
    if report.reply:
        console.print("\nReply:", markup=False)
        console.print(report.reply, markup=False, highlight=False, soft_wrap=True)


def _run_inbox(console: Console, interactive: bool) -> None:
    """``fathom run inbox``: one thread per email; exit 1 only if listing fails."""

    def answer(p: PendingInterrupt) -> dict:
        console.print(f"-- {p.thread_id}", markup=False, highlight=False)
        return render_interrupt(console, p)

    with FathomSession() as session, _agent_call(list_thread(date.today())):
        try:
            result = run_inbox(session, on_interrupt=answer if interactive else None)
        except InboxListError as e:
            raise _fail(f"could not list the inbox: {e}") from None
    print_warnings(Console(stderr=True), result.warnings)
    console.print(
        f"Inbox: {result.handled} handled, {result.waiting} waiting for you, "
        f"{result.failed} failed.",
        markup=False,
        highlight=False,
    )


@app.command()
@clean_errors
def serve(
    port: int = typer.Option(8765, "--port", help="Web UI port."),
    host: str = typer.Option(
        "127.0.0.1",
        "--host",
        help="Web UI address: 127.0.0.1, localhost or ::1. Fathom answers only "
        "the computer it runs on (in Docker the image listens on 0.0.0.0 and "
        "compose publishes the port on the host's 127.0.0.1).",
    ),
    no_web: bool = typer.Option(False, "--no-web", help="Run the routines only."),
    dummy: bool = typer.Option(
        False,
        "--dummy",
        help="Dummy mode: no model is called and no MCP server is started.",
    ),
) -> None:
    """Run the scheduled routines and the web UI until Ctrl-C."""
    from fathom.core import dummy as dummy_mode

    if dummy:
        dummy_mode.turn_on()
    home = fathom_home()
    run = functools.partial(scheduled_run, home)
    scheduler = build_scheduler(home, run)
    console = Console()
    web = None
    if not no_web:
        from fathom.web.auth import MCP_TOKEN_FILE, TOKEN_FILE, load_or_create_token
        from fathom.web.local_only import listen_address_ok
        from fathom.web.server import WebServer, browser_url

        if not listen_address_ok(host):
            raise _fail(
                f"--host {host}: Fathom answers only the computer it runs on. "
                "Use 127.0.0.1 (the default), localhost or ::1, and set web.host "
                "in config.yaml to one of them."
            )
        token = load_or_create_token(home)
        from fathom.core.mcp_server import http_enabled
        from fathom.core.settings_guard import note_web_server

        # Agents are kept off the address actually served, not only config's.
        note_web_server(host, port)

        mcp_token = (
            load_or_create_token(home, MCP_TOKEN_FILE)
            if http_enabled(load_config(home))
            else None
        )

        def reschedule() -> bool:
            try:
                sync_jobs(scheduler, home, run)
            except Exception as e:  # noqa: BLE001 - the change is saved; log only
                Console(stderr=True).print(
                    f"could not reschedule routines: {e}", markup=False
                )
                return False
            return True

        web = WebServer(
            home,
            token,
            host,
            port,
            on_routines_changed=reschedule,
            mcp_token=mcp_token,
        )
        try:
            web.start()
        except RuntimeError as e:
            raise _fail(str(e)) from None
        if _stdout_is_terminal():
            shown = browser_url(host, port, token)
        else:
            # Logs (``docker compose logs``, journald) outlive the terminal:
            # keep the token out of them.
            shown = (
                browser_url(host, port, "").removesuffix("#token=")
                + f" (token: {TOKEN_FILE} in the Fathom home)"
            )
        console.print(
            f"Web UI: {shown}",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )
        if mcp_token:
            console.print(
                "MCP server: "
                f"{browser_url(host, port, '').removesuffix('/#token=')}/mcp"
                " (bearer token: fathom mcp token)",
                markup=False,
                highlight=False,
                soft_wrap=True,
            )
    if dummy_mode.enabled():
        console.print(
            f"{dummy_mode.NOTE} Replies are placeholders.",
            markup=False,
            highlight=False,
        )
    scheduler.start(paused=True)
    jobs = scheduler.get_jobs()
    if not jobs:
        console.print(
            "No routines are scheduled; set `schedule:` under `routines:` "
            "in config.yaml.",
            markup=False,
            highlight=False,
        )
    for job in jobs:
        console.print(
            f"{job.name}  next run {job.next_run_time.isoformat(timespec='minutes')}",
            markup=False,
            highlight=False,
        )
    console.print("Ctrl-C to stop.", markup=False, highlight=False)
    _serve_until_interrupted(scheduler, web=web)


def _stdout_is_terminal() -> bool:
    return sys.stdout.isatty()


def _serve_until_interrupted(
    scheduler: Any, stop: threading.Event | None = None, web: Any = None
) -> None:
    """Resume the (paused) scheduler; block until Ctrl-C or SIGTERM.

    Both start nothing new, then wait for a running turn or routine to finish,
    so its session commits (``(incomplete)`` included) and no edits are left
    dirty. The terminal says what is being waited for, and a second Ctrl-C
    quits without waiting (``fathom.cli.stopping``).
    ``stop`` is the event the SIGTERM handler sets (a test sets it directly).
    """
    from fathom.cli.stopping import CtrlC, stop_serving

    stop = stop if stop is not None else threading.Event()
    previous = signal.signal(signal.SIGTERM, lambda _signum, _frame: stop.set())
    ctrl_c = CtrlC()
    try:
        try:
            ctrl_c.install()
            scheduler.resume()
            stop.wait()
            ctrl_c.stopping = True
        except KeyboardInterrupt:
            pass
        finally:
            ctrl_c.stopping = True
            signal.signal(signal.SIGTERM, previous)
            console = Console()
            stop_serving(
                scheduler,
                web,
                functools.partial(
                    console.print, markup=False, highlight=False, soft_wrap=True
                ),
                can_press=_stdout_is_terminal(),
            )
    finally:
        ctrl_c.restore()


@routines_app.command("list")
@clean_errors
def routines_list() -> None:
    """List the routines with their schedule, enabled flag and description."""
    home = fathom_home()
    cfg = load_config(home)
    routines = discover_routines(home)
    table = Table("name", "schedule", "enabled", "description")
    for name, r in routines.items():
        rc = cfg.routines.get(name)
        table.add_row(
            Text(name),
            Text((rc.schedule if rc else None) or "-"),
            "no" if rc is not None and not rc.enabled else "yes",
            Text(r.description or "-"),
        )
    console = Console()
    console.print(table)
    for name in sorted(set(cfg.routines) - set(routines)):
        console.print(
            f"[yellow]warning: config.yaml names routine '{escape(name)}' "
            f"but there is no routines/{escape(name)}.md[/]",
            highlight=False,
            soft_wrap=True,
        )


@app.command()
@clean_errors
def ingest(
    path: Path = typer.Argument(..., exists=True, dir_okay=False),
    kind: str = typer.Option("docs", "--kind"),
) -> None:
    """Copy a file into the vault's raw/ and have the librarian ingest it.

    An image (png, jpg, gif, webp) is first described by the model of
    ``images.model`` (F-032); the librarian ingests the description."""
    console = Console()
    with FathomSession() as session:
        dest = session.vault.ingest_file(path, kind)
        vpath = session.vault.virtual_path(dest)
        console.print(f"saved {vpath}", markup=False, highlight=False)
        target = _describe_image(session, dest, console) or vpath
        thread_id = str(uuid.uuid4())
        with _agent_call(thread_id):
            run_turn(session, console, thread_id, f"ingest {target}")


def _describe_image(session: FathomSession, dest: Path, console: Console) -> str | None:
    """The ``/vault/...`` path of the description of an image, or ``None``
    (not an image, describing is off, or it failed: the image is kept)."""
    from fathom.core import images
    from fathom.core.models import chat_model_for
    from fathom.core.tracing import traced

    if not images.is_image(dest) or not session.cfg.images.describe:
        return None
    profile = session.cfg.images.model or session.cfg.orchestrator.model
    try:
        with _agent_call(), traced(session.home):
            model = chat_model_for(
                session.cfg, profile, Secrets(session.home), session.home
            )
            out = images.describe_file(model, dest, profile)
    except (ValueError, KeyError) as e:
        console.print(
            f"[yellow]the image was not described: {escape(str(e))}[/]",
            highlight=False,
        )
        return None
    vpath = session.vault.virtual_path(out)
    console.print(f"described it in {vpath}", markup=False, highlight=False)
    return vpath


@app.command()
@clean_errors
def clip(
    url: str = typer.Argument(..., help="The page's http:// or https:// address."),
    ingest_now: bool = typer.Option(
        True, "--ingest/--no-ingest", help="Have the librarian file it now."
    ),
) -> None:
    """Save a web page as a source in raw/web/ (and have the librarian file it)."""
    from fathom.core.clipper import clip as clip_page
    from fathom.core.clipper import ingest_request
    from fathom.core.redaction import secret_values

    console = Console()
    home = fathom_home()
    cfg = load_config(home)
    vault = Vault(cfg.vault)
    got = clip_page(
        vault,
        url,
        allow_private=cfg.clip.allow_private,
        secret_values=secret_values(home),
    )
    console.print(
        f"saved {got.path}: {got.title} ({got.chars} characters)",
        markup=False,
        highlight=False,
        soft_wrap=True,
    )
    if not ingest_now:
        return
    with FathomSession() as session:
        thread_id = str(uuid.uuid4())
        with _agent_call(thread_id):
            run_turn(session, console, thread_id, ingest_request(got.path))


@app.command()
@clean_errors
def slides(
    page: str = typer.Argument(..., help="The page: a name or a wiki/... path."),
    out: Path | None = typer.Option(
        None, "--out", "-o", dir_okay=False, help="Write the deck to this file."
    ),
) -> None:
    """A page as a slide deck (Marp Markdown; no model)."""
    from fathom.core.slides import page_slides

    cfg = load_config(fathom_home())
    vault = Vault(cfg.vault)
    rel = _page_path(vault, page)
    deck = page_slides((vault.root / rel).read_text(encoding="utf-8"), rel)
    if out is None:
        print(deck, end="")
        return
    out.write_text(deck, encoding="utf-8")
    Console().print(
        f"wrote {out} ({deck.count(chr(10) + '---' + chr(10)) - 1} slides); open it "
        "with Marp to show or export it",
        markup=False,
        highlight=False,
    )


def _page_path(vault: Vault, page: str) -> str:
    """The vault path of a wiki page named by path, file name or title."""
    page = page.strip().removeprefix("/vault/")
    cand = page if page.endswith(".md") else page + ".md"
    p = vault.root / cand
    root = (vault.root / "wiki").resolve()
    if cand.startswith("wiki/") and p.is_file() and p.resolve().is_relative_to(root):
        return cand
    want = fold(PurePosixPath(page).stem if page.endswith(".md") else page)
    for f in sorted((vault.root / "wiki").rglob("*.md")):
        if f.is_symlink():
            continue
        if fold(f.stem) == want:
            return f.relative_to(vault.root).as_posix()
        try:
            title = split_page(f.read_text(encoding="utf-8"))[0].get("title")
        except OSError:
            continue
        if title and fold(str(title)) == want:
            return f.relative_to(vault.root).as_posix()
    raise FileNotFoundError(f"no wiki page '{page}'")


@app.command()
@clean_errors
def ask(question: str = typer.Argument(...)) -> None:
    """One-shot question."""
    _one_shot(question)


@app.command()
@clean_errors
def lint() -> None:
    """Run the wiki health check."""
    _one_shot("run lint")


@app.command()
@clean_errors
def health(
    weeks: int = typer.Option(8, "--weeks", min=0, max=52, help="Weeks of history."),
    as_json: bool = typer.Option(False, "--json", help="Print the report as JSON."),
) -> None:
    """How well the wiki is kept: citations, links, index, freshness (no model)."""
    from fathom.core.evals import latest_run
    from fathom.core.health import render, wiki_health

    home = fathom_home()
    cfg = load_config(home)
    report = wiki_health(Vault(cfg.vault), weeks=weeks)
    last = latest_run(home)
    if as_json:
        print(json.dumps({**report.as_json(), "eval": last}, ensure_ascii=False))
        return
    out = Console()
    out.print(render(report), markup=False, highlight=False, soft_wrap=True)
    if last:
        out.print(
            f"Last evaluation ({last['started']}): passed {last['passed']} of "
            f"{last['total']}",
            markup=False,
            highlight=False,
        )


@app.command()
@clean_errors
def themes(
    write: bool = typer.Option(
        False, "--write", help="Save the theme pages and the index (one commit)."
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the themes as JSON."),
) -> None:
    """What runs across the wiki: themes from the graph of its pages (no model)."""
    from fathom.core import themes as th

    cfg = load_config(fathom_home())
    vault = Vault(cfg.vault)
    run = th.refresh(vault) if write else th.find_themes(vault)
    if as_json:
        print(json.dumps(run.as_json(), ensure_ascii=False))
        return
    out = Console()
    if not run.themes:
        out.print("No themes yet: the pages do not link enough to each other.")
    for t in run.themes:
        out.print(
            f"{t.title} ({t.path}): {len(t.members)} pages; central: "
            + ", ".join(t.central),
            markup=False,
            highlight=False,
            soft_wrap=True,
        )
    for rel in run.faded:
        out.print(f"Faded: {rel}", markup=False, highlight=False)
    if write:
        out.print(
            f"Saved {len(run.written)} pages"
            + (f" (commit {run.commit[:8]})." if run.commit else "."),
            markup=False,
        )
    elif run.themes:
        out.print("Save them with: fathom themes --write", markup=False)


@app.command()
@clean_errors
def claims(
    page: str | None = typer.Option(
        None, "--page", help="Only this page (file name or title)."
    ),
    check: bool = typer.Option(
        False, "--check", help="Only what looks wrong: no source, no date, old, ..."
    ),
    as_of: str | None = typer.Option(
        None, "--as-of", help="The facts the wiki held on this day (YYYY-MM-DD)."
    ),
    as_json: bool = typer.Option(False, "--json", help="Print as JSON."),
) -> None:
    """The wiki's facts: claim lines with their source and as-of date (no model)."""
    from datetime import date as _date

    from fathom.core.claims import (
        claims_as_of,
        claims_report,
        render_claims,
        render_findings,
    )

    if check and as_of:
        raise typer.BadParameter("use --check or --as-of, not both")
    day = None
    if as_of:
        try:
            day = _date.fromisoformat(as_of)
        except ValueError:
            raise typer.BadParameter(f"{as_of!r} is not a YYYY-MM-DD date") from None
    cfg = load_config(fathom_home())
    try:
        report = claims_report(Vault(cfg.vault), page=page)
    except KeyError:
        raise typer.BadParameter(f"no page named {page!r}") from None
    findings = report.findings
    found = report.claims
    if day is not None:
        found = claims_as_of(found, day)
    if report.page is not None:
        found = [c for c in found if c.page == report.page]
    if as_json:
        body: dict = {"findings": [f.as_json() for f in findings]}
        if not check:
            body["claims"] = [c.as_json() for c in found]
        print(json.dumps(body, ensure_ascii=False))
        if check and findings:
            raise typer.Exit(1)
        return
    out = Console()
    text = render_findings(findings) if check else render_claims(found)
    out.print(text, markup=False, highlight=False, soft_wrap=True)
    if check and findings:
        raise typer.Exit(1)


@code_app.command("sync")
@clean_errors
def code_sync(
    names: list[str] = typer.Argument(None, help="Repositories (default: all)."),
    full: bool = typer.Option(
        False, "--full", help="Rewrite every module page, changed or not."
    ),
    explain: bool = typer.Option(
        False,
        "--explain",
        help="Then have the code-analyst agent write 'What it does' (calls the model).",
    ),
    as_json: bool = typer.Option(False, "--json", help="Print as JSON."),
) -> None:
    """Read the repositories (no model) and write their wiki pages."""
    from fathom.core import code

    home = fathom_home()
    cfg = load_config(home)
    if not cfg.code.repos:
        raise _fail("no repositories. Bind one: fathom code add PATH --platform NAME")
    results = code.sync_all(home, cfg, names or None, full=full, mask=code.masker(home))
    failed = [(n, r) for n, r in results if isinstance(r, str)]
    done = [r for _, r in results if not isinstance(r, str)]
    if as_json:
        print(
            json.dumps(
                {
                    "synced": [r.as_json() for r in done],
                    "errors": [{"name": n, "error": e} for n, e in failed],
                },
                ensure_ascii=False,
            )
        )
    else:
        out = Console()
        for r in done:
            if r.unchanged:
                line = f"{r.name}: nothing changed since {r.sha[:12]}" + (
                    "; analysis brought up to date with the wiki" if r.analysis else ""
                )
            else:
                line = (
                    f"{r.name}: read {r.sha[:12]}, {r.modules} modules; "
                    f"{len(r.written)} pages written, {len(r.removed)} marked removed"
                )
            out.print(line, markup=False, highlight=False, soft_wrap=True)
        for n, e in failed:
            out.print(f"{n}: {e}", markup=False, highlight=False, soft_wrap=True)
    if explain:
        todo = [r for r in done if r.explain]
        if todo:
            from fathom.core.plugins import enabled

            if "code" not in enabled(home):
                raise _fail(
                    "--explain needs the code plugin: fathom plugins enable code"
                )
            with FathomSession() as session:
                console = Console()
                for r in todo:
                    thread_id = str(uuid.uuid4())
                    with _agent_call(thread_id):
                        run_turn(
                            session,
                            console,
                            thread_id,
                            "Ask the code-analyst agent to do this: "
                            + code.explain_prompt(r),
                        )
    if failed:
        raise typer.Exit(1)


@app.command("eval")
@clean_errors
def eval_cmd(
    file: Path | None = typer.Option(
        None,
        "--file",
        dir_okay=False,
        help="Question file (default <home>/evals.yaml).",
    ),
    demo_set: bool = typer.Option(
        False, "--demo", help="Use the bundled questions about the demo vault."
    ),
    only: list[str] = typer.Option(
        [], "--only", help="Run only this question id (repeatable)."
    ),
    check: bool = typer.Option(
        False, "--check", help="Only check the question file; ask nothing."
    ),
) -> None:
    """Ask the evaluation questions and score the answers (calls the model).

    Exits with status 1 when a question fails, so a script can tell."""
    from fathom.core.evals import (
        DEMO_SET,
        EVALS_FILE,
        EvalError,
        load_questions,
        run_eval,
        save_run,
        summary,
    )

    home = fathom_home()
    path = DEMO_SET if demo_set else (file or home / EVALS_FILE)
    try:
        questions = load_questions(path)
    except EvalError as e:
        raise _fail(
            f"{e}. Write one (see `fathom eval --demo` and docs/features/"
            "F-024-wiki-health.md), or pass --file."
        ) from None
    if only:
        wanted = set(only)
        unknown = wanted - {q.id for q in questions}
        if unknown:
            raise _fail(f"unknown question id: {', '.join(sorted(unknown))}")
        questions = [q for q in questions if q.id in wanted]
    out = Console()
    if check:
        out.print(
            f"{path}: {len(questions)} questions, all valid",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )
        return
    with FathomSession() as session:

        def ask(text: str) -> tuple[str, str | None]:
            thread_id = str(uuid.uuid4())
            with _agent_call(thread_id):
                result = session.send(thread_id, text)
            if result.interrupt is not None:
                return result.reply or "", (
                    f"waiting for you in thread {thread_id} "
                    f"({_pending_label(result.interrupt)})"
                )
            return result.reply or "", None

        def show(r: dict[str, Any]) -> None:
            mark = "pass" if r["passed"] else "FAIL"
            why = [k for k, ok in r["checks"].items() if not ok]
            extra = f" ({', '.join(why)})" if why else ""
            if r.get("stopped"):
                extra = f" (stopped: {r['stopped']})"
            out.print(
                f"{mark}  {r['id']} [{r['category']}]{extra}",
                markup=False,
                highlight=False,
                soft_wrap=True,
            )

        run = run_eval(session.vault, questions, ask, file=str(path), on_result=show)
    saved = save_run(home, run)
    out.print(summary(run), markup=False, highlight=False, soft_wrap=True)
    out.print(f"saved {saved}", markup=False, highlight=False, soft_wrap=True)
    if run.passed < len(run.results):
        raise typer.Exit(1)


@app.command()
@clean_errors
def search(
    query: str = typer.Argument(..., help="What to look for."),
    type: str | None = typer.Option(None, "--type", help="Page type filter."),
    initiative: str | None = typer.Option(
        None, "--initiative", help="Initiative filter."
    ),
    platform: str | None = typer.Option(None, "--platform", help="Platform filter."),
    person: str | None = typer.Option(None, "--person", help="Person filter."),
    since: str | None = typer.Option(
        None, "--since", help="Only pages from YYYY-MM-DD."
    ),
    limit: int = typer.Option(10, "--limit", help="Maximum results."),
    community: str | None = typer.Option(
        None, "--community", help="Community (guild) filter."
    ),
    until: str | None = typer.Option(
        None, "--until", help="Only pages dated up to YYYY-MM-DD."
    ),
    recent: bool = typer.Option(
        False, "--recent", help="Favour the newest pages strongly."
    ),
) -> None:
    """Search the wiki (hybrid, with keyword fallback), ranked by links and time."""
    home = fathom_home()
    cfg = load_config(home)
    indexer = open_indexer(cfg, Vault(cfg.vault), Secrets(home))
    try:
        indexer.sync(wait_s=SYNC_WAIT_S)
        result = indexer.search(
            query,
            limit,
            type=type,
            initiative=initiative,
            platform=platform,
            person=person,
            since=since,
            community=community,
            until=until,
            recent=recent,
        )
    finally:
        indexer.close()
    console = Console()
    if result.mode == "keyword" and result.note:
        console.print(
            f"(keyword search: {result.note})",
            style="dim",
            markup=False,
            highlight=False,
        )
    if not result.hits:
        console.print("No results.", markup=False, highlight=False)
    for h in result.hits:
        console.print(
            f"- [[{h.stem}]] ({h.type}) — {h.snippet}",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )


@app.command()
@clean_errors
def reindex(
    full: bool = typer.Option(False, "--full", help="Rebuild the index from scratch."),
) -> None:
    """Bring the search index in line with the wiki."""
    home = fathom_home()
    cfg = load_config(home)
    indexer = open_indexer(cfg, Vault(cfg.vault), Secrets(home))
    try:
        report = indexer.sync(full=full)
    finally:
        indexer.close()
    if report.error:
        Console(stderr=True).print(
            f"[red]error: {escape(report.error)}[/]", highlight=False, soft_wrap=True
        )
        raise typer.Exit(1)
    line = (
        f"indexed {report.files_indexed} files, removed {report.files_removed}, "
        f"embedded {report.chunks_embedded} chunks"
    )
    if report.rebuilt:
        line += " (full rebuild)"
    Console().print(line, markup=False, highlight=False, soft_wrap=True)


@app.command()
@clean_errors
def graph(
    focus: str | None = typer.Option(
        None,
        "--focus",
        help="Also print the mermaid diagram of this initiative, platform or community.",
    ),
) -> None:
    """Rebuild the network graph (graph/ and status-page diagrams)."""
    cfg = load_config(fathom_home())
    vault = Vault(cfg.vault)
    with vault.lock():
        vault.commit_owner_edits()
        g = build_graph(vault)
        if focus is not None:
            pf = load_portfolio(vault)
            page = pf.initiative(focus) or pf.platform(focus) or pf.community(focus)
            focus = page.stem if page else focus
        if focus is not None and fold(focus) not in g:
            Console(stderr=True).print(
                f"[red]error: unknown initiative, platform or community "
                f"'{escape(focus)}'[/]",
                highlight=False,
                soft_wrap=True,
            )
            raise typer.Exit(1)
        changed = write_graph(vault, g) + update_status_diagrams(vault, g)
        if changed:
            vault.commit("fathom: graph")
    out = Console()
    out.print(f"graph: {len(g)} nodes, {g.number_of_edges()} edges", markup=False)
    if focus is not None:
        out.print(status_mermaid(g, focus), markup=False, highlight=False)


# -- actions ------------------------------------------------------------------


def _fail(msg: str) -> typer.Exit:
    Console(stderr=True).print(
        f"[red]error: {escape(msg)}[/]", highlight=False, soft_wrap=True
    )
    return typer.Exit(1)


@actions_app.callback()
@clean_errors
def actions(
    ctx: typer.Context,
    initiative: str | None = typer.Option(
        None, "--initiative", help="Only this initiative."
    ),
    platform: str | None = typer.Option(None, "--platform", help="Only this platform."),
    owner: str | None = typer.Option(None, "--owner", help="Only this owner."),
    due_before: str | None = typer.Option(
        None, "--due-before", help="Only items due before YYYY-MM-DD."
    ),
    community: str | None = typer.Option(
        None, "--community", help="Only this community (guild)."
    ),
) -> None:
    """Print the open action items, grouped like wiki/actions.md."""
    if ctx.invoked_subcommand is not None:
        return
    vault = Vault(load_config(fathom_home()).vault)
    cutoff = parse_due_before(due_before, "--due-before")
    all_items = scan_actions(vault)
    items = filter_actions(
        all_items, initiative, platform, owner, cutoff, community=community
    )
    if is_hand_edited(vault):
        Console(stderr=True).print(
            "warning: wiki/actions.md was hand-edited, but it is generated; "
            "edit the source lines instead (it will be regenerated).",
            markup=False,
        )
    Console().print(
        render_sections(items, date.today(), all_items), markup=False, highlight=False
    )


@app.command("one-on-one")
@clean_errors
def one_on_one_cmd(
    person: str | None = typer.Argument(
        None, help="Their name or page; left out, list the people you meet often."
    ),
) -> None:
    """Prepare a 1:1: what they owe you, what you owe them, last time and an agenda."""
    from fathom.core.one_on_one import DAYS, MIN_MEETINGS, build, frequent, markdown

    cfg = load_config(fathom_home())
    vault = Vault(cfg.vault)
    if person is None:
        found = frequent(vault, cfg.me)
        if not found:
            print(
                f"Nobody you met {MIN_MEETINGS} or more times in the last {DAYS} days "
                "(add one_on_one: true to a person page to list them)."
            )
            return
        for p in found:
            last = f", last {p['last']}" if p["last"] else ""
            print(f"{p['title']}  ({p['meetings']} meetings{last})")
        return
    view = build(vault, person, cfg.me)
    print(markdown(view), end="")
    if not view.knows_me:
        print("\n(Add me: [Your Name] to config.yaml to see what you owe them.)")


@actions_app.command("waiting")
@clean_errors
def actions_waiting(
    nudge: bool = typer.Option(
        False, "--nudge", help="Also print a follow-up message for each person."
    ),
) -> None:
    """What others owe you: open to-dos owned by anyone but you (me: in config.yaml)."""
    from fathom.core.waiting_on import nudge_text, waiting_on

    cfg = load_config(fathom_home())
    if not cfg.me:
        raise _fail(
            "config.yaml does not say who you are: add me: [Your Name] "
            "(the names you go by on to-dos)"
        )
    console = Console()
    groups = waiting_on(Vault(cfg.vault), cfg.me)
    if not groups:
        console.print("Nobody owes you anything open.", markup=False)
        return
    for g in groups:
        late = f", {g.overdue} overdue" if g.overdue else ""
        console.print(f"{g.owner} ({len(g.items)}{late})", markup=False, style="bold")
        for it in g.items:
            due = (
                f" due {it.due}" + (" (overdue)" if it.overdue else "")
                if it.due
                else ""
            )
            since = f" since {it.since}" if it.since else ""
            console.print(
                f"  - {it.text}{due}{since}  [{it.id}]", markup=False, highlight=False
            )
        if nudge:
            console.print("")
            for line in nudge_text(g).splitlines():
                console.print(f"    {line}", markup=False, highlight=False, style="dim")
        console.print("")


@actions_app.command("done")
@clean_errors
def actions_done(
    action_id: str = typer.Argument(..., help="The id after ^a-."),
) -> None:
    """Tick an action item at its source line and refresh the generated files."""
    action_id = action_id.removeprefix("^").removeprefix("a-")
    vault = Vault(load_config(fathom_home()).vault)
    with vault.lock():
        vault.commit_owner_edits()
        try:
            path = set_action_done(vault, action_id)
        except KeyError:
            raise _fail(f"no action item with id {action_id}") from None
        except ValueError as e:
            raise _fail(str(e)) from None
        warnings = refresh_derived(vault, {path.relative_to(vault.root).as_posix()})
        vault.commit(f"fathom: action {action_id} done")
    Console().print(f"done: ^a-{action_id}", markup=False)
    print_warnings(Console(stderr=True), warnings)


def _change_action(action_id: str, label: str, **changes: object) -> None:
    from fathom.core.actions import set_action_fields

    action_id = action_id.removeprefix("^").removeprefix("a-")
    vault = Vault(load_config(fathom_home()).vault)
    with vault.lock():
        vault.commit_owner_edits()
        try:
            path = set_action_fields(vault, action_id, **changes)  # type: ignore[arg-type]
        except KeyError:
            raise _fail(f"no action item with id {action_id}") from None
        except ValueError as e:
            raise _fail(str(e)) from None
        warnings = refresh_derived(vault, {path.relative_to(vault.root).as_posix()})
        vault.commit(f"fathom: action {action_id}: {label}")
    Console().print(f"^a-{action_id}: {label}", markup=False)
    print_warnings(Console(stderr=True), warnings)


def parse_snooze(value: str, today: date | None = None) -> date | None:
    """``tomorrow``, ``monday``..``sunday``, ``next-week`` (next Monday),
    ``3d`` / ``2w``, ``YYYY-MM-DD``, or ``none`` (wake it now)."""
    from datetime import timedelta

    today = today or date.today()
    v = value.strip().lower()
    if v in ("none", "off", "now", "clear"):
        return None
    if v == "tomorrow":
        return today + timedelta(days=1)
    if v in ("next-week", "next week"):
        return today + timedelta(days=7 - today.weekday())
    days = [
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    ]
    if v in days:
        return today + timedelta(days=(days.index(v) - today.weekday() - 1) % 7 + 1)
    if m := re.fullmatch(r"([1-9][0-9]{0,2})([dw])", v):
        n = int(m[1]) * (7 if m[2] == "w" else 1)
        return today + timedelta(days=n)
    try:
        return date.fromisoformat(v)
    except ValueError:
        raise typer.BadParameter(
            "use tomorrow, a weekday, next-week, 3d, 2w, YYYY-MM-DD or none"
        ) from None


@actions_app.command("snooze")
@clean_errors
def actions_snooze(
    action_id: str = typer.Argument(..., help="The id after ^a-."),
    until: str = typer.Argument(
        ..., help="tomorrow, a weekday, next-week, 3d, 2w, YYYY-MM-DD, or none."
    ),
) -> None:
    """Hide an open item from the lists until a day (⏳ on its source line)."""
    when = parse_snooze(until)
    _change_action(
        action_id, f"snoozed until {when}" if when else "snooze cleared", snooze=when
    )


@actions_app.command("priority")
@clean_errors
def actions_priority(
    action_id: str = typer.Argument(..., help="The id after ^a-."),
    level: str = typer.Argument(..., help="high, medium, low or none."),
) -> None:
    """Set an item's priority (⏫ 🔼 🔽 on its source line)."""
    lv = level.strip().lower()
    if lv not in ("high", "medium", "low", "none"):
        raise typer.BadParameter("use high, medium, low or none")
    value = None if lv == "none" else lv
    _change_action(action_id, f"priority {lv}", priority=value)


@actions_app.command("repeat")
@clean_errors
def actions_repeat(
    action_id: str = typer.Argument(..., help="The id after ^a-."),
    rule: list[str] = typer.Argument(
        ...,
        help="every day | weekday | week | 2 weeks | month | year | monday..., or none.",
    ),
) -> None:
    """Make an item repeat: ticking it adds the next one (🔁 on its source line)."""
    text = " ".join(" ".join(rule).lower().split())
    if text in ("none", "never", "off"):
        _change_action(action_id, "repeat cleared", recur=None)
        return
    if not text.startswith("every "):
        text = f"every {text}"
    _change_action(action_id, f"repeats {text}", recur=text)


# -- meetings -----------------------------------------------------------------


def _capture_loop(vault: Vault, cap: Capture) -> None:
    out = Console()
    try:
        while True:
            try:
                line = input("› ")
            except (EOFError, KeyboardInterrupt):
                break
            stripped = line.strip()
            if stripped == "/quit":
                break
            if stripped == "/end" or stripped.startswith("/end "):
                arg = stripped[4:].strip()
                try:
                    seal_and_commit(vault, cap, Path(arg).expanduser() if arg else None)
                except (ValueError, OSError) as e:
                    Console(stderr=True).print(
                        f"[red]error: {escape(str(e))}[/]", highlight=False
                    )
                    continue
                out.print(
                    f"Review it with: fathom meeting review {cap.id}",
                    markup=False,
                    highlight=False,
                    soft_wrap=True,
                )
                return
            cap.append(line)
    except CaptureSealed:
        raise _fail(f"capture {cap.id} is sealed") from None
    out.print(
        f"\nCapture kept open. Continue with: fathom meeting resume {cap.id}",
        markup=False,
        highlight=False,
        soft_wrap=True,
    )


@meeting_app.command("start")
@clean_errors
def meeting_start(
    title: str | None = typer.Argument(None, help="Meeting title."),
    attendee: list[str] = typer.Option(None, "--attendee", help="Repeatable."),
    event: str | None = typer.Option(
        None, "--event", help="Calendar event id to take the title and attendees from."
    ),
) -> None:
    """Start a capture and type notes line by line (/end seals, /quit keeps open)."""
    vault = Vault(load_config(fathom_home()).vault)
    vault.commit_owner_edits()
    attendees = list(attendee or ())
    if event:
        from fathom.core.agenda import find_event

        cached = find_event(fathom_home(), event)
        info = (
            {"title": cached.title, "attendees": cached.attendees}
            if cached is not None
            else _read_event(event)
        )
        if info is not None:
            title = title or info["title"]
            attendees = attendees or info["attendees"]
        else:
            if not title:
                Console().print(
                    "Could not read the event; enter the title:", markup=False
                )
                try:
                    title = input("› ").strip()
                except (EOFError, KeyboardInterrupt):
                    title = ""
    if not title:
        raise _fail("a title is required (or --event)")
    cap = Capture.start(vault, title, attendees, event_id=event)
    Console().print(cap.id, markup=False, highlight=False)
    _capture_loop(vault, cap)


def _parse_event(reply: str | None) -> dict[str, Any] | None:
    """``{"title", "start", "attendees"}`` from an agent reply, or None."""
    text = (reply or "").strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    try:
        data = json.loads(fenced[1] if fenced else text)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    title, names = data.get("title"), data.get("attendees", [])
    if not isinstance(title, str) or not title.strip():
        return None
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        return None
    return {
        "title": " ".join(title.split()),
        "start": data.get("start"),
        "attendees": [n for n in names if n.strip()],
    }


def _read_event(event: str) -> dict[str, Any] | None:
    """One agent turn (before the capture starts) that reads the calendar event."""
    console = Console()
    thread_id = str(uuid.uuid4())
    text = (
        f"For calendar event {event}, reply with only "
        '{"title": …, "start": …, "attendees": [names]} as JSON.'
    )
    try:
        with FathomSession() as session, _agent_call(thread_id):
            result = session.send(thread_id, text)
            print_warnings(Console(stderr=True), result)
            while result.interrupt is not None:
                value = render_interrupt(console, result.interrupt)
                result = session.resume(thread_id, value)
            return _parse_event(result.reply)
    except ConfigError:
        raise
    except Exception:  # noqa: BLE001 - any failure falls back to a typed title
        return None


def _find_capture(vault: Vault, cid: str) -> Capture:
    cid = cid.removesuffix(".md").removesuffix(".capture")
    path = vault.root / "raw" / "meetings" / f"{cid}.capture.md"
    if not path.is_file():
        raise _fail(f"unknown capture '{cid}'")
    return Capture(path)


@meeting_app.command("resume")
@clean_errors
def meeting_resume(cid: str = typer.Argument(..., metavar="ID")) -> None:
    """Continue typing into an open capture."""
    vault = Vault(load_config(fathom_home()).vault)
    vault.commit_owner_edits()
    cap = _find_capture(vault, cid)
    if cap.status == "sealed":
        raise _fail(f"capture {cap.id} is sealed")
    _capture_loop(vault, cap)


@meeting_app.command("list")
@clean_errors
def meeting_list() -> None:
    """List open captures and sealed ones that have no meeting page yet."""
    vault = Vault(load_config(fathom_home()).vault)
    out = Console()
    caps = all_captures(vault)
    for cap in caps:
        if cap.status == "open":
            out.print(f"{cap.id}  open", markup=False, highlight=False)
    for cap in caps:
        if cap.status == "sealed":
            page = (
                vault.root
                / "wiki"
                / "meetings"
                / f"{cap.id.removesuffix('.capture')}.md"
            )
            if not page.exists():
                out.print(f"{cap.id}  sealed", markup=False, highlight=False)


@meeting_app.command("review")
@clean_errors
def meeting_review(cid: str = typer.Argument(..., metavar="ID")) -> None:
    """Draft notes for a sealed capture and run the clarify loop (resumes if paused)."""
    vault = Vault(load_config(fathom_home()).vault)
    cap = _find_capture(vault, cid)
    if cap.status == "open":
        raise _fail(f"capture {cap.id} is still open; seal it first with /end")
    thread_id, request = review_request(cap)
    console = Console()
    with FathomSession() as session, _agent_call(thread_id):
        pending = session.pending(thread_id)
        if pending is not None:
            value = render_interrupt(console, pending)
            drive(session, console, session.resume(thread_id, value), thread_id)
        else:
            run_turn(
                session,
                console,
                thread_id,
                request,
            )


# -- people -------------------------------------------------------------------


@app.command("people")
@clean_errors
def people(
    args: list[str] = typer.Argument(
        None, help="QUERY (folded substring), or: merge A B."
    ),
) -> None:
    """List people (filter by QUERY), or `people merge A B` to merge B into A."""
    args = list(args or [])
    if args and args[0] == "merge":
        if len(args) != 3:
            raise _fail("usage: fathom people merge A B")
        a, b = args[1], args[2]
        _one_shot(
            f"Merge the person page [[{b}]] into [[{a}]]. The owner approved this merge."
        )
        return
    query = fold(" ".join(args))
    vault = Vault(load_config(fathom_home()).vault)
    table = Table("Name", "Org", "Role", "Email", "Involved in")
    involved = {
        p["stem"]: len(p["platforms"]) + len(p["initiatives"]) + len(p["communities"])
        for p in dashboard_data(vault)["people"]
    }
    for c in load_contacts(vault, "person"):
        if query and not any(query in fold(t) for t in (*c.names, c.stem)):
            continue
        table.add_row(
            Text(c.names[0]),
            Text(c.org or "-"),
            Text(c.role or "-"),
            Text(", ".join(c.emails) or "-"),
            Text(str(involved.get(c.stem, 0))),
        )
    Console().print(table)


# -- initiatives, platforms and communities -----------------------------------

_STATUS_STYLE = {"green": "green", "amber": "yellow", "red": "red"}


def _status_table(kind: PageKind, show_all: bool) -> None:
    vault = Vault(load_config(fathom_home()).vault)
    pf = load_portfolio(vault)
    table = Table(*kind.columns)
    include_closed = show_all or kind is PLATFORM
    for info, row in portfolio_rows(kind, pf, include_closed):
        cells = [
            Text(c.replace("\\|", "|").replace("[[", "").replace("]]", "") or "-")
            for c in row
        ]
        cells[0] = Text(info.title or info.stem)
        if kind.has_status:
            cells[1] = Text(
                info.status or "-", style=_STATUS_STYLE.get(info.status or "", "")
            )
        table.add_row(*cells)
    Console().print(table)


def _show_page(kind: PageKind, slug: str) -> None:
    vault = Vault(load_config(fathom_home()).vault)
    pf = load_portfolio(vault)
    infos = pf.pages(kind)
    info = next((i for i in infos if fold(slug) in (fold(i.stem), fold(i.title))), None)
    if info is None:
        raise _fail(f"no {kind.name} page named {slug}")
    _, body = split_page((vault.root / info.path).read_text(encoding="utf-8"))
    console = Console()
    console.print(body, markup=False, highlight=False, soft_wrap=True)
    for problem in status_check(vault, f"{kind.folder}/{info.stem}", pf):
        console.print(
            f"[yellow]warning: {escape(problem)}[/]", highlight=False, soft_wrap=True
        )


@app.command("decisions")
@clean_errors
def decisions(
    page: str | None = typer.Option(
        None,
        "--page",
        "-p",
        help="Only those of this initiative, platform or community.",
    ),
    as_json: bool = typer.Option(False, "--json", help="Print JSON."),
) -> None:
    """The decision log: decisions from meeting notes and wiki/decisions.md,
    newest first. Log one with `fathom capture "decision: …"`."""
    from fathom.core.status_pages import load_portfolio
    from fathom.core.text import fold

    vault = Vault(load_config(fathom_home()).vault)
    pf = load_portfolio(vault)
    found = pf.all_decisions
    if page is not None:
        target = pf.initiative(page) or pf.platform(page) or pf.community(page)
        if target is None:
            raise ValueError(f"no initiative, platform or community called {page!r}")
        found = pf.decisions.get(fold(target.stem), [])
    if as_json:
        rows = [
            {"date": d.when, "text": d.text, "page": d.page, "origin": d.origin}
            for d in found
        ]
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    if not found:
        print("No decisions yet.")
        return
    for d in found:
        where = f"  [{d.page}]" if d.origin == "meeting" else ""
        print(f"{d.when or 'undated':<10}  {d.text}{where}")


@app.command("initiatives")
@clean_errors
def initiatives(
    all_: bool = typer.Option(False, "--all", help="Include closed initiatives."),
) -> None:
    """List the initiatives (closed ones with --all)."""
    _status_table(INITIATIVE, all_)


@app.command("initiative")
@clean_errors
def initiative(slug: str = typer.Argument(..., help="Initiative page name.")) -> None:
    """Show an initiative page and the problems `status_check` finds."""
    _show_page(INITIATIVE, slug)


@app.command("platforms")
@clean_errors
def platforms() -> None:
    """List the platforms."""
    _status_table(PLATFORM, True)


@app.command("platform")
@clean_errors
def platform(slug: str = typer.Argument(..., help="Platform page name.")) -> None:
    """Show a platform page and the problems `status_check` finds."""
    _show_page(PLATFORM, slug)


@app.command("communities")
@clean_errors
def communities(
    all_: bool = typer.Option(False, "--all", help="Include closed communities."),
) -> None:
    """List the communities: communities of practice, guilds, recurring forums
    on a subject (closed ones with --all)."""
    _status_table(COMMUNITY, all_)


@app.command("community")
@clean_errors
def community(slug: str = typer.Argument(..., help="Community page name.")) -> None:
    """Show a community page and the problems `status_check` finds."""
    _show_page(COMMUNITY, slug)


# -- agents -------------------------------------------------------------------


@agents_app.command("test")
@clean_errors
def agents_test(
    name: str = typer.Argument(...), task: str = typer.Argument(...)
) -> None:
    """Run a one-off task through a named agent."""
    _one_shot(f"use the {name} agent: {task}")


@app.command("new-agent", hidden=True)
@clean_errors
def new_agent_cmd(
    name: str = typer.Argument(...),
    dir: Path | None = typer.Option(
        None, "--dir", help="Parent folder (default: your agents folder)."
    ),
) -> None:
    """Scaffold a new agent folder (older form of `fathom agents new`)."""
    if dir is not None:
        target = new_agent(name, dir.expanduser())
        typer.echo(f"Created {target}")
        return
    from fathom.core.settings import create_agent, user_agents_dir

    create_agent(fathom_home(), name, {})
    typer.echo(f"Created {user_agents_dir(fathom_home())}/{name}")


# -- approvals ----------------------------------------------------------------


# -- MCP servers ----------------------------------------------------------------


_TOOL_SETTINGS = ("allow", "ask", "deny", "unset")


# -- config / secrets -----------------------------------------------------------


# -- corporate systems ----------------------------------------------------------


# -- Fathom as an MCP server (F-012) --------------------------------------------


@app.command("usage")
@clean_errors
def usage_cmd(
    month: str = typer.Option(None, "--month", help="YYYY-MM (default: this month)."),
) -> None:
    """Model calls, tokens and cost this month, by model and by agent, and the
    limits (set them with: fathom agents limit)."""
    from fathom.core.usage import budget_state, by_agent, month_of, summary

    if month is not None and not re.fullmatch(r"\d{4}-\d{2}", month):
        raise _fail("--month must look like 2026-12")
    home = fathom_home()
    cfg = load_config(home)
    month = month or month_of()
    data = summary(home, month)
    console = Console()
    if not data["calls"]:
        console.print(f"No model calls recorded in {month}.")
    else:
        table = Table("Profile", "Model", "Calls", "Input", "Output", "Cost")
        for row in data["by_model"]:
            cost = "-" if row["cost"] is None else f"${row['cost']:.4f}"
            table.add_row(
                Text(row["profile"]),
                Text(row["model"]),
                f"{row['calls']:,}",
                f"{row['input']:,}",
                f"{row['output']:,}",
                cost,
            )
        console.print(table)
        agents = Table("Agent", "Calls", "Tokens", "Largest request", "Month's limit")
        for row in by_agent(home, cfg.budget, month):
            used = row["input"] + row["output"]
            cap = row["monthly_tokens"]
            agents.add_row(
                Text(row["agent"] or "(no agent)"),
                f"{row['calls']:,}",
                f"{used:,}",
                f"{row['largest_request']:,}" if row["largest_request"] else "-",
                Text(
                    f"{cap:,} ({row['share']:.0%})" if cap else "-",
                    style={"ok": "", "warn": "yellow", "over": "red"}[row["level"]],
                ),
            )
        console.print(agents)
        console.print(f"Total {month}: ${data['cost']:.4f}", highlight=False)
        if data["unpriced_calls"]:
            console.print(
                f"{data['unpriced_calls']} calls on profiles with no price are "
                "counted in tokens only (models.<name>.price in config.yaml).",
                highlight=False,
            )
    state = budget_state(home, cfg.budget, month)
    if state["cap"] is not None:
        style = {"ok": "", "warn": "yellow", "over": "red"}[state["level"]]
        console.print(
            f"Budget: ${state['spent']:.2f} of ${state['cap']:.2f} "
            f"({state['share']:.0%})",
            style=style,
            highlight=False,
        )


@app.command("capture")
@clean_errors
def capture_cmd(
    text: list[str] = typer.Argument(None, help="What to capture."),
    note: bool = typer.Option(
        False, "--note", help="A note to file later, not a to-do."
    ),
    log: bool = typer.Option(
        False, "--log", help="A line in the worklog (as `fathom log`)."
    ),
    todo: bool = typer.Option(
        False, "--todo", help="A to-do (the default unless it starts with note:)."
    ),
    file: bool = typer.Option(
        False,
        "--file",
        help="Have Fathom file the inbox notes into their pages (one agent turn).",
    ),
) -> None:
    """Jot a to-do or a note into the inbox page now (or, with --log or "log:",
    a line in the worklog); file notes later.

    A to-do may say who and when: "send Ravi the invoice @Ravi by friday"."""
    from fathom.core.quick_capture import add_capture, filing_request, inbox_notes

    vault = Vault(load_config(fathom_home()).vault)
    if file:
        if not inbox_notes(vault):
            print("No notes wait in the inbox.")
            return
        _one_shot(filing_request())
        return
    words = " ".join(text or ())
    if not words.strip():
        raise _fail("nothing to capture")
    if note + todo + log > 1:
        raise _fail("pick one of --note, --todo and --log")
    kind = "note" if note else ("todo" if todo else ("log" if log else None))
    cap = add_capture(vault, words, kind, source="cli")
    if cap.kind == "todo":
        extra = "".join(
            [
                f" · {cap.owner}" if cap.owner else "",
                f" · due {cap.due}" if cap.due else "",
                "".join(f" {t}" for t in cap.tags or []),
            ]
        )
        print(f"To-do ^a-{cap.id}: {cap.text}{extra}")
    elif cap.kind == "log" and cap.logged is not None:
        _print_logged(cap.logged)
    elif cap.kind == "decision":
        print(f"Decision: {cap.text}" + "".join(f" {t}" for t in cap.tags or []))
    else:
        print(f"Note: {cap.text}")


def _print_logged(logged: Any) -> None:
    from fathom.core.worklog import fmt_minutes

    d = logged.draft
    when = d.day.isoformat() + (f" {d.time}" if d.time else "")
    spent = f" · {fmt_minutes(d.minutes)}" if d.minutes else ""
    print(f"Logged for {when}{spent}: {d.text}")
    for u in d.unknown:
        print(f"  no {u['kind']} page called {u['name']!r} yet (kept as text)")


capture_mail_app = typer.Typer(
    help="Capture from email (F-037): check the mailbox for mails tagged for "
    "Fathom; `send` puts a test mail in the dummy mailbox.",
    invoke_without_command=True,
    no_args_is_help=False,
)
app.add_typer(capture_mail_app, name="capture-mail")


@app.command("publish-status")
@clean_errors
def publish_status(
    page: str = typer.Argument(
        ..., help="An initiative, platform or community (stem or path)."
    ),
    yes: bool = typer.Option(
        False, "--yes", help="Send it; without this, only show what would be sent."
    ),
) -> None:
    """Publish a status page to your team wiki (F-049). Shows the report first;
    --yes sends it."""
    from fathom.core import status_publish as cp

    home = fathom_home()
    try:
        report, spec = cp.preview(home, page)
    except cp.PublishError as e:
        raise _fail(str(e)) from None
    if not yes:
        Console().print(report.body, markup=False, highlight=False)
        where = report.target() if spec else cp.NO_SOURCE
        print(f"This {where}. Send it with: fathom publish-status {page} --yes")
        return
    try:
        out = cp.publish(home, page, report.body)
    except cp.PublishError as e:
        raise _fail(str(e)) from None
    print(f"{report.page}: {out['result']}.")


issue_todos_app = typer.Typer(
    help="Two-way issue to-dos (F-048): to-dos that name an issue (🎫 ABC-123) "
    "are ticked when it is done; ticking one offers to move the issue to done.",
    invoke_without_command=True,
)
app.add_typer(issue_todos_app, name="issue-todos")


@app.command("log")
@clean_errors
def log_cmd(
    text: list[str] = typer.Argument(..., help="What you worked on."),
) -> None:
    """Write a line in the worklog (F-021): what you worked on, and with whom.

    Names of people, projects (platforms), initiatives and communities
    (guilds) become links: "checked the rollout with Ana of the project
    billing in the scope of the initiative Atlas", "talked tracing with Ravi
    in the guild Observability". "yesterday", "on monday", "at 14:30" and "for 45m" set
    the day, time and time spent."""
    from fathom.core.worklog import add_entry

    words = " ".join(text or ())
    if not words.strip():
        raise _fail("nothing to log")
    vault = Vault(load_config(fathom_home()).vault)
    _print_logged(add_entry(vault, words, source="cli"))


@app.command("worklog")
@clean_errors
def worklog_cmd(
    day: str = typer.Option("", "--day", help="The day, YYYY-MM-DD (default today)."),
    week: bool = typer.Option(
        False, "--week", help="The whole week (Monday to Sunday)."
    ),
    person: str = typer.Option("", "--person", help="Only entries about this person."),
    initiative: str = typer.Option("", "--initiative", help="Only this initiative's."),
    platform: str = typer.Option(
        "", "--platform", help="Only this platform's (project)."
    ),
    community: str = typer.Option(
        "", "--community", help="Only this community's (guild)."
    ),
    written: bool = typer.Option(False, "--written", help="Only the lines you wrote."),
) -> None:
    """Show the worklog: the lines you wrote and what you did in Fathom."""
    from datetime import timedelta

    from fathom.core import worklog as wl

    try:
        d = date.fromisoformat(day) if day else date.today()
    except ValueError:
        raise _fail(f"not a date: {day}") from None
    start, end = (d - timedelta(days=d.weekday()), d) if week else (d, d)
    if week:
        end = start + timedelta(days=6)
    home = fathom_home()
    vault = Vault(load_config(home).vault)
    pages = wl.Pages(vault)

    def stem(kind: str, name: str) -> str | None:
        if not name:
            return None
        refs = [r for r in pages.by_key.get(wl._key(name), []) if r.type == kind]
        if not refs and kind == "person":
            refs = pages.first.get(wl._key(name), [])
            refs = refs if len(refs) == 1 else []
        ref = refs[0] if refs else None
        if ref is None:
            raise _fail(f"no {kind} page called {name!r}")
        return ref.stem

    flt = wl.Filter(
        stem("person", person),
        stem("initiative", initiative),
        stem("platform", platform),
        stem("community", community),
    )
    entries = wl.worklog(
        vault, home, start, end, flt, activity=not written, pages=pages
    )
    if not entries:
        print("Nothing logged.")
        return
    shown = None
    for e in entries:
        if e.at.date() != shown:
            shown = e.at.date()
            print(f"{shown:%A %Y-%m-%d}")
        t = f"{e.at:%H:%M}" if e.timed else "     "
        spent = f" ({wl.fmt_minutes(e.minutes)})" if e.minutes else ""
        text = wl._LINK_RE.sub(lambda x: x["a"] or x["t"], e.text)
        print(f"  {t}  {e.kind:<8} {text}{spent}")


@app.command("attach")
@clean_errors
def attach_cmd(
    path: Path = typer.Argument(..., exists=True, dir_okay=False, help="The file."),
    to: list[str] = typer.Option(
        None, "--to", help="An initiative it is about (repeat for more)."
    ),
    platform: list[str] = typer.Option(
        None, "--platform", help="A platform it is about (repeat for more)."
    ),
    community: list[str] = typer.Option(
        None, "--community", help="A community (guild) it is about (repeat for more)."
    ),
    sender: str = typer.Option("", "--from", help="Who sent it."),
    note: str = typer.Option("", "--note", help="A line on what it is."),
    received: str = typer.Option(
        "", "--received", help="When it came, YYYY-MM-DD (default today)."
    ),
    summarise: bool = typer.Option(
        False, "--summarise", help="Then have Fathom summarise it (one agent turn)."
    ),
) -> None:
    """Keep a file you received with the initiatives, platforms or communities
    it is about.

    The file goes into raw/files/ as it is, with a page in wiki/sources/ that
    holds the text read from it (Word, Excel, PowerPoint, PDF, email, text),
    so search finds it; each initiative, platform and community page lists it."""
    from datetime import date as _date

    from fathom.core.attachments import AttachError, attach, summarise_request
    from fathom.core.redaction import secret_values

    home = fathom_home()
    vault = Vault(load_config(home).vault)
    when = None
    if received:
        try:
            when = _date.fromisoformat(received)
        except ValueError:
            raise _fail("--received must be YYYY-MM-DD") from None
    try:
        att = attach(
            vault,
            path.read_bytes(),
            path.name,
            initiatives=to or [],
            platforms=platform or [],
            communities=community or [],
            note=note,
            sender=sender,
            received=when,
            source="cli",
            secrets=secret_values(home),
        )
    except AttachError as e:
        raise _fail(str(e)) from None
    where = ", ".join([*att.initiatives, *att.platforms, *att.communities])
    verb = "Already kept; now also linked to" if att.existing else "Attached to"
    print(f"{verb} {where}: {att.page}")
    for w in att.warnings:
        print(f"note: {w}")
    if summarise:
        _one_shot(summarise_request(att.stem))


@app.command("files")
@clean_errors
def files_cmd(
    to: str = typer.Option("", "--to", help="Only files about this initiative."),
    platform: str = typer.Option(
        "", "--platform", help="Only files about this platform."
    ),
    community: str = typer.Option(
        "", "--community", help="Only files about this community (guild)."
    ),
) -> None:
    """List the files kept with initiatives, platforms and communities."""
    from fathom.core.attachments import human_size, list_files

    vault = Vault(load_config(fathom_home()).vault)
    files = list_files(vault)
    if to:
        files = [f for f in files if to in f.initiatives]
    if platform:
        files = [f for f in files if platform in f.platforms]
    if community:
        files = [f for f in files if community in f.communities]
    if not files:
        print("No files.")
        return
    table = Table(box=None)
    for col in ("Received", "File", "Size", "About", "From", "Page"):
        table.add_column(col)
    for f in files:
        table.add_row(
            f.received or "-",
            Text(f.filename),
            human_size(f.size),
            Text(", ".join([*f.initiatives, *f.platforms, *f.communities])),
            Text(f.sender or "-"),
            Text(f.page),
        )
    Console().print(table)


@app.command("agenda")
@clean_errors
def agenda_cmd(
    refresh: bool = typer.Option(
        False,
        "--refresh",
        help="Read today's events from the calendar first (one agent turn).",
    ),
) -> None:
    """Today's calendar events, as the Today screen shows them.

    Read from the cache that ``--refresh``, the web UI and the scheduled
    daily-brief keep; without ``--refresh`` no model is called."""
    from fathom.core.agenda import load_agenda, refresh_agenda, save_reply

    home = fathom_home()
    console = Console()
    today = date.today()
    if refresh:
        with FathomSession() as session, _agent_call():
            saved, result, thread_id = refresh_agenda(session, home, today)
            print_warnings(Console(stderr=True), result)
            while result.interrupt is not None:
                value = render_interrupt(console, result.interrupt)
                result = session.resume(thread_id, value)
                print_warnings(Console(stderr=True), result)
                saved = save_reply(home, today, result)
        if saved is None:
            raise _fail(
                "the calendar reply held no event list; the agenda was not changed "
                "(is a calendar MCP server set up? see fathom mcp-servers test)"
            )
    agenda = load_agenda(home, today)
    if agenda is None:
        console.print(
            "No agenda for today yet. Run fathom agenda --refresh.", markup=False
        )
        return
    for e in agenda.events:
        when = f"{e.start}-{e.end}" if e.start and e.end else (e.start or "all day")
        who = f"  ({', '.join(e.attendees)})" if e.attendees else ""
        console.print(
            f"{when:<12} {e.title}{who}  [{e.id}]", markup=False, highlight=False
        )
    if not agenda.events:
        console.print("No events today.", markup=False)
    console.print(f"Fetched {agenda.fetched_at}.", markup=False, style="dim")


@app.command("digest")
@clean_errors
def digest_cmd(
    days: int = typer.Option(7, "--days", min=1, max=31, help="Length of the period."),
    end: str | None = typer.Option(
        None, "--end", help="Last day of the period (YYYY-MM-DD); default today."
    ),
    save: bool = typer.Option(
        False, "--save", help="Also save it as wiki/digests/<end>.md and commit it."
    ),
) -> None:
    """What changed: tasks done and due, status changes, new and updated pages.

    Read from the vault's history; no model is called."""
    from fathom.core.digest import build_digest, render_markdown, save_digest

    try:
        end_day = date.fromisoformat(end) if end else None
    except ValueError:
        raise ValueError("--end must be a date (YYYY-MM-DD)") from None
    vault = Vault(load_config(fathom_home()).vault)
    d = build_digest(vault, end_day, days)
    print(render_markdown(d).split("---\n", 2)[-1].lstrip("\n"), end="")
    if save:
        path, sha = save_digest(vault, d)
        print(f"\nSaved {path}" + (f" ({sha[:7]})" if sha else " (no change)") + ".")


# -- plugins --------------------------------------------------------------------


# -- drafted replies -------------------------------------------------------------


def _draft(draft_id: str):
    from fathom.core import drafts

    try:
        return drafts.load(fathom_home(), draft_id)
    except KeyError:
        raise _fail(f"no draft {draft_id} (fathom drafts list)") from None


@drafts_app.command("send")
@clean_errors
def drafts_send(draft_id: str = typer.Argument(..., help="Draft id (d-...).")) -> None:
    """Send a draft as written (one agent turn; the send itself asks for approval)."""
    from fathom.core import drafts

    d = _draft(draft_id)
    if d.status != "draft":
        raise _fail(f"{d.id} is already being sent (fathom drafts reopen {d.id})")
    thread_id = drafts.send_thread(d.id)
    drafts.mark_sending(fathom_home(), d.id, thread_id)
    _one_shot(drafts.send_request(d, load_config(fathom_home()).drafts), thread_id)
    Console().print(
        f"Once it is sent, remove the draft with: fathom drafts discard {d.id}",
        markup=False,
    )


# Commands kept in their own modules (register onto this app).
from fathom.cli.checks import register as _register_checks

_register_checks(app, clean_errors)
from fathom.cli.setup import register as _register_setup

_register_setup(app, clean_errors)
from fathom.cli.service import register as _register_service

_register_service(app, clean_errors)
from fathom.cli.workflow import register as _register_workflow

_register_workflow(app, clean_errors, _agent_call)
from fathom.cli.remote_agents import register as _register_remote_agents

_register_remote_agents(app, clean_errors)

# Command groups kept in their own modules (C1): importing one adds its
# commands to the group defined above.
import fathom.cli.agents
import fathom.cli.approvals
import fathom.cli.backup
import fathom.cli.capture_mail
import fathom.cli.code
import fathom.cli.config_cmds
import fathom.cli.drafts
import fathom.cli.garden
import fathom.cli.import_cmds
import fathom.cli.issue_todos
import fathom.cli.mcp
import fathom.cli.mcp_servers
import fathom.cli.monitoring
import fathom.cli.notify
import fathom.cli.plugins
import fathom.cli.systems  # noqa: F401

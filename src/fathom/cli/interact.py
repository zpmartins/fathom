"""Interactive interrupt loop shared by every command that talks to the agent."""

from __future__ import annotations

import json

import typer
from rich.console import Console
from rich.markup import escape

from fathom.core.session import FathomSession, PendingInterrupt, SessionResult

_CHOICES = {
    "a": "approve",
    "r": "reject",
    "e": "edit",
    "A": "always_allow",
    "D": "always_deny",
}
APPROVAL_PROMPT = "[a]pprove [r]eject [e]dit [A]lways allow [D]always deny"
# Locked prompts (system pages): an "always" rule would cover the whole tool.
LOCKED_APPROVAL_PROMPT = "[a]pprove [r]eject [e]dit (asks every time)"
COMMENT_PROMPT = "Comment (optional)"
_SAVE = {"", "y", "yes"}
_DECLINE = {"n", "no"}
_EDIT = {"e", "edit"}


def _ask(prompt: str) -> str:
    return typer.prompt(prompt, default="", show_default=False)


def _with_comment(value: dict) -> dict:
    """Ask for the owner's optional comment; a reject's comment is its message."""
    comment = _ask(COMMENT_PROMPT).strip()
    if not comment:
        return value
    if value["type"] in ("reject", "always_deny"):
        value["message"] = comment
    value["comment"] = comment
    return value


def _approval_value(console: Console, payload: dict) -> dict:
    console.print("[bold yellow]Approval needed[/]", highlight=False)
    console.print(f"  tool:   {escape(str(payload.get('tool')))}", highlight=False)
    console.print(
        f"  args:   {escape(json.dumps(payload.get('args'), ensure_ascii=False))}",
        highlight=False,
    )
    if payload.get("target"):
        console.print(f"  clicks: {escape(str(payload['target']))}", highlight=False)
    if payload.get("agent"):
        console.print(f"  agent:  {escape(str(payload['agent']))}", highlight=False)
    outside = payload.get("outside")
    if isinstance(outside, list) and outside:
        console.print(
            "  [bold red]outside content:[/] this conversation has read "
            + escape(", ".join(str(o) for o in outside))
            + ". Check this step is really yours: text from outside can ask "
            "for things.",
            highlight=False,
        )
    console.print(f"  rule:   {escape(str(payload.get('rule')))}", highlight=False)
    console.print(f"  reason: {escape(str(payload.get('reason')))}", highlight=False)
    always = payload.get("always", True) is not False
    prompt = APPROVAL_PROMPT if always else LOCKED_APPROVAL_PROMPT
    while True:
        console.print(escape(prompt), highlight=False)
        choice = _ask(">").strip()
        kind = _CHOICES.get(choice)
        if kind in ("always_allow", "always_deny") and not always:
            kind = None
        if kind is None:
            hint = "a, r, e, A or D" if always else "a, r or e"
            console.print(f"[red]Please answer {hint}.[/]")
            continue
        if kind == "edit":
            raw = _ask("replacement args (JSON object)")
            try:
                args = json.loads(raw)
            except ValueError:
                args = None
            if not isinstance(args, dict):
                console.print("[red]Not a JSON object; try again.[/]")
                continue
            return _with_comment({"type": "edit", "args": args})
        return _with_comment({"type": kind})


def _question_value(console: Console, payload: dict) -> dict:
    answers = []
    for q in payload.get("questions", []):
        console.print(f"[bold cyan]?[/] {escape(str(q))}", highlight=False)
        answers.append(_ask("(empty to skip)").strip())
    return {"answers": answers}


def _note_value(console: Console, payload: dict) -> dict:
    page, note = str(payload.get("page")), str(payload.get("note"))
    answer_id = str(payload.get("answer_id"))
    console.print(
        escape(f'Your answer ({answer_id}): "{payload.get("answer", "")}"'),
        highlight=False,
    )
    if payload.get("action") == "remove":
        while True:
            console.print(
                escape(f'Remove note on [[{page}]]: "{note}"? [Y/n]'), highlight=False
            )
            choice = _ask(">").strip().lower()
            if choice in _SAVE:
                return {"type": "save"}
            if choice in _DECLINE:
                return {"type": "decline"}
            console.print("[red]Please answer y or n.[/]")
    console.print(
        f"[dim]  from [[{escape(str(payload.get('source')))}]][/]", highlight=False
    )
    while True:
        console.print(
            escape(f'Save note on [[{page}]]: "{note}"? [Y/n/edit]'), highlight=False
        )
        choice = _ask(">").strip().lower()
        if choice in _SAVE:
            return {"type": "save"}
        if choice in _DECLINE:
            return {"type": "decline"}
        if choice in _EDIT:
            text = _ask("Note").strip()
            if text:
                return {"type": "edit", "note": text}
            console.print("[red]Empty note; try again.[/]")
            continue
        console.print("[red]Please answer y, n or edit.[/]")


def _limit_value(console: Console, payload: dict) -> dict:
    """A token limit is reached (F-052): go on, hand over or stop."""
    console.print("[bold yellow]Token limit reached[/]", highlight=False)
    for line in payload.get("limits", []):
        console.print(f"  {escape(str(line))}", highlight=False)
    console.print(f"  model: {escape(str(payload.get('model')))}", highlight=False)
    handover = payload.get("handover")
    choices = {"g": "go_on", "s": "stop"}
    console.print(
        escape(f"[g]o on: {payload.get('more')} more, same model"), highlight=False
    )
    if handover:
        choices["m"] = "handover"
        console.print(
            escape(f"[m]ain agent finishes it, on {handover}"), highlight=False
        )
    console.print(escape("[s]top here; what is done is kept"), highlight=False)
    while True:
        kind = choices.get(_ask(">").strip().lower())
        if kind is not None:
            return {"type": kind}
        console.print(f"[red]Please answer {', '.join(choices)}.[/]")


def render_interrupt(console: Console, intr: PendingInterrupt) -> dict:
    """Show one interrupt, collect the owner's answer, return the resume value."""
    if intr.kind == "question":
        return _question_value(console, intr.payload)
    if intr.kind == "note":
        return _note_value(console, intr.payload)
    if intr.kind == "limit":
        return _limit_value(console, intr.payload)
    return _approval_value(console, intr.payload)


def print_warnings(console: Console, result: SessionResult | list[str]) -> None:
    """Print each warning as a ``! ...`` line (a session result's, or a list)."""
    warnings = result if isinstance(result, list) else result.warnings
    for warning in warnings:
        console.print(f"[dim yellow]! {escape(warning)}[/]", highlight=False)


def drive(
    session: FathomSession, console: Console, result: SessionResult, thread_id: str
) -> str | None:
    """Answer interrupts until the turn finishes; print and return the reply."""
    print_warnings(console, result)
    while result.interrupt is not None:
        value = render_interrupt(console, result.interrupt)
        result = session.resume(thread_id, value)
        print_warnings(console, result)
    if result.reply:
        console.print(result.reply, markup=False, highlight=False, soft_wrap=True)
    return result.reply


def run_turn(
    session: FathomSession, console: Console, thread_id: str, text: str
) -> str | None:
    return drive(session, console, session.send(thread_id, text), thread_id)

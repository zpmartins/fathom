"""CLI interrupt rendering: approval comments and note confirmations."""

from __future__ import annotations

import io

import pytest
from rich.console import Console

from fathom.cli.interact import render_interrupt
from fathom.core.session import PendingInterrupt

APPROVAL = PendingInterrupt(
    "t1",
    "approval",
    {"type": "approval", "tool": "send_message", "args": {"to": "a"}, "rule": None},
)
NOTE = PendingInterrupt(
    "t1",
    "note",
    {
        "type": "note",
        "page": "ana-silva",
        "note": "Invoices from Ana go to Billing",
        "source": "2026-12-10-ana-invoice",
        "answer_id": "A-b1ll",
        "answer": "Billing, always",
    },
)


def _render(monkeypatch, intr, text):
    monkeypatch.setattr("sys.stdin", io.StringIO(text))
    out = io.StringIO()
    value = render_interrupt(Console(file=out, width=200), intr)
    return value, out.getvalue()


def test_cli_asks_for_comment(monkeypatch, capsys):
    value, _ = _render(monkeypatch, APPROVAL, "a\nnever cc\n")
    assert value == {"type": "approve", "comment": "never cc"}
    assert "Comment (optional)" in capsys.readouterr().out
    value, _ = _render(monkeypatch, APPROVAL, "a\n\n")
    assert value == {"type": "approve"}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "r\nfile it under Billing\n",
            {
                "type": "reject",
                "message": "file it under Billing",
                "comment": "file it under Billing",
            },
        ),
        ("r\n\n", {"type": "reject"}),
        ("A\nok forever\n", {"type": "always_allow", "comment": "ok forever"}),
        ("D\nnever\n", {"type": "always_deny", "message": "never", "comment": "never"}),
        (
            'e\n{"to": "b"}\nuse b\n',
            {"type": "edit", "args": {"to": "b"}, "comment": "use b"},
        ),
    ],
)
def test_comment_follows_every_choice(monkeypatch, text, expected):
    value, _ = _render(monkeypatch, APPROVAL, text)
    assert value == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("\n", {"type": "save"}),
        ("y\n", {"type": "save"}),
        ("n\n", {"type": "decline"}),
        (
            "edit\nAna's invoices go to Billing\n",
            {"type": "edit", "note": "Ana's invoices go to Billing"},
        ),
        ("x\nY\n", {"type": "save"}),
    ],
)
def test_note_prompt(monkeypatch, text, expected):
    value, out = _render(monkeypatch, NOTE, text)
    assert value == expected
    assert (
        'Save note on [[ana-silva]]: "Invoices from Ana go to Billing"? [Y/n/edit]'
        in out
    )
    assert out.index('Your answer (A-b1ll): "Billing, always"') < out.index(
        "Save note on"
    )


REMOVE = PendingInterrupt(
    "t1",
    "note",
    {
        "type": "note",
        "action": "remove",
        "page": "ana-silva",
        "note": "Invoices from Ana go to Billing",
        "note_id": "7f3k",
        "answer_id": "A-c0de",
        "answer": "drop that",
    },
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("\n", {"type": "save"}),
        ("n\n", {"type": "decline"}),
        ("edit\nY\n", {"type": "save"}),
    ],
)
def test_remove_note_prompt(monkeypatch, text, expected):
    value, out = _render(monkeypatch, REMOVE, text)
    assert value == expected
    assert 'Your answer (A-c0de): "drop that"' in out
    assert (
        'Remove note on [[ana-silva]]: "Invoices from Ana go to Billing"? [Y/n]' in out
    )


LOCKED = PendingInterrupt(
    "t1",
    "approval",
    {
        "type": "approval",
        "tool": "write_file",
        "args": {"file_path": "/vault/wiki/systems/crm.md"},
        "rule": "locked: changes under /vault/wiki/systems/ always ask",
        "always": False,
    },
)


def test_locked_prompt_hides_always_choices(monkeypatch):
    value, out = _render(monkeypatch, LOCKED, "A\nD\na\n\n")
    assert value == {"type": "approve"}
    assert "[A]lways" not in out and "asks every time" in out
    assert out.count("Please answer a, r or e.") == 2


def test_cli_names_the_outside_content_read(monkeypatch):
    guarded = PendingInterrupt(
        "t1",
        "approval",
        {
            "type": "approval",
            "tool": "send_mail",
            "args": {},
            "rule": "outside content: ...",
            "always": False,
            "outside": ["MCP server mail", "system tracker"],
        },
    )
    _, out = _render(monkeypatch, guarded, "r\n\n")
    assert "outside content:" in out
    assert "MCP server mail, system tracker" in out
    _, out = _render(monkeypatch, APPROVAL, "r\n\n")
    assert "outside content:" not in out

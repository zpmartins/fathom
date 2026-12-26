"""Quick capture into wiki/inbox.md (core/quick_capture.py): core, web, CLI, MCP."""

# ruff: noqa: F811
from __future__ import annotations

import subprocess
from datetime import date, datetime

import anyio
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from mcp import Client
from mcp.types import Implementation
from test_mcp_agents import fathom_env  # noqa: F401
from typer.testing import CliRunner

from fathom.core.actions import scan_actions
from fathom.core.config import load_config
from fathom.core.quick_capture import (
    INBOX,
    _resolve_due,
    add_capture,
    inbox_notes,
    parse_capture,
)
from fathom.core.vault import Vault

THU = date(2026, 12, 10)  # a Thursday
NOW = datetime(2026, 12, 10, 9, 41)


def person(vault, stem, title, aliases=()):
    p = vault / "wiki" / "people" / f"{stem}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    al = f"aliases: [{', '.join(aliases)}]\n" if aliases else ""
    p.write_text(f"---\ntitle: {title}\n{al}---\n# {title}\n", encoding="utf-8")


def subjects(vault) -> list[str]:
    out = subprocess.run(
        ["git", "log", "--format=%s"],
        cwd=vault,
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.splitlines()


@pytest.mark.parametrize(
    "word,due",
    [
        ("today", date(2026, 12, 10)),
        ("tomorrow", date(2026, 12, 11)),
        ("friday", date(2026, 12, 11)),
        ("thursday", date(2026, 12, 17)),  # said on a Thursday: next week's
        ("mon", date(2026, 12, 14)),
        ("next friday", date(2026, 12, 18)),
        ("next week", date(2026, 12, 14)),
        ("2026-12-24", date(2026, 12, 24)),
        ("18/12", date(2026, 12, 18)),
        ("5/1", date(2027, 1, 5)),
        ("31/2", None),
    ],
)
def test_due_words(word, due):
    assert _resolve_due(word, THU) == due


def test_29_february_is_the_next_leap_day():
    assert _resolve_due("29/2", date(2028, 3, 1)) == date(2032, 2, 29)
    assert _resolve_due("29/2", date(2027, 1, 5)) == date(2028, 2, 29)


@pytest.mark.parametrize(
    "typed,kind,text,due",
    [
        ("Switch the heater on", "todo", "Switch the heater on", None),
        ("Pass the message on", "todo", "Pass the message on", None),
        ("Buy sun cream", "todo", "Buy sun cream", None),
        ("Fix the bug in today's build", "todo", "Fix the bug in today's build", None),
        ("Agree the 3/4 split", "todo", "Agree the 3/4 split", None),
        ("Agree the split by 3/4", "todo", "Agree the split", date(2027, 4, 3)),
        ("Prep the deck by sun", "todo", "Prep the deck", date(2026, 12, 13)),
        ("Note the change in the doc", "todo", "Note the change in the doc", None),
        ("Task list cleanup", "todo", "Task list cleanup", None),
        ("task: list cleanup", "todo", "list cleanup", None),
        ("note - call later", "note", "call later", None),
        ("[ ] tidy up", "todo", "tidy up", None),
        (
            "Prep [[Weekly sync on Friday]] agenda",
            "todo",
            "Prep [[Weekly sync on Friday]] agenda",
            None,
        ),
        ("Book flights on friday", "todo", "Book flights", date(2026, 12, 11)),
    ],
)
def test_ordinary_words_stay_in_the_text(fathom_env, typed, kind, text, due):
    c = parse_capture(typed, Vault(fathom_env.vault), THU)
    assert (c.kind, c.text, c.due) == (kind, text, due)


def test_a_typed_note_prefix_wins_over_the_todo_default(fathom_env):
    c = parse_capture(
        "note: Ravi prefers mornings", Vault(fathom_env.vault), THU, "todo"
    )
    assert (c.kind, c.text) == ("note", "Ravi prefers mornings")


def test_only_person_links_name_the_owner_and_owners_cannot_break_the_line(fathom_env):
    v = Vault(fathom_env.vault)
    person(fathom_env.vault, "ana-silva", "Ana Silva")
    assert parse_capture("Review [[cloud-migration]] plan", v, THU).owner is None
    assert (
        parse_capture("Review [[cloud-migration]] with [[Ana Silva]]", v, THU).owner
        == "Ana Silva"
    )
    c = parse_capture('Do it @"Ana ^a-zzzz ]] 📅"', v, THU)
    assert c.owner == "Ana zzzz"


def test_parse_owner_due_and_kind(fathom_env):
    v = Vault(fathom_env.vault)
    person(fathom_env.vault, "ana-silva", "Ana Silva")
    person(fathom_env.vault, "rui-costa", "Rui Costa", ["Rui"])
    c = parse_capture("Send the budget @ana by friday", v, THU)
    assert (c.kind, c.text, c.owner, c.due) == (
        "todo",
        "Send the budget",
        "Ana Silva",
        date(2026, 12, 11),
    )
    c = parse_capture('todo: call back @"Maria João" tomorrow', v, THU)
    assert (c.text, c.owner, c.due) == ("call back", "Maria João", date(2026, 12, 11))
    c = parse_capture("Book the room for [[Rui Costa]]", v, THU)
    assert (c.text, c.owner, c.due) == (
        "Book the room for [[Rui Costa]]",
        "Rui Costa",
        None,
    )
    c = parse_capture("note: Ravi prefers invoices by the 5th", v, THU)
    assert (c.kind, c.text, c.owner, c.due) == (
        "note",
        "Ravi prefers invoices by the 5th",
        None,
        None,
    )
    c = parse_capture("fix the ^a-zzzz 📅 marker", v, THU, "todo")
    assert "^a-" not in c.text and "📅" not in c.text


def test_add_capture_writes_a_todo_and_a_note_and_commits(fathom_env):
    v = Vault(fathom_env.vault)
    t = add_capture(v, "Send Ravi the invoice @Ravi by friday", now=NOW, source="test")
    assert t.kind == "todo" and t.id and t.commit
    n = add_capture(
        v, "note: Ravi prefers invoices before the 5th", now=NOW, source="test"
    )
    page = (fathom_env.vault / INBOX).read_text()
    assert f"- [ ] Send Ravi the invoice 👤 [[Ravi]] 📅 2026-12-11 ^a-{t.id}" in page
    assert (
        page.index("## To-dos")
        < page.index(t.line)
        < page.index("## Notes")
        < page.index(n.line)
    )
    assert n.line == "- 2026-12-10 09:41 Ravi prefers invoices before the 5th"
    assert [i.id for i in scan_actions(v) if i.path == INBOX] == [t.id]
    assert inbox_notes(v) == ["2026-12-10 09:41 Ravi prefers invoices before the 5th"]
    assert subjects(fathom_env.vault)[:2] == [
        "fathom: captured note (test): Ravi prefers invoices before the 5th",
        "fathom: captured to-do (test): Send Ravi the invoice",
    ]
    t2 = add_capture(v, "Second thing", now=NOW)
    page = (fathom_env.vault / INBOX).read_text()
    assert page.index(t.line) < page.index(t2.line) < page.index("## Notes")
    with pytest.raises(ValueError):
        add_capture(v, "   ")


def test_web_capture_and_file(fathom_env):
    from fathom.web.app import create_app

    env = fathom_env
    with TestClient(create_app(env.home, "tok-1234567890ab")) as c:
        c.headers["Authorization"] = "Bearer tok-1234567890ab"
        r = c.post("/api/capture", json={"text": "Book the room by tomorrow"})
        assert r.status_code == 200, r.text
        assert r.json()["kind"] == "todo" and r.json()["due"]
        assert c.post("/api/capture/file").status_code == 409  # no notes yet
        r = c.post(
            "/api/capture", json={"text": "Lena is on leave in January", "kind": "note"}
        )
        assert r.json()["kind"] == "note"
        today = c.get("/api/today").json()
        assert [d["text"] for d in today["due"]] == []  # due tomorrow
        assert len(today["inbox_notes"]) == 1
        assert (
            c.get("/api/capture")
            .json()["notes"][0]
            .endswith("Lena is on leave in January")
        )
        env.model.script.append(AIMessage("Filed: Lena's leave → [[lena]]"))
        r = c.post("/api/capture/file")
        assert r.status_code == 200 and r.json()["thread_id"].startswith(
            "capture-filing-"
        )
        assert "inbox.md" in str(env.model.seen[-1][-1].content)
        assert (
            c.post("/api/capture", json={"text": "x", "kind": "idea"}).status_code
            == 422
        )


def test_cli_capture(fathom_env):
    from fathom.cli.app import app

    r = CliRunner().invoke(app, ["capture", "Call", "Ana", "@Ana", "today"])
    assert r.exit_code == 0, r.output
    assert (
        r.output.startswith("To-do ^a-")
        and f"due {date.today().isoformat()}" in r.output
    )
    r = CliRunner().invoke(app, ["capture", "--note", "Remember the cake"])
    assert r.output.strip() == "Note: Remember the cake"
    assert CliRunner().invoke(app, ["capture"]).exit_code == 1
    fathom_env.model.script.append(AIMessage("Filed."))
    r = CliRunner().invoke(app, ["capture", "--file"])
    assert r.exit_code == 0 and "Filed." in r.output


def test_mcp_capture_tool(fathom_env):
    from fathom.core.mcp_server import build_server

    env = fathom_env
    (env.home / "approvals.yaml").write_text(
        "default: ask\nrules:\n  - {source: fathom-mcp, tool: capture, decision: allow}\n",
        encoding="utf-8",
    )
    cfg = load_config(env.home).model_copy(
        update={"mcp_server": {"expose": ["read", "capture"]}}
    )

    async def go(args):
        server = build_server(env.home, cfg)
        try:
            async with Client(
                server, client_info=Implementation(name="claude-desktop", version="1")
            ) as s:
                tools = [t.name for t in (await s.list_tools()).tools]
                res = await s.call_tool("capture", args)
                return tools, "\n".join(c.text for c in res.content)
        finally:
            server.reader.close()

    tools, text = anyio.run(go, {"text": "Review the Atlas plan by friday"})
    assert "capture" in tools
    assert text.startswith("Added to-do ^a-") and "due " in text
    assert "Review the Atlas plan" in (env.vault / INBOX).read_text()
    assert subjects(env.vault)[0].startswith("fathom: captured to-do (mcp:")
    _, text = anyio.run(go, {"text": "x", "kind": "idea"})
    assert "kind must be" in text
    # without the allow rule the policy asks, and MCP calls cannot wait: refused
    (env.home / "approvals.yaml").write_text(
        "default: ask\nrules: []\n", encoding="utf-8"
    )
    _, text = anyio.run(go, {"text": "Not added"})
    assert text.startswith("Not run:")
    assert "Not added" not in (env.vault / INBOX).read_text()


def test_mcp_capture_does_not_wait_for_a_turn(fathom_env):
    import threading

    from fathom.core.quick_capture import VaultBusy

    v = Vault(fathom_env.vault)
    held, release = threading.Event(), threading.Event()

    def turn():
        with v.lock():
            held.set()
            release.wait(5)

    t = threading.Thread(target=turn)
    t.start()
    held.wait(5)
    try:
        with pytest.raises(VaultBusy):
            add_capture(v, "later", wait=False)
    finally:
        release.set()
        t.join()
    assert add_capture(v, "now", wait=False).kind == "todo"


def test_lint_does_not_call_the_inbox_an_orphan(fathom_env):
    from fathom.core.health import NO_ORPHAN

    assert "inbox" in NO_ORPHAN

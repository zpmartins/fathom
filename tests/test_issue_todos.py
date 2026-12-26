"""Two-way issue to-dos (F-048): offline, no model, no tracker."""

from __future__ import annotations

import contextlib
import json
import subprocess

import pytest
from fastapi.testclient import TestClient
from test_mail_capture import AUTH, TOKEN
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app as cli_app
from fathom.core import issue_todos as jt
from fathom.core.actions import scan_actions
from fathom.core.quick_capture import add_capture
from fathom.core.vault import Vault
from fathom.web.app import create_app


def _todos(env):
    return {a.id: a for a in scan_actions(Vault(env.vault))}


@pytest.fixture
def env(base_env, monkeypatch):  # noqa: F811
    from fathom.core import dummy

    monkeypatch.setattr(dummy, "enabled", lambda: True)
    v = Vault(base_env.vault)
    inbox = base_env.vault / "wiki/inbox.md"
    inbox.parent.mkdir(parents=True, exist_ok=True)
    inbox.write_text(
        "# Inbox\n\n## To-dos\n\n"
        "- [ ] Ship the export 🎫 ABC-1 ^a-aaa1\n"
        "- [ ] Fix login 🎫 ABC-2 ^a-aaa2\n"
        "- [x] Write the runbook 🎫 ABC-3 ^a-aaa3\n"
        "- [ ] Not linked ^a-aaa4\n",
        encoding="utf-8",
    )
    v.commit("todos")
    jt.set_dummy(base_env.home, "ABC-1", "Done", True)
    jt.set_dummy(base_env.home, "ABC-2", "In Progress", False)
    jt.set_dummy(base_env.home, "ABC-3", "In Review", False)
    return base_env


def test_keys_and_capture():
    assert jt.key_of("Ship it 🎫 ABC-12") == "ABC-12"
    assert jt.key_of("ABC-12 alone") is None
    assert jt.mark_keys("Fix login issue ABC-2 by friday") == "Fix login 🎫 ABC-2 by friday"
    assert jt.mark_keys("Ticket: OPS-77 first") == "🎫 OPS-77 first"
    assert jt.mark_keys("issue abc-2 lower") == "issue abc-2 lower"
    # other trackers write their issues differently
    for key in ("#123", "team/repo#123", "INC0012345"):
        assert jt.mark_keys(f"Fix it, ticket {key} today") == f"Fix it, 🎫 {key} today"
        assert jt.key_of(f"Fix it 🎫 {key}") == key
    for words in ("issue 3 invoices", "issue Q4 invoices", "the issue with login"):
        assert jt.mark_keys(words) == words


def test_quick_capture_links_the_issue(env):
    cap = add_capture(Vault(env.vault), "Review the PR issue ABC-9 tomorrow")
    assert "🎫 ABC-9" in cap.text
    assert [k for _, k in jt.linked(Vault(env.vault))][-1] == "ABC-9"


def test_done_in_the_tracker_ticks_and_ticked_here_offers(env):
    r = jt.run_check(env.home)
    assert (r.ticked, r.offered, r.failed) == (1, 1, 0)
    todos = _todos(env)
    assert todos["aaa1"].done and not todos["aaa2"].done
    log = subprocess.run(
        ["git", "-C", str(env.vault), "log", "--format=%s", "-1"],
        capture_output=True, text=True, check=True,
    ).stdout
    assert log.strip() == "fathom: action aaa1 done (issue ABC-1: Done)"
    [o] = jt.offers(env.home)
    assert (o.key, o.status, o.text) == ("ABC-3", "In Review", "Write the runbook")
    # asked once: the next check offers nothing new
    assert jt.run_check(env.home).offered == 0
    assert jt.answer(env.home, o.id, True) == "ABC-3 moved to Done"
    assert jt.offers(env.home) == []
    assert jt._dummy_load(env.home)["ABC-3"]["category"] == "done"


def test_dismiss_is_for_good(env):
    jt.run_check(env.home)
    [o] = jt.offers(env.home)
    assert jt.answer(env.home, o.id, False) == "ABC-3 left as it is"
    assert jt.run_check(env.home).offered == 0
    with pytest.raises(KeyError):
        jt.answer(env.home, o.id, True)


def test_dry_run_changes_nothing(env):
    r = jt.run_check(env.home, dry_run=True)
    assert r.ticked == 1 and not _todos(env)["aaa1"].done
    assert jt.offers(env.home) == []


def test_an_unknown_issue_is_reported(env):
    inbox = env.vault / "wiki/inbox.md"
    inbox.write_text(inbox.read_text() + "- [ ] Ghost 🎫 ZZZ-404 ^a-aaa5\n", encoding="utf-8")
    r = jt.run_check(env.home)
    assert r.failed == 1 and any("ZZZ-404: not read" in line for line in r.lines)


GROUPED = """issue_todos:
  source:
    server: tracker
    get: {tool: read_issue, args: {site: s1, issue: "{key}"}, status: fields.status, category: fields.group}
    transitions: {tool: list_moves, args: {issue: "{key}"}, items: moves, category: to.group}
    transition: {tool: move_issue, args: {issue: "{key}", move: {id: "{transition}"}}}
"""
PLAIN = """issue_todos:
  source:
    server: tracker
    get: {tool: issue_read, args: {number: "{number}"}, status: state}
    transition: {tool: issue_write, args: {number: "{number}", state: closed}}
"""


def _tracker(base_env, monkeypatch, config, answers):  # noqa: F811
    cfg = base_env.home / "config.yaml"
    cfg.write_text(cfg.read_text() + config)
    calls = []

    class Hub:
        def call_full(self, server, tool, args, max_chars=0):
            calls.append((tool, args))
            return answers[tool]

    monkeypatch.setattr("fathom.core.doctor.open_hub", lambda *a: contextlib.nullcontext(Hub()))
    return calls


def test_a_tracker_that_groups_statuses_and_lists_moves(base_env, monkeypatch):  # noqa: F811
    calls = _tracker(base_env, monkeypatch, GROUPED, {
        "read_issue": json.dumps({"fields": {"status": "Shipped", "group": "Done"}}),
        "list_moves": json.dumps({"moves": [
            {"id": 11, "name": "Start", "to": {"group": "doing"}},
            {"id": 31, "name": "Ship", "to": {"group": "done"}},
        ]}),
        "move_issue": "Moved.",
    })
    spec = jt.source(base_env.home)
    with contextlib.ExitStack() as stack:
        t = jt._Tracker(base_env.home, None, spec, stack)
        assert t.status("ABC-1") == ("Shipped", True)
        assert t.move_to_done("ABC-1") == "Ship"
    assert calls[0] == ("read_issue", {"site": "s1", "issue": "ABC-1"})
    assert calls[-1] == ("move_issue", {"issue": "ABC-1", "move": {"id": "31"}})
    (base_env.home / "mcp_tools.json").write_text(
        json.dumps({"servers": {"tracker": {"tools": {"read_issue": {"permission": "deny"}}}}})
    )
    with contextlib.ExitStack() as stack, pytest.raises(jt.IssueError, match="Block"):
        jt._Tracker(base_env.home, None, spec, stack).status("ABC-1")


def test_a_tracker_with_only_open_and_closed(base_env, monkeypatch):  # noqa: F811
    answers = {"issue_read": json.dumps({"state": "open"}), "issue_write": "ok"}
    calls = _tracker(base_env, monkeypatch, PLAIN, answers)
    with contextlib.ExitStack() as stack:
        t = jt._Tracker(base_env.home, None, jt.source(base_env.home), stack)
        assert t.status("team/repo#12") == ("open", False)
        answers["issue_read"] = json.dumps({"state": "closed"})
        assert t.status("team/repo#12") == ("closed", True)
        assert t.move_to_done("team/repo#12") == "done"
    assert calls[-1] == ("issue_write", {"number": 12, "state": "closed"})


def test_no_tracker_says_how(base_env):  # noqa: F811
    with pytest.raises(jt.IssueError, match="Issue tracker"):
        jt.run_check(base_env.home)


def test_cli_and_web(env):
    runner = CliRunner()
    r = runner.invoke(cli_app, ["issue-todos", "--dry-run"])
    assert r.exit_code == 0, r.output
    assert "would tick 'Ship the export" in r.output
    r = runner.invoke(cli_app, ["issue-todos"])
    assert "1 ticked, 1 offered" in r.output
    r = runner.invoke(cli_app, ["issue-todos", "offers"])
    assert "ABC-3 is In Review" in r.output
    with TestClient(create_app(env.home, TOKEN)) as client:
        _web(client)


def _web(client):
    offers = client.get("/api/issue-todos/offers", headers=AUTH).json()["offers"]
    oid = offers[0]["id"]
    got = client.post(f"/api/issue-todos/offers/{oid}", headers=AUTH, json={"decision": "move"})
    assert got.json() == {"result": "ABC-3 moved to Done"}
    s = client.get("/api/settings/issue-todos", headers=AUTH).json()
    assert s["linked"] == 3 and s["waiting"] == 0 and s["source"] == "the dummy tracker (dummy mode)"
    put = client.put("/api/settings/issue-todos", headers=AUTH, json={"enabled": True})
    assert put.json()["enabled"] is True
    assert client.post("/api/issue-todos/check", headers=AUTH).status_code == 200

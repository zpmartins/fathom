"""Agent dry run: what an agent would read, call and
write, without doing it. Offline: the scripted fake chat model, a fake MCP
mail server; no live model."""

from __future__ import annotations

import json
import subprocess

import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import (
    add_rules,
    call,
    mail_env,
    mail_log,
    task,
    tool_messages,
)
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app as cli_app
from fathom.core import dry_run


@pytest.fixture
def env(base_env):  # noqa: F811
    mail_env(base_env)
    page = base_env.vault / "wiki" / "billing.md"
    page.write_text("# Billing\n\nInvoices go out on the 5th.\n", encoding="utf-8")
    subprocess.run(
        ["git", "-C", str(base_env.vault), "add", "-A"], check=True, capture_output=True
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(base_env.vault),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "commit",
            "-qm",
            "page",
        ],
        check=True,
        capture_output=True,
    )
    return base_env


def head(env) -> str:
    return subprocess.run(
        ["git", "-C", str(env.vault), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def audit_lines(env) -> list[dict]:
    path = env.home / "audit.jsonl"
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text().splitlines()]


SCRIPT = [
    task("pay the invoices", "t1"),
    call("read_file", {"file_path": "/vault/wiki/billing.md"}, "r1"),
    call("search_messages", {"query": "invoice"}, "c1"),
    call("forward_message", {"id": "m2", "to": "ap@corp.example.com"}, "c2"),
    call(
        "send_message", {"to": "x@corp.example.com", "subject": "s", "body": "b"}, "c3"
    ),
    call("write_file", {"file_path": "/vault/wiki/new.md", "content": "x"}, "w1"),
]


def test_a_dry_run_reads_the_vault_and_does_nothing_else(env):
    add_rules(env, '{source: "mcp:mail", tool: "send_*", decision: deny}')
    env.model.script.extend([m.model_copy(deep=True) for m in SCRIPT])
    before = head(env)
    session = env.open()
    report = dry_run.run(
        session, "pay the invoices", "inbox", known_agents=lambda: {"inbox"}
    )
    # nothing sent, nothing written, nothing waits, nothing audited
    assert mail_log(env) == []
    assert not (env.vault / "wiki" / "new.md").exists()
    assert head(env) == before
    assert audit_lines(env) == []
    assert session.pending(report.thread_id) is None
    steps = {s.tool: s for s in report.steps}
    assert steps["task"].done and steps["task"].kind == "handoff"
    assert steps["read_file"].kind == "read"
    assert steps["read_file"].done and steps["read_file"].would == "run"
    assert not steps["search_messages"].done
    assert steps["search_messages"].source == "mcp:mail"
    assert steps["forward_message"].would == "ask"
    assert steps["send_message"].would == "block"
    assert steps["write_file"].would == "block"  # inbox has no files tool
    assert steps["send_message"].agent == "inbox"
    c = report.counts()
    assert c["read"] == 1 and c["block"] == 2 and c["ask"] >= 1
    # the agent read the real page, and was told the rest was not done
    texts = {m.name: str(m.content) for m in tool_messages(env)}
    assert "Invoices go out on the 5th" in texts["read_file"]
    assert texts["forward_message"].startswith("[dry run] Not done")
    assert "approval" in texts["forward_message"]
    assert "blocked" in texts["send_message"]
    # the thread is gone: not listed with the chats, no worklog turn
    assert report.thread_id not in session.thread_ids()
    turns = env.home / "turns.jsonl"
    assert not turns.exists() or report.thread_id not in turns.read_text()


def test_owner_edits_stay_uncommitted(env):
    """A dry run commits nothing: not even the owner's pending edits."""
    page = env.vault / "wiki" / "billing.md"
    page.write_text("# Billing\n\nInvoices go out on the 6th.\n", encoding="utf-8")
    env.model.script.extend([call("ls", {"path": "/vault/wiki"}, "l1")])
    before = head(env)
    report = dry_run.run(env.open(), "check billing", None)
    assert head(env) == before
    status = subprocess.run(
        ["git", "-C", str(env.vault), "status", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert "billing.md" in status
    assert report.steps and report.steps[0].tool == "ls"


def test_outside_content_is_judged_as_in_a_real_run(env):
    # search_messages runs freely by setting; after it, a write outside asks
    from fathom.core import mcp_tools as mt

    mt.set_permissions(
        env.home, "mail", {"search_messages": "allow", "forward_message": "allow"}
    )
    env.model.script.extend(
        [
            task("triage", "t1"),
            call("search_messages", {"query": "invoice"}, "c1"),
            call("forward_message", {"id": "m2", "to": "ap@corp.example.com"}, "c2"),
        ]
    )
    session = env.open()
    report = dry_run.run(session, "triage", "inbox")
    steps = {s.tool: s for s in report.steps}
    assert steps["search_messages"].would == "run" and not steps["search_messages"].done
    assert steps["forward_message"].would == "ask"
    assert "outside content" in (steps["forward_message"].reason or "")
    assert mail_log(env) == []
    # the mark does not outlive the dry run
    import sqlite3

    conn = sqlite3.connect(env.home / "state.sqlite")
    try:
        rows = conn.execute(
            "SELECT count(*) FROM outside_content WHERE thread_id = ?",
            (report.thread_id,),
        ).fetchone()
    except sqlite3.OperationalError:
        rows = (0,)
    finally:
        conn.close()
    assert rows == (0,)


def test_ask_user_never_waits(env):
    env.model.script.extend([call("ask_user", {"questions": ["Which month?"]}, "q1")])
    session = env.open()
    report = dry_run.run(session, "close the books")
    assert report.agent is None
    [step] = report.steps
    assert step.tool == "ask_user" and step.would == "ask" and not step.done
    assert session.pending(report.thread_id) is None
    texts = {m.name: str(m.content) for m in tool_messages(env)}
    assert texts["ask_user"].startswith("[dry run] Not asked")


def test_errors(env):
    session = env.open()
    with pytest.raises(dry_run.DryRunError, match="say what"):
        dry_run.run(session, "  ")
    with pytest.raises(dry_run.DryRunError, match="no agent named"):
        dry_run.run(session, "x", "nobody", known_agents=lambda: {"inbox"})
    with pytest.raises(dry_run.DryRunError, match="longer than"):
        dry_run.run(session, "x" * 5000)


def test_real_runs_are_unchanged(env):
    env.model.script.extend(
        [task("triage", "t1"), call("search_messages", {"query": "invoice"}, "c1")]
    )
    session = env.open()
    session.send("chat-1", "triage")
    # a real run calls the server (the dry run never does)
    assert [e["tool"] for e in mail_log(env)] == ["search_messages"]
    assert not dry_run.is_dry("chat-1") and dry_run.is_dry("dryrun-x")


def test_steps_are_capped(env, monkeypatch):
    monkeypatch.setattr(dry_run, "MAX_STEPS", 1)
    env.model.script.extend(
        [
            call("ls", {"path": "/vault/wiki"}, "l1"),
            call("ls", {"path": "/vault"}, "l2"),
        ]
    )
    report = dry_run.run(env.open(), "look around")
    assert len(report.steps) == 1 and report.more == 1
    assert report.to_json()["more"] == 1


def test_request_text_and_thread():
    assert (
        dry_run.request_text("inbox", " pay the invoices ")
        == "Use the inbox agent for this:\npay the invoices"
    )
    assert dry_run.request_text(None, "hello") == "hello"
    assert dry_run.new_thread("my agent!").startswith("dryrun-my-agent-")


def test_cli(env):
    env.model.script.extend([m.model_copy(deep=True) for m in SCRIPT])
    r = CliRunner().invoke(
        cli_app, ["dry-run", "--agent", "inbox", "pay", "the", "invoices"]
    )
    assert r.exit_code == 0, r.output
    assert "read" in r.stdout and "would ask" in r.stdout
    assert "inbox · forward_message" in r.stdout
    assert "Nothing was written or" in r.stdout
    assert mail_log(env) == []
    r = CliRunner().invoke(cli_app, ["dry-run", "--agent", "nobody", "x"])
    assert r.exit_code != 0 and "no agent named" in r.output
    r = CliRunner().invoke(cli_app, ["dry-run", "--routine", "nope"])
    assert r.exit_code != 0 and "unknown routine" in r.output
    r = CliRunner().invoke(cli_app, ["dry-run", "--routine", "daily-brief", "x"])
    assert r.exit_code != 0 and "not both" in r.output


def test_cli_json_and_routine(env):
    env.model.script.extend([call("ls", {"path": "/vault/wiki"}, "l1")])
    r = CliRunner().invoke(cli_app, ["dry-run", "--routine", "daily-brief", "--json"])
    assert r.exit_code == 0, r.output
    data = json.loads(r.stdout)
    assert data["message"].startswith("Routine 'daily-brief'")
    assert data["counts"]["read"] == 1 and data["steps"][0]["tool"] == "ls"


def test_web(env):
    from fathom.web.app import create_app

    token = "test-token-123456"
    auth = {"Authorization": f"Bearer {token}"}
    env.model.script.extend([m.model_copy(deep=True) for m in SCRIPT])
    with TestClient(create_app(env.home, token)) as c:
        r = c.post(
            "/api/dry-run",
            headers=auth,
            json={"message": "pay the invoices", "agent": "inbox"},
        )
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["agent"] == "inbox" and data["counts"]["block"] == 1
        assert data["steps"][0]["kind"] == "handoff"
        assert {s["tool"] for s in data["steps"]} >= {"read_file", "forward_message"}
        bad = c.post(
            "/api/dry-run", headers=auth, json={"message": "x", "agent": "nobody"}
        )
        assert bad.status_code == 422
        threads = c.get("/api/threads", headers=auth).json()["threads"]
        assert not any(t["id"].startswith("dryrun-") for t in threads)
    assert mail_log(env) == []

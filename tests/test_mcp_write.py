"""The MCP write group and the queue of calls waiting for the owner (F-028). Offline."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime, timedelta
from importlib import resources

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from mcp.types import Implementation
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import mcp_write
from fathom.core.mcp_server import build_server
from fathom.core.secrets import set_secret
from fathom.core.vault import Vault
from fathom.web.app import create_app

runner = CliRunner()
SECRET = "mcp-write-secret-13579"
TOKEN = "test-token-123456"
PLATFORM = """---
type: platform
title: Billing
---
# Billing

## Status

Green.

## Recent decisions

- Use Stripe.

## Next steps
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    vault_dir = tmp_path / "vault"
    (home / "config.yaml").write_text(
        f"vault: {vault_dir}\n"
        "models:\n  main: {provider: anthropic, model: x}\n"
        "orchestrator:\n  model: main\n"
        "search:\n  embedding_profile: null\n"
        "mcp_server:\n  expose: [read, write]\n",
        encoding="utf-8",
    )
    src = resources.files("fathom.resources") / "defaults" / "approvals.yaml"
    with resources.as_file(src) as p:
        shutil.copy(p, home / "approvals.yaml")
    monkeypatch.setenv("FATHOM_HOME", str(home))
    monkeypatch.delenv("FATHOM_VAULT", raising=False)
    v = Vault(vault_dir)
    v.init()
    for rel, text in {
        "wiki/platforms/billing.md": PLATFORM,
        "wiki/people/ana.md": "---\ntype: person\ntitle: Ana\n---\n# Ana\n",
        "wiki/initiatives/move.md": (
            "---\ntype: initiative\ntitle: Move\n---\n# Move\n\n## Tasks\n\n"
            "- [ ] Cut over billing ^a-k7q2\n"
        ),
    }.items():
        path = vault_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    v.commit("seed")
    set_secret(home, "CRM_TOKEN", SECRET)
    return home


def vault_of(home) -> Vault:
    return Vault(home.parent / "vault")


def call(home, tool: str, args: dict | None = None, client: str = "claude-code"):
    async def go():
        server = build_server(home)
        try:
            async with Client(
                server, client_info=Implementation(name=client, version="1")
            ) as s:
                if tool == "__list__":
                    return [t.name for t in (await s.list_tools()).tools]
                res = await s.call_tool(tool, args or {})
                return "\n".join(c.text for c in res.content)
        finally:
            server.reader.close()

    return anyio.run(go)


def audit(home) -> list[dict]:
    lines = (home / "audit.jsonl").read_text().splitlines()
    return [json.loads(x) for x in lines if '"fathom-mcp"' in x]


# -- the writes themselves ------------------------------------------------------


def test_add_decision_files_a_dated_line(home):
    v = vault_of(home)
    out = mcp_write.add_decision(
        v,
        "[[Billing]]",
        "Retry failed charges [[x]] twice",
        "card networks <!-- x -->",
        client="cc",
    )
    assert out.startswith("Filed on [[billing]]")
    text = (v.root / "wiki/platforms/billing.md").read_text()
    section = text.split("## Recent decisions")[1].split("## Next steps")[0]
    assert "- Use Stripe." in section
    today = datetime.now().date().isoformat()
    assert (
        f"- {today}: Retry failed charges x twice Why: card networks x (filed by cc)"
        in section
    )
    assert "decision | [[billing]] (cc)" in (v.root / "wiki/log.md").read_text()
    assert not v.is_dirty()
    with pytest.raises(mcp_write.WriteError, match="not a platform"):
        mcp_write.add_decision(v, "ana", "x")
    with pytest.raises(mcp_write.WriteError, match="no page"):
        mcp_write.add_decision(v, "nowhere", "x")
    with pytest.raises(mcp_write.WriteError, match="empty"):
        mcp_write.add_decision(v, "billing", "  ")
    with pytest.raises(mcp_write.WriteError):
        mcp_write.add_decision(v, "wiki/../AGENTS.md", "x")


def test_a_page_without_the_section_gets_one(home):
    v = vault_of(home)
    mcp_write.add_decision(v, "move", "Freeze changes in March")
    text = (v.root / "wiki/initiatives/move.md").read_text()
    assert "## Recent decisions\n\n- " in text and "Freeze changes in March" in text


def test_add_source_and_update_action(home):
    v = vault_of(home)
    out = mcp_write.add_source(v, "Retry design", "# Retries\n\nTwice.\n", "code")
    assert (
        out.startswith("Saved raw/code/")
        and "Retries" in next((v.root / "raw/code").glob("*.md")).read_text()
    )
    with pytest.raises(mcp_write.WriteError, match="invalid source kind"):
        mcp_write.add_source(v, "x", "y", "../etc")
    with pytest.raises(mcp_write.WriteError, match="empty"):
        mcp_write.add_source(v, "x", " ")
    assert "done" in mcp_write.update_action(v, "^a-k7q2", True)
    assert "- [x] Cut over billing" in (v.root / "wiki/initiatives/move.md").read_text()
    with pytest.raises(mcp_write.WriteError, match="no task"):
        mcp_write.update_action(v, "zzzz", True)
    assert not v.is_dirty()


# -- over MCP: the policy asks, the call waits ---------------------------------


def test_write_tools_are_listed_with_the_group(home):
    tools = call(home, "__list__")
    assert {"add_decision", "add_source", "update_action", "approval_status"} <= set(
        tools
    )


def test_a_write_waits_for_the_owner_then_runs(home):
    v = vault_of(home)
    out = json.loads(
        call(home, "add_decision", {"page": "billing", "decision": f"Rotate {SECRET}"})
    )
    assert out["status"] == "pending_approval"
    aid = out["approval_id"]
    assert "Rotate" not in (v.root / "wiki/platforms/billing.md").read_text()
    last = audit(home)[-1]
    assert last["decision"] == "ask" and last["approval_id"] == aid
    assert SECRET not in json.dumps(audit(home))
    status = json.loads(call(home, "approval_status", {"approval_id": aid}))
    assert status["status"] == "pending"

    # the owner sees it, masked, and approves it on the command line
    r = runner.invoke(app, ["mcp", "pending"])
    assert aid in r.output and "claude-code" in r.output and SECRET not in r.output
    r = runner.invoke(app, ["mcp", "approve", aid])
    assert r.exit_code == 0, r.output
    assert f"{aid} approved: Filed on [[billing]]" in r.output
    text = (v.root / "wiki/platforms/billing.md").read_text()
    assert "(filed by claude-code)" in text
    status = json.loads(call(home, "approval_status", {"approval_id": aid}))
    assert status["status"] == "approved" and status["result"].startswith("Filed on")
    assert SECRET not in json.dumps(status)  # the result is masked for the client
    owner = audit(home)[-2]  # then the approval_status call
    assert owner["approver"] == "owner" and owner["outcome"] == "approved"
    # answered once only
    assert runner.invoke(app, ["mcp", "approve", aid]).exit_code == 1
    assert runner.invoke(app, ["mcp", "reject", "m-nope"]).exit_code == 1
    assert (
        json.loads(call(home, "approval_status", {"approval_id": "m-nope"}))["status"]
        == "unknown"
    )


def test_rejected_and_failed_calls(home):
    aid = json.loads(call(home, "update_action", {"action_id": "zzzz", "done": True}))[
        "approval_id"
    ]
    r = runner.invoke(app, ["mcp", "approve", aid])
    assert r.exit_code == 1 and "failed" in r.output and "no task" in r.output
    aid = json.loads(call(home, "add_source", {"title": "Notes", "content": "x"}))[
        "approval_id"
    ]
    r = runner.invoke(app, ["mcp", "reject", aid])
    assert r.exit_code == 0 and "rejected" in r.output
    assert not list((vault_of(home).root / "raw").rglob("*-notes.md"))
    assert (
        json.loads(call(home, "approval_status", {"approval_id": aid}))["status"]
        == "rejected"
    )
    rows = json.loads(runner.invoke(app, ["mcp", "pending", "--all", "--json"]).output)
    assert {r["status"] for r in rows} == {"failed", "rejected"}


def test_an_allow_rule_runs_at_once_and_deny_refuses(home):
    policy = home / "approvals.yaml"
    text = policy.read_text()
    policy.write_text(
        text.replace(
            "  - {source: fathom-mcp, tool: approval_status, decision: allow}\n",
            "  - {source: fathom-mcp, tool: approval_status, decision: allow}\n"
            '  - {source: fathom-mcp, agent: "mcp-client:claude-code", tool: add_decision, decision: allow}\n'
            "  - {source: fathom-mcp, tool: add_source, decision: deny}\n",
        )
    )
    out = call(home, "add_decision", {"page": "billing", "decision": "Ship it"})
    assert out.startswith("Filed on [[billing]]")
    out = call(home, "add_decision", {"page": "ana", "decision": "Ship it"})
    assert out.startswith("Not done:") and "not a platform" in out
    assert call(home, "add_source", {"title": "t", "content": "c"}).startswith("Denied")
    # another client still waits
    other = call(
        home, "add_decision", {"page": "billing", "decision": "x"}, client="ide"
    )
    assert json.loads(other)["status"] == "pending_approval"


def test_a_read_that_would_ask_is_still_refused(home):
    out = call(home, "approval_status", {"approval_id": "m-1"})
    assert json.loads(out)["status"] == "unknown"
    policy = home / "approvals.yaml"
    policy.write_text(
        policy.read_text().replace(
            "tool: approval_status, decision: allow",
            "tool: approval_status, decision: ask",
        )
    )
    assert call(home, "approval_status", {"approval_id": "m-1"}).startswith("Not run")
    assert mcp_write.items(home) == []  # never queued


def test_old_calls_expire_and_answered_ones_are_forgotten(home):
    item = mcp_write.enqueue(home, "add_source", {"title": "t", "content": "c"}, "x")
    old = mcp_write.enqueue(home, "add_source", {"title": "o", "content": "c"}, "x")
    data = json.loads((home / mcp_write.QUEUE_FILE).read_text())
    long_ago = (
        datetime.now(UTC) - timedelta(days=mcp_write.EXPIRE_DAYS + 1)
    ).isoformat()
    for d in data:
        if d["id"] == old.id:
            d["created"] = long_ago
    (home / mcp_write.QUEUE_FILE).write_text(json.dumps(data))
    assert [i.id for i in mcp_write.items(home)] == [item.id]
    assert mcp_write.get(home, old.id).status == "expired"
    with pytest.raises(ValueError, match="expired"):
        mcp_write.answer(home, old.id, True)
    very_old = (
        datetime.now(UTC) - timedelta(days=mcp_write.KEEP_DONE_DAYS + 9)
    ).isoformat()
    data = json.loads((home / mcp_write.QUEUE_FILE).read_text())
    for d in data:
        if d["id"] == old.id:
            d["decided"] = very_old
    (home / mcp_write.QUEUE_FILE).write_text(json.dumps(data))
    assert mcp_write.get(home, old.id) is None
    assert oct((home / mcp_write.QUEUE_FILE).stat().st_mode & 0o777) == "0o600"
    # a broken queue file holds nothing
    (home / mcp_write.QUEUE_FILE).write_text("{not json")
    assert mcp_write.items(home) == []


# -- the web UI ------------------------------------------------------------------


def test_web_lists_and_answers(home):
    aid = json.loads(
        call(home, "add_source", {"title": "Design", "content": f"Body {SECRET}"})
    )["approval_id"]
    with TestClient(create_app(home, TOKEN)) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        rows = c.get("/api/mcp/pending").json()["pending"]
        assert [r["id"] for r in rows] == [aid]
        assert rows[0]["what"].startswith("Save a source (docs): Design")
        assert SECRET not in json.dumps(rows) and "Body ***" in rows[0]["preview"]
        r = c.post(f"/api/mcp/pending/{aid}", json={"decision": "approve"})
        assert r.status_code == 200 and r.json()["status"] == "approved"
        assert (
            c.post(f"/api/mcp/pending/{aid}", json={"decision": "reject"}).status_code
            == 409
        )
        assert (
            c.post("/api/mcp/pending/m-x", json={"decision": "reject"}).status_code
            == 404
        )
        assert (
            c.post(f"/api/mcp/pending/{aid}", json={"decision": "maybe"}).status_code
            == 422
        )
        assert c.get("/api/mcp/pending").json()["pending"] == []
        assert (
            c.get("/api/mcp/pending", headers={"Authorization": ""}).status_code == 401
        )
    assert list((vault_of(home).root / "raw/docs").glob("*-design.md"))


def test_a_busy_vault_never_holds_the_caller(home):
    import threading

    v = vault_of(home)
    aid = json.loads(call(home, "add_source", {"title": "Busy", "content": "x"}))[
        "approval_id"
    ]
    held, release = threading.Event(), threading.Event()

    def hold():
        with Vault(v.root).lock():
            held.set()
            release.wait(10)

    t = threading.Thread(target=hold)
    t.start()
    held.wait(5)
    try:
        r = runner.invoke(app, ["mcp", "approve", aid])
        assert r.exit_code == 1 and "busy" in r.output and "still waits" in r.output
        assert mcp_write.get(home, aid).status == "pending"
        with pytest.raises(RuntimeError):
            mcp_write.add_decision(Vault(v.root), "billing", "x")
    finally:
        release.set()
        t.join()
    assert runner.invoke(app, ["mcp", "approve", aid]).exit_code == 0

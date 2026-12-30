"""Drafted replies: the draft_reply tool, the drafts store, /api/drafts and
`fathom drafts`. Offline."""

# ruff: noqa: F811
from __future__ import annotations

import stat

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from test_mcp_agents import call, task, tool_messages, write_agent
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app as cli
from fathom.core import drafts
from fathom.core.config import DraftsCfg
from fathom.core.policy import ToolCall, load_default_policy
from fathom.core.registry import _CORE_TOOL_MAP
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault
from fathom.web.app import create_app

TOKEN = "test-token-123456"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def env(base_env):
    return base_env


@pytest.fixture
def client(env):
    with TestClient(create_app(env.home, TOKEN)) as c:
        c.headers.update(AUTH)
        yield c


def make(env, **kw) -> drafts.Draft:
    args = {
        "channel": "mail",
        "to": ["ana@corp.example.com"],
        "subject": "Re: numbers",
        "body": "Hi Ana,\n\nHere they are.\n",
        "in_reply_to": "m1",
        "about": "Ana asks for the numbers",
    }
    return drafts.create(env.home, **(args | kw))


# -- store -------------------------------------------------------------------------


def test_drafts_are_private_files_outside_the_vault(env):
    d = make(env, to="ana@corp.example.com; bo@corp.example.com")
    assert drafts.valid_id(d.id)
    path = env.home / "drafts" / f"{d.id}.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE((env.home / "drafts").stat().st_mode) == 0o700
    assert d.to == ["ana@corp.example.com", "bo@corp.example.com"]
    assert not any(p.name.endswith(".json") for p in env.vault.rglob("*"))
    assert [x.id for x in drafts.all_drafts(env.home)] == [d.id]


def test_draft_validation(env):
    with pytest.raises(ValueError, match="channel"):
        make(env, channel="sms")
    with pytest.raises(ValueError, match="body"):
        make(env, body="  ")
    with pytest.raises(ValueError, match="recipient"):
        make(env, to=[], in_reply_to="")
    with pytest.raises(KeyError):
        drafts.load(env.home, "../config")


def test_update_reopen_and_discard(env):
    d = make(env)
    d2 = drafts.update(
        env.home, d.id, {"body": "Shorter.", "cc": "lee@corp.example.com"}
    )
    assert d2.body == "Shorter." and d2.cc == ["lee@corp.example.com"]
    with pytest.raises(ValueError):
        drafts.update(env.home, d.id, {"body": ""})
    drafts.mark_sending(env.home, d.id, "draft-send-x")
    with pytest.raises(ValueError, match="being sent"):
        drafts.update(env.home, d.id, {"body": "again"})
    assert drafts.reopen(env.home, d.id).status == "draft"
    drafts.discard(env.home, d.id)
    assert drafts.all_drafts(env.home) == []
    with pytest.raises(KeyError):
        drafts.discard(env.home, d.id)


def test_send_request_quotes_the_text_exactly(env):
    d = make(env, cc=["lee@corp.example.com"])
    text = drafts.send_request(d)
    assert "`mail` MCP server" in text and "'m1'" in text and "reply tool" in text
    assert "<<<\nHi Ana,\n\nHere they are.\n\n>>>" in text
    assert "Cc: lee@corp.example.com" in text
    chat = make(env, channel="chat", in_reply_to="chat-9")
    text = drafts.send_request(chat)
    assert "`chat` MCP server" in text and "chat 'chat-9'" in text
    # the owner says which servers send
    text = drafts.send_request(chat, DraftsCfg(chat_server="talk"))
    assert "`talk` MCP server" in text
    fresh = drafts.send_request(make(env, in_reply_to=""))
    assert "new message" in fresh


# -- the tool ----------------------------------------------------------------------


def test_draft_reply_tool_saves_and_never_sends(env):
    assert _CORE_TOOL_MAP["drafts"] == ("draft_reply",)
    tool = make_core_tools(Vault(env.vault), home=env.home)["draft_reply"]
    out = tool.invoke(
        {"channel": "mail", "body": "Yes, Thursday works.", "in_reply_to": "m7"}
    )
    assert "saved for the owner to review (not sent)" in out
    (d,) = drafts.all_drafts(env.home)
    assert d.in_reply_to == "m7" and d.status == "draft"
    assert tool.invoke({"channel": "fax", "body": "x", "to": ["a"]}).startswith("Error")
    no_home = make_core_tools(Vault(env.vault))["draft_reply"]
    assert no_home.invoke({"channel": "mail", "body": "x", "to": ["a"]}).startswith(
        "Error"
    )


def test_draft_reply_runs_without_asking_by_default(env):
    call_ = ToolCall("draft_reply", "builtin", "inbox-calendar", {}, None)
    assert load_default_policy().decide(call_).decision == "allow"


def test_an_agent_with_the_drafts_group_saves_a_draft(env):
    write_agent(env, "inbox", ["drafts"])
    env.model.script.extend(
        [
            task("draft a reply", "t1"),
            call(
                "draft_reply",
                {"channel": "mail", "body": "Will do.", "to": ["ana@corp.example.com"]},
                "d1",
            ),
            AIMessage("Drafted."),
            AIMessage("A draft waits for you."),
        ]
    )
    session = env.open()
    result = session.send("chat-1", "draft a reply to Ana")
    assert result.interrupt is None
    (d,) = drafts.all_drafts(env.home)
    assert d.agent_thread == "chat-1" and d.body == "Will do."
    assert any(m.name == "draft_reply" for m in tool_messages(env))


# -- web ---------------------------------------------------------------------------


def test_list_edit_and_discard_over_the_api(env, client):
    d = make(env)
    data = client.get("/api/drafts").json()
    assert [x["id"] for x in data["drafts"]] == [d.id]
    assert data["drafts"][0]["waiting"] is False
    assert client.get("/api/today").json()["drafts"] == 1

    r = client.put(f"/api/drafts/{d.id}", json={"body": "Edited.", "to": ["x@y.z"]})
    assert r.status_code == 200, r.text
    assert drafts.load(env.home, d.id).body == "Edited."
    assert client.put(f"/api/drafts/{d.id}", json={"body": " "}).status_code == 422
    assert (
        client.put(f"/api/drafts/{d.id}", json={"status": "sending"}).status_code == 422
    )
    assert client.put("/api/drafts/d-zzzzzzzz", json={"body": "x"}).status_code == 404
    assert client.delete(f"/api/drafts/{d.id}").json() == {"ok": True}
    assert client.get("/api/drafts").json()["drafts"] == []


def test_send_starts_one_turn_and_waits_for_approval(env, client):
    (env.vault / "wiki").mkdir(exist_ok=True)
    (env.vault / "wiki" / "x.md").write_text("# X\n", encoding="utf-8")
    Vault(env.vault).commit("seed")
    d = make(env)
    # The send turn stops on a call that asks (a delete asks by default).
    env.model.script.append(call("delete", {"file_path": "/vault/wiki/x.md"}, "c1"))
    r = client.post(f"/api/drafts/{d.id}/send")
    assert r.status_code == 200, r.text
    body = r.json()
    thread = body["thread_id"]
    assert thread.startswith(f"draft-send-{d.id}-") and body["interrupt"]
    sent_text = env.model.seen[0][-1].content
    assert "<<<\nHi Ana,\n\nHere they are.\n\n>>>" in sent_text

    listed = client.get("/api/drafts").json()["drafts"][0]
    assert listed["status"] == "sending" and listed["waiting"] is True
    assert client.get("/api/today").json()["drafts"] == 0
    # no second send, no edit, no reopen while the approval waits
    assert client.post(f"/api/drafts/{d.id}/send").status_code == 409
    assert client.put(f"/api/drafts/{d.id}", json={"body": "x"}).status_code == 409
    assert client.post(f"/api/drafts/{d.id}/reopen").status_code == 409

    env.model.script.append(AIMessage("Not sent."))
    client.post(
        f"/api/approvals/{thread}",
        json={"interrupt_id": body["interrupt"]["id"], "value": {"type": "reject"}},
    )
    listed = client.get("/api/drafts").json()["drafts"][0]
    assert listed["waiting"] is False
    assert client.post(f"/api/drafts/{d.id}/reopen").json()["status"] == "draft"
    # a second try starts on a fresh thread
    env.model.script.append(AIMessage("Sent."))
    again = client.post(f"/api/drafts/{d.id}/send").json()
    assert again["thread_id"].startswith(f"draft-send-{d.id}-")
    assert again["thread_id"] != thread and again["interrupt"] is None


def test_the_budget_reopens_a_draft_only_when_nothing_ran(env, client):
    text = (env.home / "config.yaml").read_text()
    priced = text.replace("model: x}", "model: x, price: {input: 1, output: 1}}")
    (env.home / "config.yaml").write_text(priced + "budget: {monthly_usd: 1}\n")
    step = call("ls", {"path": "/"}, "c1")
    n = 1_000_000
    step.usage_metadata = {"input_tokens": n, "output_tokens": 0, "total_tokens": n}
    env.model.script.append(step)
    d = make(env)
    assert client.post(f"/api/drafts/{d.id}/send").status_code == 429
    # it may have been sent before the budget ran out: the owner looks first
    assert drafts.load(env.home, d.id).status == "sending"
    other = make(env)
    assert client.post(f"/api/drafts/{other.id}/send").status_code == 429
    assert drafts.load(env.home, other.id).status == "draft"


# -- CLI ---------------------------------------------------------------------------


def test_cli_lists_shows_and_discards(env):
    d = make(env)
    run = CliRunner().invoke
    out = run(cli, ["drafts", "list"])
    assert out.exit_code == 0 and d.id in out.output
    out = run(cli, ["drafts", "show", d.id])
    assert "Subject: Re: numbers" in out.output and "Here they are." in out.output
    assert run(cli, ["drafts", "show", "d-zzzzzzzz"]).exit_code != 0
    drafts.mark_sending(env.home, d.id, "t")
    assert "(sending)" in run(cli, ["drafts", "list"]).output
    assert run(cli, ["drafts", "send", d.id]).exit_code != 0
    assert run(cli, ["drafts", "reopen", d.id]).exit_code == 0
    assert run(cli, ["drafts", "discard", d.id]).exit_code == 0
    assert "No drafted replies" in run(cli, ["drafts", "list"]).output

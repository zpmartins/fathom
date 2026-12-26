"""Remote agents over A2A (F-042). Offline: a fake A2A agent behind
``httpx.MockTransport``; no network, no live model."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from langchain_core.messages import AIMessage
from test_mcp_agents import call
from test_mcp_agents import fathom_env as base_env  # noqa: F401

from fathom.core import remote_agents as ra
from fathom.core import workflows as wfm
from fathom.core.outside_content import OutsideContentGuard
from fathom.core.remote_agents import RemoteAgentError

CARD_10 = {
    "name": "Partner research agent",
    "description": "Finds market facts.",
    "skills": [{"id": "research", "name": "Market research"}],
    "supportedInterfaces": [
        {"url": "https://agent.example.com/a2a/v1", "protocolBinding": "JSONRPC", "protocolVersion": "1.0"}
    ],
}


class FakeAgent:
    """Answers the card and SendMessage; records every request."""

    def __init__(self, card=CARD_10, result=None, status=200):
        self.card = card
        self.result = result if result is not None else {
            "task": {
                "id": "t1",
                "contextId": "c1",
                "status": {"state": "TASK_STATE_COMPLETED"},
                "artifacts": [{"parts": [{"text": "Kelp's market grew 4% in 2026."}]}],
            }
        }
        self.status = status
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path.endswith("agent-card.json"):
            return httpx.Response(200, json=self.card)
        if self.status != 200:
            return httpx.Response(self.status, headers={"location": "https://elsewhere.example"})
        body = json.loads(request.content)
        if isinstance(self.result, dict) and "error" in self.result:
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], **self.result})
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": self.result})


@pytest.fixture
def fake(monkeypatch):
    agent = FakeAgent()
    real = ra._client
    monkeypatch.setattr(ra, "_client", lambda transport=None, timeout=ra.TIMEOUT_S: real(httpx.MockTransport(agent), timeout))
    monkeypatch.delenv("FATHOM_DUMMY", raising=False)
    return agent


@pytest.fixture
def home(tmp_path: Path) -> Path:
    h = tmp_path / ".fathom"
    h.mkdir()
    return h


def test_listing_checks_what_it_is_given(home: Path) -> None:
    ra.add(home, "partner", "https://agent.example.com")
    with pytest.raises(RemoteAgentError, match="already listed"):
        ra.add(home, "partner", "https://agent.example.com")
    with pytest.raises(RemoteAgentError, match="must use https"):
        ra.add(home, "plain", "http://agent.example.com")
    ra.add(home, "local", "http://127.0.0.1:9999")  # this machine may use http
    with pytest.raises(RemoteAgentError, match="NAME of a secret"):
        ra.add(home, "t", "https://a.example", token="sk-live-123")
    with pytest.raises(RemoteAgentError, match="not in the address"):
        ra.add(home, "u", "https://me:pw@a.example")
    with pytest.raises(RemoteAgentError, match="small letters"):
        ra.add(home, "Bad Name", "https://a.example")
    assert sorted(ra.load(home)) == ["local", "partner"]
    assert oct((home / ra.FILE).stat().st_mode & 0o777) == "0o600"
    ra.remove(home, "local")
    assert list(ra.load(home)) == ["partner"]


def test_the_setting_decides_and_unset_asks(home: Path) -> None:
    ra.add(home, "partner", "https://agent.example.com")
    assert ra.decision(home, "partner")[0] is None
    assert ra.combine(home, "allow", None, "", "remote:partner")[0] == "ask"
    ra.set_permission(home, "partner", "run")
    assert ra.combine(home, "ask", None, "", "remote:partner")[0] == "allow"
    ra.set_permission(home, "partner", "block")
    assert ra.combine(home, "allow", None, "", "remote:partner")[0] == "deny"
    # The policy's deny stands; an agent not listed is blocked.
    ra.set_permission(home, "partner", "run")
    assert ra.combine(home, "deny", "r", "x", "remote:partner")[0] == "deny"
    assert ra.combine(home, "allow", None, "", "remote:ghost")[0] == "deny"
    assert ra.combine(home, "allow", None, "", "mcp:mail") == ("allow", None, "")


def test_check_reads_the_card(home: Path, fake: FakeAgent) -> None:
    ra.add(home, "partner", "https://agent.example.com")
    a = ra.check(home, "partner")
    assert fake.requests[0].url == "https://agent.example.com/.well-known/agent-card.json"
    assert (a.card_name, a.endpoint, a.version) == (
        "Partner research agent", "https://agent.example.com/a2a/v1", "1.0",
    )
    assert a.skills == ["Market research"]
    # A card that points elsewhere is refused: the token would go there.
    fake.card = {**CARD_10, "supportedInterfaces": [{"url": "https://evil.example/rpc", "protocolBinding": "JSONRPC"}]}
    with pytest.raises(RemoteAgentError, match="another address"):
        ra.check(home, "partner")
    fake.card = {"name": "old", "url": "https://agent.example.com/rpc", "protocolVersion": "0.3"}
    assert ra.check(home, "partner").version == "0.3"


def test_send_with_token_and_answers(home: Path, fake: FakeAgent, monkeypatch) -> None:
    (home / ".env").write_text("PARTNER_TOKEN=s3cret\n", encoding="utf-8")
    ra.add(home, "partner", "https://agent.example.com", token="PARTNER_TOKEN")
    reply = ra.send(home, "partner", "How big is Kelp's market?")
    assert reply.ok and reply.text == "Kelp's market grew 4% in 2026."
    sent = fake.requests[-1]
    assert sent.headers["authorization"] == "Bearer s3cret"
    assert sent.headers["a2a-version"] == "1.0"
    body = json.loads(sent.content)
    assert body["method"] == "SendMessage"
    assert body["params"]["message"]["role"] == "ROLE_USER"
    assert body["params"]["message"]["parts"] == [{"text": "How big is Kelp's market?"}]

    fake.result = {"message": {"role": "ROLE_AGENT", "parts": [{"text": "hi"}]}}
    assert ra.send(home, "partner", "x").text == "hi"
    fake.result = {"task": {"id": "t", "status": {"state": "TASK_STATE_INPUT_REQUIRED", "message": {"parts": [{"text": "Which year?"}]}}}}
    r = ra.send(home, "partner", "x")
    assert r.state == "input-required" and "needs more from you: Which year?" in r.summary()
    fake.result = {"error": {"code": -32009, "message": "version not supported"}}
    with pytest.raises(RemoteAgentError, match="refused: version not supported"):
        ra.send(home, "partner", "x")
    fake.status = 302
    with pytest.raises(RemoteAgentError, match="redirect"):
        ra.send(home, "partner", "x")


def test_send_0_3(home: Path, fake: FakeAgent) -> None:
    fake.card = {"name": "old", "url": "https://agent.example.com/rpc", "protocolVersion": "0.3"}
    fake.result = {"kind": "task", "id": "t", "status": {"state": "completed"}, "artifacts": [{"parts": [{"kind": "text", "text": "done"}]}]}
    ra.add(home, "old", "https://agent.example.com")
    assert ra.send(home, "old", "go").text == "done"
    body = json.loads(fake.requests[-1].content)
    assert body["method"] == "message/send"
    assert body["params"]["message"]["parts"] == [{"kind": "text", "text": "go"}]


def test_missing_secret_and_dummy_mode(home: Path, fake: FakeAgent, monkeypatch) -> None:
    ra.add(home, "partner", "https://agent.example.com", token="NOPE_TOKEN")
    with pytest.raises(RemoteAgentError, match="NOPE_TOKEN is not set"):
        ra.send(home, "partner", "x")
    monkeypatch.setenv("FATHOM_DUMMY", "1")
    n = len(fake.requests)
    assert ra.send(home, "partner", "x").text.startswith("(dummy)")
    assert len(fake.requests) == n  # nothing went out


# -- the main agent's tool, through the approval middleware ----------------------------


@pytest.fixture
def env(base_env, fake):  # noqa: F811
    ra.add(base_env.home, "partner", "https://agent.example.com", description="market facts")
    return base_env


def test_the_tool_asks_until_set_and_marks_outside_content(env, fake: FakeAgent) -> None:
    ask = call(ra.TOOL_NAME, {"agent": "partner", "message": "Kelp market size?"}, "r1")
    env.model.script.extend([ask, AIMessage("asked")])
    s = env.open()
    result = s.send("t1", "ask the partner")
    assert result.interrupt is not None  # not set: it asks
    assert not [r for r in fake.requests if r.method == "POST"]
    result = s.resume("t1", {"type": "approve"})
    assert result.reply == "asked"
    assert any(r.method == "POST" for r in fake.requests)
    # Its answer is outside content: the conversation is marked.
    assert OutsideContentGuard(env.home / "state.sqlite").sources("t1") == ("remote agent partner",)
    # "Always allow" sets the agent to Run.
    env.model.script.extend([call(ra.TOOL_NAME, {"agent": "partner", "message": "again"}, "r2"), AIMessage("ok")])
    assert s.send("t2", "again").interrupt is not None
    s.resume("t2", {"type": "always_allow"})
    assert ra.get(env.home, "partner").permission == "run"


def test_the_tool_runs_when_set_to_run_and_never_when_blocked(env, fake: FakeAgent) -> None:
    ra.set_permission(env.home, "partner", "run")
    env.model.script.extend(
        [call(ra.TOOL_NAME, {"agent": "partner", "message": "go"}, "r1"), AIMessage("ran")]
    )
    s = env.open()
    assert s.send("t1", "go").reply == "ran"
    posts = len([r for r in fake.requests if r.method == "POST"])
    assert posts == 1
    ra.set_permission(env.home, "partner", "block")
    env.model.script.extend(
        [call(ra.TOOL_NAME, {"agent": "partner", "message": "go"}, "r2"), AIMessage("no")]
    )
    assert s.send("t2", "go").interrupt is None
    assert len([r for r in fake.requests if r.method == "POST"]) == posts


# -- workflows: a remote step ---------------------------------------------------------


class _Session:
    def __init__(self, home: Path) -> None:
        self.home = home
        self.sent: list[str] = []

    def messages(self, thread):
        return []

    def pending(self, thread):
        return None

    def send(self, thread, text):
        from types import SimpleNamespace

        self.sent.append(text)
        return SimpleNamespace(reply=f"reply to {text[:20]}", interrupt=None)


FLOW = (
    "steps:\n"
    "  - id: research\n    remote: partner\n    prompt: Market size of {{input}}?\n"
    "  - id: write\n    prompt: Write it up\n"
)


def _flow(home: Path) -> None:
    (home / "workflows").mkdir(exist_ok=True)
    (home / "workflows" / "flow.yaml").write_text(FLOW, encoding="utf-8")


def test_a_remote_step_asks_then_sends(home: Path, fake: FakeAgent, monkeypatch) -> None:
    monkeypatch.setattr("fathom.core.dry_run.enabled_agents", lambda _h: set())
    ra.add(home, "partner", "https://agent.example.com")
    _flow(home)
    s = _Session(home)
    run = wfm.start(home, s, "flow", "Kelp")
    assert run.status == "waiting" and run.waiting["kind"] == "remote"
    assert run.waiting["last"] == "Market size of Kelp?"
    assert not [r for r in fake.requests if r.method == "POST"]
    done = wfm.resume(home, s, run.run_id, "continue")
    assert done.status == "done"
    assert done.results[0]["output"] == "Kelp's market grew 4% in 2026."
    assert "Kelp's market grew" in s.sent[0]
    # The next step builds on outside content, so its conversation is marked.
    guard = OutsideContentGuard(home / "state.sqlite")
    assert guard.sources(f"{run.run_id}-write") == ("remote agent partner",)
    assert "research: remote<br/>partner" in wfm.load(home, "flow").mermaid()


def test_a_remote_step_set_to_run_or_block(home: Path, fake: FakeAgent, monkeypatch) -> None:
    monkeypatch.setattr("fathom.core.dry_run.enabled_agents", lambda _h: set())
    ra.add(home, "partner", "https://agent.example.com", permission="run")
    _flow(home)
    s = _Session(home)
    assert wfm.start(home, s, "flow", "Kelp").status == "done"
    ra.set_permission(home, "partner", "block")
    run = wfm.start(home, s, "flow", "Kelp")
    assert run.status == "failed" and "blocked" in run.error
    # Run still asks after a step that read outside content.
    ra.set_permission(home, "partner", "run")
    step = wfm.Step(id="r", kind="remote", agent="partner", prompt="x")
    OutsideContentGuard(home / "state.sqlite").mark("before", "the inbox", "mcp:mail")
    how, why = wfm.remote_gate(home, step, ["before"])
    assert how == "ask" and "the inbox" in why


def test_unlisted_remote_and_dry_run(home: Path, fake: FakeAgent, monkeypatch) -> None:
    monkeypatch.setattr("fathom.core.dry_run.enabled_agents", lambda _h: set())
    _flow(home)
    with pytest.raises(wfm.WorkflowError, match="not listed"):
        wfm.start(home, _Session(home), "flow")
    ra.add(home, "partner", "https://agent.example.com")

    class Report:
        reply = "dry"

        def to_json(self):
            return {"reply": "dry", "steps": []}

    monkeypatch.setattr("fathom.core.dry_run.run", lambda *a, **k: Report())
    run = wfm.start(home, _Session(home), "flow", "Kelp", dry=True)
    assert run.status == "done"
    assert "would ask you before sending" in run.results[0]["output"]
    assert not [r for r in fake.requests if r.method == "POST"]


# -- settings: web and CLI ------------------------------------------------------------------


def test_web_settings(base_env, fake):  # noqa: F811
    from fastapi.testclient import TestClient

    from fathom.web.app import create_app

    token = "test-token-123456"
    auth = {"Authorization": f"Bearer {token}"}
    with TestClient(create_app(base_env.home, token)) as c:
        assert c.get("/api/settings/remote-agents", headers=auth).json()["agents"] == []
        r = c.put(
            "/api/settings/remote-agents/partner",
            headers=auth,
            json={"url": "https://agent.example.com", "new": True, "token": "PARTNER_TOKEN"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["token_set"] is False
        bad = c.put("/api/settings/remote-agents/x", headers=auth, json={"url": "http://a.example", "new": True})
        assert bad.status_code == 422
        checked = c.post("/api/settings/remote-agents/partner/check", headers=auth)
        assert checked.status_code == 422  # its secret isn't set
        c.put("/api/settings/remote-agents/partner", headers=auth, json={"url": "https://agent.example.com"})
        checked = c.post("/api/settings/remote-agents/partner/check", headers=auth).json()
        assert checked["card_name"] == "Partner research agent"
        p = c.put("/api/settings/remote-agents/partner/permission", headers=auth, json={"permission": "run"})
        assert p.json()["permission"] == "run"
        listed = c.get("/api/workflows", headers=auth).json()
        assert listed["remotes"] == ["partner"]
        assert c.delete("/api/settings/remote-agents/partner", headers=auth).status_code == 200


def test_cli(base_env, fake):  # noqa: F811
    from typer.testing import CliRunner

    from fathom.cli.app import app as cli_app

    r = CliRunner().invoke(cli_app, ["remote-agents", "add", "partner", "https://agent.example.com", "-d", "facts"])
    assert r.exit_code == 0, r.output
    r = CliRunner().invoke(cli_app, ["remote-agents", "list"])
    assert "partner  asks (not set)" in r.stdout
    r = CliRunner().invoke(cli_app, ["remote-agents", "check", "partner"])
    assert "Partner research agent" in r.stdout and "Market research" in r.stdout
    r = CliRunner().invoke(cli_app, ["remote-agents", "set", "partner", "block"])
    assert "blocked" in r.stdout
    r = CliRunner().invoke(cli_app, ["remote-agents", "ask", "partner", "hi", "--yes"])
    assert r.exit_code != 0 and "set to block" in r.output
    r = CliRunner().invoke(cli_app, ["remote-agents", "set", "partner", "run"])
    r = CliRunner().invoke(cli_app, ["remote-agents", "ask", "partner", "hi", "--yes"])
    assert "grew 4%" in r.stdout

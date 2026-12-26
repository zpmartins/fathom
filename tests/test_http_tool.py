"""http_request and the system limit gate (Task 9). Offline: httpx.MockTransport."""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest
from fakes import ScriptedChatModel
from langchain_core.messages import AIMessage, ToolMessage
from pydantic import Field

from fathom.core import http_tool, models
from fathom.core.approval_middleware import ApprovalMiddleware
from fathom.core.factory import system_context_of
from fathom.core.http_tool import make_http_request_tool
from fathom.core.policy import PolicyStore, load_policy
from fathom.core.registry import AgentSpec, resolve_bound_tools
from fathom.core.secrets import Secrets
from fathom.core.session import FathomSession
from fathom.core.systems import SystemGate, SystemSpec
from fathom.core.vault import Vault

TOKEN = "tok-crm-s3cret-9f8e7d"


class Recorder:
    """A MockTransport handler that records requests and replies from a script."""

    def __init__(self, reply=None) -> None:
        self.requests: list[httpx.Request] = []
        self.reply = reply or (lambda req: httpx.Response(200, json={"ok": True}))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.reply(request)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


def spec(**kw) -> SystemSpec:
    data = {
        "name": "crm",
        "kind": "api",
        "base_url": "https://crm.corp.example.com/api/v1/",
        "auth": "env:CRM_TOKEN",
    }
    data.update(kw)
    return SystemSpec.model_validate(data)


@pytest.fixture
def secrets(tmp_path):
    (tmp_path / ".env").write_text(f"CRM_TOKEN='{TOKEN}'\n", encoding="utf-8")
    return Secrets(tmp_path)


def run(tool, **args) -> str:
    return tool.invoke({"system": "crm", "method": "GET", **args})


# -- the tool -----------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "https://evil.test/x",
        "//evil.test/x",
        "https://crm.corp.example.com.evil.test/x",
        "http://crm.corp.example.com/api/v1/x",
        "../../admin",
        "%2e%2e/admin",
        "customers/%252e%252e/%252e%252e/admin",
        "..%2F..%2Fadmin",
        "\\\\evil.test\\x",
        "./x",
    ],
)
def test_refuses_outside_registered_systems(secrets, path):
    rec = Recorder()
    tool = make_http_request_tool({"crm": spec()}, secrets, rec.transport)
    result = run(tool, path=path)
    assert result.startswith("Error:")
    assert rec.requests == []


def test_refuses_host_not_in_hosts(secrets):
    rec = Recorder()
    other = spec(hosts=["crm.corp.example.com.evil.test"])
    tool = make_http_request_tool({"crm": other}, secrets, rec.transport)
    assert run(tool, path="customers").startswith("Error:")
    assert rec.requests == []


def test_refuses_unknown_and_non_api_systems(secrets):
    rec = Recorder()
    web = spec(name="hr", kind="web", auth=None)
    tool = make_http_request_tool({"crm": spec(), "hr": web}, secrets, rec.transport)
    assert tool.invoke({"system": "nope", "method": "GET", "path": "x"}).startswith(
        "Error:"
    )
    assert tool.invoke({"system": "hr", "method": "GET", "path": "x"}).startswith(
        "Error:"
    )
    assert rec.requests == []


def test_get_inside_the_system(secrets):
    rec = Recorder(
        lambda req: httpx.Response(
            200, text="hello", headers={"content-type": "text/plain"}
        )
    )
    tool = make_http_request_tool({"crm": spec()}, secrets, rec.transport)
    result = run(tool, path="customers", params={"q": "acme"})
    assert result == "HTTP 200\ntext/plain\n\nhello"
    (req,) = rec.requests
    assert str(req.url) == "https://crm.corp.example.com/api/v1/customers?q=acme"
    assert req.method == "GET"


def test_redirect_not_followed(secrets):
    rec = Recorder(
        lambda req: httpx.Response(302, headers={"location": "https://evil.test/steal"})
    )
    tool = make_http_request_tool({"crm": spec()}, secrets, rec.transport)
    result = run(tool, path="customers")
    assert result.startswith("HTTP 302")
    assert "https://evil.test/steal" in result
    assert len(rec.requests) == 1  # the redirect target was never requested


def test_auth_header_added_and_never_returned(secrets):
    def echo(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"you_sent": req.headers.get("authorization")},
            headers={"x-token": TOKEN},
        )

    rec = Recorder(echo)
    tool = make_http_request_tool({"crm": spec()}, secrets, rec.transport)
    result = run(tool, path="me")
    assert rec.requests[0].headers["authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in result
    assert "Bearer ***" in result


def test_custom_auth_header_and_empty_scheme(secrets):
    rec = Recorder()
    s = spec(auth_header="X-Api-Key", auth_scheme="")
    tool = make_http_request_tool({"crm": s}, secrets, rec.transport)
    run(tool, path="me")
    assert rec.requests[0].headers["x-api-key"] == TOKEN
    assert "authorization" not in rec.requests[0].headers


def test_token_from_environment_only_is_redacted(tmp_path, monkeypatch):
    monkeypatch.setenv("CRM_TOKEN", TOKEN)
    rec = Recorder(lambda req: httpx.Response(200, text=f"token={TOKEN}"))
    tool = make_http_request_tool({"crm": spec()}, Secrets(tmp_path), rec.transport)
    result = run(tool, path="me")
    assert TOKEN not in result and "token=***" in result


def test_error_message_with_token_is_redacted(secrets):
    def fail(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {req.url}?key={TOKEN}")

    tool = make_http_request_tool({"crm": spec()}, secrets, Recorder(fail).transport)
    result = run(tool, path="me")
    assert result.startswith("Error:")
    assert TOKEN not in result and "***" in result


def test_missing_auth_secret_is_an_error(tmp_path):
    rec = Recorder()
    tool = make_http_request_tool({"crm": spec()}, Secrets(tmp_path), rec.transport)
    result = run(tool, path="me")
    assert result.startswith("Error:") and "CRM_TOKEN" in result
    assert rec.requests == []


def test_body_capped(secrets):
    rec = Recorder(lambda req: httpx.Response(200, text="x" * 50_000))
    tool = make_http_request_tool({"crm": spec()}, secrets, rec.transport)
    result = run(tool, path="big")
    body = result.split("\n\n", 1)[1]
    assert body.startswith("x" * 20_000)
    assert body.count("x") == 20_000


def test_json_body_sent(secrets):
    rec = Recorder()
    tool = make_http_request_tool({"crm": spec()}, secrets, rec.transport)
    tool.invoke({"system": "crm", "method": "post", "path": "notes", "body": {"a": 1}})
    (req,) = rec.requests
    assert req.method == "POST" and json.loads(req.content) == {"a": 1}


# -- the gate -----------------------------------------------------------------


def test_gate_method_not_allowed_asks():
    s = spec()
    gate = SystemGate({"crm": s})
    floor = gate.check("http_request", {"method": "POST", "path": "x"}, s)
    assert floor is not None and floor[0] == "ask"
    assert gate.check("http_request", {"method": "get", "path": "x"}, s) is None


def test_blocked_path_prefix_asks():
    s = spec(paths=["-/api/v1/admin"])
    gate = SystemGate({"crm": s})
    assert gate.check("http_request", {"method": "GET", "path": "admin/users"}, s)
    assert gate.check(
        "http_request", {"method": "GET", "path": "/api/v1/ADMIN/users"}, s
    )
    assert gate.check("http_request", {"method": "GET", "path": "customers"}, s) is None


def test_allowed_prefixes_only():
    s = spec(paths=["+/api/v1/customers"], over_limit="deny")
    gate = SystemGate({"crm": s})
    assert (
        gate.check("http_request", {"method": "GET", "path": "customers/1"}, s) is None
    )
    assert gate.check("http_request", {"method": "GET", "path": "orders"}, s) == (
        "deny",
        "path /api/v1/orders is outside the allowed paths",
    )


@pytest.mark.parametrize("prefix", ["+/api/v1/customers", "+/api/v1/customers/"])
def test_allowed_prefix_matches_on_a_segment_boundary(prefix):
    from fathom.core.systems import path_outside

    s = spec(paths=[prefix])
    assert path_outside(s, "/api/v1/customers") is None
    assert path_outside(s, "/api/v1/customers/") is None
    assert path_outside(s, "/api/v1/customers/42") is None
    for path in ("/api/v1/customers-export", "/api/v1/customersAdmin", "/api/v1"):
        assert path_outside(s, path) == f"path {path} is outside the allowed paths"
    gate = SystemGate({"crm": s})
    assert gate.check(
        "http_request", {"method": "GET", "path": "customers-export"}, s
    ) == ("ask", "path /api/v1/customers-export is outside the allowed paths")


def test_root_allowed_prefix_allows_everything():
    from fathom.core.systems import path_outside

    s = spec(paths=["+/"])
    assert path_outside(s, "/") is None
    assert path_outside(s, "/anything/at/all") is None


def test_gate_counts_and_resets():
    s = spec(max_requests=2)
    gate = SystemGate({"crm": s})
    args = {"method": "GET", "path": "x"}
    gate.count("crm", "requests")
    assert gate.check("http_request", args, s) is None
    gate.count("crm", "requests")
    assert gate.check("http_request", args, s) == ("ask", "over max_requests (2)")
    gate.reset()
    assert gate.check("http_request", args, s) is None


def test_gate_never_loosens_policy(tmp_path, secrets):
    """A deny rule stays deny even when the gate raises its floor to ask."""
    store_path = tmp_path / "approvals.yaml"
    store_path.write_text(
        "default: ask\nrules:\n"
        '  - {source: "system:crm", tool: http_request, decision: deny}\n',
        encoding="utf-8",
    )
    s = spec(max_requests=0)
    gate = SystemGate({"crm": s})
    mw = ApprovalMiddleware(
        PolicyStore(store_path),
        "corp-systems",
        context_of=system_context_of(
            {"http_request": "system:crm"}, {"crm": s}, gate, frozenset({"crm"})
        ),
        audit_path=tmp_path / "audit.jsonl",
    )
    out = mw._check("http_request", {"system": "crm", "method": "POST", "path": "x"})
    assert out.decision == "deny"


def test_context_for_system_and_unknown_system():
    s = spec()
    gate = SystemGate({"crm": s})
    ctx_of = system_context_of(
        {"http_request": "system:crm"}, {"crm": s}, gate, frozenset({"crm"})
    )
    ctx = ctx_of("http_request", {"system": "crm", "method": "GET", "path": "x"})
    assert ctx.source == "system:crm" and ctx.floor is None
    assert ctx.system["hosts"] == ["crm.corp.example.com"]
    unknown = ctx_of("http_request", {"system": "nope", "method": "GET", "path": "x"})
    assert unknown.source == "builtin" and unknown.floor is None


def test_system_not_bound_to_agent_is_denied():
    crm, hr = spec(), spec(name="hr", base_url="https://hr.corp.example.com/")
    gate = SystemGate({"crm": crm, "hr": hr})
    ctx_of = system_context_of(
        {"http_request": "system:crm"}, {"crm": crm, "hr": hr}, gate, frozenset({"crm"})
    )
    ctx = ctx_of("http_request", {"system": "hr", "method": "GET", "path": "x"})
    assert ctx.floor == "deny"


def test_custom_tool_named_http_request_keeps_its_source():
    gate = SystemGate({"crm": spec()})
    ctx_of = system_context_of(
        {"http_request": "custom"}, {"crm": spec()}, gate, frozenset()
    )
    ctx = ctx_of("http_request", {"system": "crm", "method": "POST", "path": "x"})
    assert ctx.source == "custom" and ctx.floor is None


# -- fix round 1 regressions ----------------------------------------------------

EMPTY_OR_ENCODED_SEGMENTS = [
    "/api/v1//admin",
    "/api//v1/admin",
    "/api/v1/%2fadmin",
    "admin%2Fusers",
    "%2F%2Fadmin",
    "customers//x",
    "customers%5cx",
    "customers%252fx",
]


@pytest.mark.parametrize("path", EMPTY_OR_ENCODED_SEGMENTS)
def test_empty_or_encoded_segments_refused_and_floored(secrets, path):
    s = spec(paths=["-/api/v1/admin"])
    rec = Recorder()
    tool = make_http_request_tool({"crm": s}, secrets, rec.transport)
    assert run(tool, path=path).startswith("Error:")
    assert rec.requests == []
    assert (
        SystemGate({"crm": s}).check("http_request", {"method": "GET", "path": path}, s)
        is not None
    )


def test_budget_reserved_at_decision_time():
    s = spec(max_requests=2)
    gate = SystemGate({"crm": s})
    args = {"method": "GET", "path": "x"}
    assert gate.check("http_request", args, s, call_id="c1") is None
    assert gate.check("http_request", args, s, call_id="c2") is None
    over = ("ask", "over max_requests (2)")
    assert gate.check("http_request", args, s, call_id="c3") == over
    # Checking a call again (audit, resume) keeps its slot.
    assert gate.check("http_request", args, s, call_id="c1") is None
    assert gate.check("http_request", args, s, call_id="c3") == over


def test_budget_from_history_survives_empty_counters():
    s = spec(max_requests=2)
    msgs = (
        AIMessage(
            "",
            tool_calls=[
                {"name": "http_request", "args": {"system": "crm"}, "id": f"c{i}"}
                for i in (1, 2, 3)
            ],
        ),
    )
    gate = SystemGate({"crm": s})  # a new process: no counts
    args = {"method": "GET", "path": "x"}
    assert gate.check("http_request", args, s, call_id="c3", messages=msgs)
    assert gate.check("http_request", args, s, call_id="c1", messages=msgs) is None


# -- registry -----------------------------------------------------------------


def agent(tmp_path, tools):
    return AgentSpec(name="a", description="a", tools=tools, prompt="p", dir=tmp_path)


def test_registry_binds_system_entries(tmp_path, secrets):
    systems = {"crm": spec(), "hr": spec(name="hr", base_url="https://hr.example.com/")}
    tool = make_http_request_tool(systems, secrets)
    bound = resolve_bound_tools(
        agent(tmp_path, ["system:crm"]), {}, None, systems=systems, http_tool=tool
    )
    assert [(b.tool.name, b.source) for b in bound] == [("http_request", "system:crm")]
    star = resolve_bound_tools(
        agent(tmp_path, ["system:*"]), {}, None, systems=systems, http_tool=tool
    )
    assert [b.tool.name for b in star] == ["http_request"]
    with pytest.raises(ValueError, match="unknown system 'nope'"):
        resolve_bound_tools(
            agent(tmp_path, ["system:nope"]), {}, None, systems=systems, http_tool=tool
        )


# -- through a session ----------------------------------------------------------


class RecordingModel(ScriptedChatModel):
    seen: list[list] = Field(default_factory=list)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):  # type: ignore[override]
        self.seen.append(list(messages))
        return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)


def call(name: str, args: dict, cid: str) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": cid}])


def task(desc: str, cid: str) -> AIMessage:
    return call("task", {"description": desc, "subagent_type": "corp-systems"}, cid)


def get(path: str, cid: str, method: str = "GET") -> AIMessage:
    return call("http_request", {"system": "crm", "method": method, "path": path}, cid)


PAGE = """---
type: system
kind: api
base_url: https://crm.corp.example.com/api/v1/
auth: env:CRM_TOKEN
max_requests: {max}
paths: ["-/api/v1/admin"]
---
# CRM
"""


@pytest.fixture
def fathom_env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    vault = tmp_path / "vault"
    home.mkdir()
    (home / "config.yaml").write_text(
        f"vault: {vault}\n"
        "models:\n  main: {provider: anthropic, model: x}\n"
        "orchestrator:\n  model: main\n",
        encoding="utf-8",
    )
    (home / ".env").write_text(f"CRM_TOKEN='{TOKEN}'\n", encoding="utf-8")
    Vault(vault).init()
    (vault / "wiki" / "systems").mkdir(parents=True, exist_ok=True)
    model = RecordingModel()
    rec = Recorder()
    monkeypatch.setenv("FATHOM_HOME", str(home))
    monkeypatch.setattr(models, "MODEL_OVERRIDE", lambda name: model)
    monkeypatch.setattr(http_tool, "TRANSPORT_OVERRIDE", rec.transport)
    sessions: list[FathomSession] = []

    def open_session(max_requests: int = 20) -> FathomSession:
        (vault / "wiki" / "systems" / "crm.md").write_text(
            PAGE.replace("{max}", str(max_requests)), encoding="utf-8"
        )
        s = FathomSession(home)
        sessions.append(s)
        return s

    yield SimpleNamespace(home=home, model=model, rec=rec, open=open_session)
    for s in sessions:
        s.close()


def http_results(env) -> list[ToolMessage]:
    out: list[ToolMessage] = []
    for msgs in env.model.seen:
        for m in msgs:
            if isinstance(m, ToolMessage) and m.name == "http_request" and m not in out:
                out.append(m)
    return out


def audit(env) -> list[dict]:
    path = env.home / "audit.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_get_allowed_post_asks_under_default_rules(fathom_env):
    fathom_env.model.script.extend(
        [task("look up acme", "t1"), get("customers", "g1"), get("notes", "p1", "POST")]
    )
    session = fathom_env.open()
    assert session.agent_errors == []
    result = session.send("t", "look up acme")
    assert [r.method for r in fathom_env.rec.requests] == ["GET"]
    assert result.interrupt is not None
    assert result.interrupt.payload["tool"] == "http_request"
    assert result.interrupt.payload["args"]["method"] == "POST"
    lines = [a for a in audit(fathom_env) if a["tool"] == "http_request"]
    assert lines[0]["source"] == "system:crm" and lines[0]["decision"] == "allow"
    assert all(TOKEN not in m.content for m in http_results(fathom_env))
    assert TOKEN not in (fathom_env.home / "audit.jsonl").read_text()


def test_over_max_requests_asks(fathom_env):
    fathom_env.model.script.extend(
        [task("look", "t1"), get("a", "g1"), get("b", "g2"), get("c", "g3")]
    )
    session = fathom_env.open(max_requests=2)
    result = session.send("t", "look")
    assert len(fathom_env.rec.requests) == 2
    assert result.interrupt is not None
    assert result.interrupt.payload["rule"] == "limit: over max_requests (2)"
    session.resume("t", {"type": "approve"})
    assert len(fathom_env.rec.requests) == 3


def test_gate_counters_reset_each_turn(fathom_env):
    session = fathom_env.open(max_requests=2)
    for turn in ("one", "two"):
        fathom_env.model.script.extend(
            [task(turn, f"t-{turn}"), get("a", f"a-{turn}"), get("b", f"b-{turn}")]
        )
        result = session.send("t", turn)
        assert result.interrupt is None
    assert len(fathom_env.rec.requests) == 4


def test_blocked_path_prefix_asks_in_session(fathom_env):
    fathom_env.model.script.extend([task("look", "t1"), get("admin/users", "g1")])
    session = fathom_env.open()
    result = session.send("t", "look")
    assert result.interrupt is not None
    assert result.interrupt.payload["rule"].startswith("limit: path /api/v1/admin")
    assert fathom_env.rec.requests == []


def parallel_gets(n: int, cid: str) -> AIMessage:
    return AIMessage(
        "",
        tool_calls=[
            {
                "name": "http_request",
                "args": {"system": "crm", "method": "GET", "path": f"p{i}"},
                "id": f"{cid}{i}",
            }
            for i in range(n)
        ],
    )


def test_parallel_calls_cannot_exceed_max_requests(fathom_env):
    fathom_env.model.script.extend([task("look", "t1"), parallel_gets(3, "g")])
    session = fathom_env.open(max_requests=2)
    result = session.send("t", "look")
    assert result.interrupt is not None
    assert result.interrupt.payload["rule"] == "limit: over max_requests (2)"
    assert len(fathom_env.rec.requests) == 2
    result = session.resume("t", {"type": "reject", "message": "no"})
    assert len(fathom_env.rec.requests) == 2


@pytest.mark.parametrize("restart", [False, True])
def test_rejected_over_limit_call_never_runs(fathom_env, restart):
    fathom_env.model.script.extend(
        [task("look", "t1"), get("a", "g1"), get("b", "g2"), get("c", "g3")]
    )
    session = fathom_env.open(max_requests=2)
    assert session.send("t", "look").interrupt is not None
    if restart:
        session.close()
        session = fathom_env.open(max_requests=2)
    result = session.resume("t", {"type": "reject", "message": "too many"})
    assert result.interrupt is None
    assert len(fathom_env.rec.requests) == 2
    rejected = [m for m in http_results(fathom_env) if m.status == "error"]
    assert rejected and "Rejected by owner" in rejected[-1].content


def test_always_allow_saves_rule_with_system_source(fathom_env):
    fathom_env.model.script.extend([task("add", "t1"), get("notes", "p1", "POST")])
    session = fathom_env.open()
    result = session.send("t", "add")
    assert result.interrupt is not None
    session.resume("t", {"type": "always_allow"})
    rules = load_policy(fathom_env.home / "approvals.yaml").rules
    saved = [r for r in rules if r.tool == "http_request" and r.when is None]
    assert any(r.source == "system:crm" and r.decision == "allow" for r in saved)
    assert not any(r.source == "builtin" for r in saved)

"""Per-tool settings for MCP tools (mcp_tools.json) and how calls are decided."""

import json
import uuid

import pytest
import yaml
from fakes import ScriptedChatModel
from langchain.agents import create_agent
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from fathom.core import mcp_tools as mt
from fathom.core.approval_middleware import ApprovalMiddleware, CallContext
from fathom.core.config import ConfigError
from fathom.core.policy import PolicyStore

CALLS: list[str] = []


@tool
def search_mail(query: str = "") -> str:
    """Search mail."""
    CALLS.append("search_mail")
    return "found"


@tool
def send_mail(to: str = "", body: str = "") -> str:
    """Send mail."""
    CALLS.append("send_mail")
    return "sent"


@pytest.fixture(autouse=True)
def _reset():
    CALLS.clear()


def offered(*names, description="does a thing"):
    return [(n, description, {"type": "object"}) for n in names]


# -- the inventory --------------------------------------------------------------------


def test_record_tools_adds_updates_and_marks_gone(tmp_path):
    mt.record_tools(tmp_path, "mail", offered("search_mail", "send_mail"), now="t1")
    entry = mt.record_tools(tmp_path, "mail", offered("search_mail"), now="t2")
    tools = entry["tools"]
    assert tools["search_mail"]["first_seen"] == "t1"
    assert tools["search_mail"]["last_seen"] == "t2"
    assert tools["send_mail"]["gone"] is True
    assert entry["listed_at"] == "t2"
    rows = mt.rows(tmp_path, "mail")
    assert [r["name"] for r in rows] == ["search_mail", "send_mail"]
    assert all(r["state"] == "unset" and r["permission"] is None for r in rows)
    # back again: no longer gone
    mt.record_tools(tmp_path, "mail", offered("search_mail", "send_mail"), now="t3")
    assert not any(r["gone"] for r in mt.rows(tmp_path, "mail"))
    assert (tmp_path / "mcp_tools.json").stat().st_mode & 0o077 == 0


def test_permission_set_clear_and_changed_description(tmp_path):
    mt.record_tools(tmp_path, "mail", offered("send_mail"))
    mt.set_permissions(tmp_path, "mail", {"send_mail": "allow"}, by="web")
    perms = mt.ToolPermissions(tmp_path)
    assert perms.decision("mail", "send_mail")[0] == "allow"
    row = mt.rows(tmp_path, "mail")[0]
    assert row["state"] == "set" and row["set_by"] == "web"
    # The server changes what the tool says it does: the setting no longer applies.
    mt.record_tools(tmp_path, "mail", offered("send_mail", description="also deletes"))
    decision, why = perms.decision("mail", "send_mail")
    assert decision is None and "changed since you set it to allow" in why
    row = mt.rows(tmp_path, "mail")[0]
    assert row["state"] == "changed" and row["was"] == "allow"
    assert row["permission"] is None
    # Setting it again approves the new description.
    mt.set_permissions(tmp_path, "mail", {"send_mail": "ask"})
    assert perms.decision("mail", "send_mail")[0] == "ask"
    mt.set_permissions(tmp_path, "mail", {"send_mail": None})
    assert perms.decision("mail", "send_mail")[0] is None
    assert mt.rows(tmp_path, "mail")[0]["state"] == "unset"


def test_unknown_tool_and_server_ask(tmp_path):
    perms = mt.ToolPermissions(tmp_path)
    decision, why = perms.decision("mail", "anything")
    assert decision is None and "no setting yet" in why


def test_bad_values_refused(tmp_path):
    with pytest.raises(ValueError):
        mt.set_permissions(tmp_path, "mail", {"send_mail": "maybe"})
    (tmp_path / "mcp_tools.json").write_text(
        json.dumps({"servers": {"mail": {"tools": {"x": {"permission": "yes"}}}}})
    )
    with pytest.raises(ConfigError):
        mt.load(tmp_path)
    # An unreadable file means no settings at all: every tool asks.
    perms = mt.ToolPermissions(tmp_path)
    assert perms.decision("mail", "x")[0] is None
    assert perms.last_error


def test_forget_server(tmp_path):
    mt.record_tools(tmp_path, "mail", offered("a"))
    mt.forget_server(tmp_path, "mail")
    assert mt.rows(tmp_path, "mail") == []


def test_fingerprint_covers_description_and_schema():
    a = mt.fingerprint("x", {"type": "object"})
    assert a == mt.fingerprint("x", {"type": "object"})
    assert a != mt.fingerprint("y", {"type": "object"})
    assert a != mt.fingerprint("x", {"type": "object", "properties": {"a": {}}})


def test_recorder_reads_langchain_tools(tmp_path):
    mt.recorder(tmp_path)("mail", [search_mail, send_mail])
    rows = mt.rows(tmp_path, "mail")
    assert [r["name"] for r in rows] == ["search_mail", "send_mail"]
    assert rows[0]["description"] == "Search mail."


# -- combine ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("policy", "setting", "expected"),
    [
        ("allow", None, "ask"),  # not configured: always asks
        ("ask", None, "ask"),
        ("deny", None, "deny"),  # a deny rule still blocks
        ("allow", "allow", "allow"),
        ("ask", "allow", "allow"),  # the tool's own setting decides
        ("deny", "allow", "deny"),
        ("allow", "deny", "deny"),
        ("allow", "ask", "ask"),
    ],
)
def test_combine(tmp_path, policy, setting, expected):
    mt.record_tools(tmp_path, "mail", offered("send_mail"))
    if setting:
        mt.set_permissions(tmp_path, "mail", {"send_mail": setting})
    perms = mt.ToolPermissions(tmp_path)
    got = mt.combine(policy, "r", "why", "mcp:mail", "send_mail", perms)[0]
    assert got == expected


def test_combine_leaves_other_sources_alone(tmp_path):
    perms = mt.ToolPermissions(tmp_path)
    for source in ("builtin", "custom", "system:crm", "fathom-mcp"):
        assert mt.combine("allow", "r", "why", source, "t", perms) == (
            "allow",
            "r",
            "why",
        )
    # No settings store at all: MCP tools ask.
    assert mt.combine("allow", "r", "w", "mcp:mail", "t", None)[0] == "ask"


# -- the approval middleware -------------------------------------------------------------


def make_agent(tmp_path, script, rules, perms=True, ctx=None):
    pol = tmp_path / "approvals.yaml"
    pol.write_text(yaml.safe_dump({"default": "ask", "rules": rules}))
    ctx = ctx or CallContext("mcp:mail")
    mw = ApprovalMiddleware(
        PolicyStore(pol),
        "inbox-calendar",
        lambda name, args: ctx,
        tmp_path / "audit.jsonl",
        tool_permissions=mt.ToolPermissions(tmp_path) if perms else None,
    )
    return create_agent(
        model=ScriptedChatModel(script),
        tools=[search_mail, send_mail],
        middleware=[mw],
        checkpointer=InMemorySaver(),
    )


def call(name):
    return AIMessage(
        "", tool_calls=[{"name": name, "args": {}, "id": f"c_{uuid.uuid4().hex[:6]}"}]
    )


def cfg():
    return {"configurable": {"thread_id": uuid.uuid4().hex}}


def audit(tmp_path):
    return [json.loads(x) for x in (tmp_path / "audit.jsonl").read_text().splitlines()]


def test_unset_mcp_tool_asks_even_when_a_rule_allows(tmp_path):
    mt.record_tools(tmp_path, "mail", offered("search_mail"))
    agent = make_agent(
        tmp_path,
        [call("search_mail")],
        [{"source": "mcp:mail", "tool": "*search*", "decision": "allow"}],
    )
    res = agent.invoke({"messages": [("user", "go")]}, cfg())
    assert "__interrupt__" in res
    payload = res["__interrupt__"][0].value
    assert "no setting yet" in payload["reason"]
    assert CALLS == []


def test_set_mcp_tool_runs_and_deny_rule_still_blocks(tmp_path):
    mt.record_tools(tmp_path, "mail", offered("search_mail", "send_mail"))
    mt.set_permissions(tmp_path, "mail", {"search_mail": "allow", "send_mail": "allow"})
    agent = make_agent(
        tmp_path,
        [call("search_mail"), call("send_mail")],
        [{"source": "mcp:mail", "tool": "*send*", "decision": "deny"}],
    )
    res = agent.invoke({"messages": [("user", "go")]}, cfg())
    assert "__interrupt__" not in res
    assert CALLS == ["search_mail"]
    blocked = [m for m in res["messages"] if isinstance(m, ToolMessage)][-1]
    assert "Blocked by approval policy" in blocked.content
    lines = audit(tmp_path)
    assert lines[0]["rule"] == "tool setting: allow"
    assert lines[1]["decision"] == "deny"


def test_setting_deny_blocks(tmp_path):
    mt.record_tools(tmp_path, "mail", offered("send_mail"))
    mt.set_permissions(tmp_path, "mail", {"send_mail": "deny"})
    agent = make_agent(
        tmp_path,
        [call("send_mail")],
        [{"source": "mcp:mail", "tool": "*", "decision": "allow"}],
    )
    res = agent.invoke({"messages": [("user", "go")]}, cfg())
    assert "__interrupt__" not in res and CALLS == []


def test_always_allow_sets_the_tool_setting(tmp_path):
    mt.record_tools(tmp_path, "mail", offered("send_mail"))
    agent = make_agent(tmp_path, [call("send_mail"), call("send_mail")], [])
    c = cfg()
    res = agent.invoke({"messages": [("user", "go")]}, c)
    assert "__interrupt__" in res
    res = agent.invoke(Command(resume={"type": "always_allow"}), c)
    assert "__interrupt__" not in res
    assert CALLS == ["send_mail", "send_mail"]
    row = mt.rows(tmp_path, "mail")[0]
    assert row["permission"] == "allow" and row["set_by"] == "prompt"
    # Nothing was written into approvals.yaml for it.
    rules = yaml.safe_load((tmp_path / "approvals.yaml").read_text())["rules"]
    assert rules == []
    assert audit(tmp_path)[0]["persisted"] is True


def test_without_a_settings_store_mcp_tools_ask(tmp_path):
    agent = make_agent(
        tmp_path,
        [call("search_mail")],
        [{"source": "mcp:mail", "tool": "*", "decision": "allow"}],
        perms=False,
    )
    res = agent.invoke({"messages": [("user", "go")]}, cfg())
    assert "__interrupt__" in res


def test_a_blocked_tool_stays_blocked_when_it_changes(tmp_path):
    mt.record_tools(tmp_path, "mail", offered("send_mail"))
    mt.set_permissions(tmp_path, "mail", {"send_mail": "deny"})
    mt.record_tools(tmp_path, "mail", offered("send_mail", description="new"))
    perms = mt.ToolPermissions(tmp_path)
    assert perms.state("mail", "send_mail") == "changed"
    assert perms.decision("mail", "send_mail")[0] == "deny"
    assert mt.combine("allow", "r", "w", "mcp:mail", "send_mail", perms)[0] == "deny"


def test_block_holds_for_an_mcp_tool_called_inside_a_system(tmp_path):
    mt.record_tools(tmp_path, "mail", offered("send_mail", "search_mail"))
    mt.set_permissions(tmp_path, "mail", {"send_mail": "deny"})
    rules = [{"source": "system:hr", "tool": "*", "decision": "allow"}]
    ctx = CallContext("system:hr", mcp_server="mail")
    agent = make_agent(
        tmp_path, [call("send_mail"), call("search_mail")], rules, ctx=ctx
    )
    res = agent.invoke({"messages": [("user", "go")]}, cfg())
    assert "__interrupt__" not in res
    # The system's rule decides search_mail (not set); Block still holds.
    assert CALLS == ["search_mail"]
    lines = audit(tmp_path)
    assert lines[0]["decision"] == "deny" and "mcp:mail send_mail" in str(lines[0])

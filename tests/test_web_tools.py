"""Web systems through Chrome DevTools (Task 10): safe actions, explore modes
and page limits. Offline: the chrome-devtools server is ``fake_chrome.py``."""

from __future__ import annotations

import json

import pytest
from langchain_core.tools import StructuredTool
from test_mcp_agents import (
    add_rules,
    audit,
    call,
    server,
    task,
    write_agent,
    write_mcp,
)
from test_mcp_agents import fathom_env as base_env  # noqa: F401

from fathom.core.approval_middleware import CallContext
from fathom.core.registry import AgentSpec, resolve_bound_tools
from fathom.core.systems import SystemGate, SystemSpec, proposed_rules
from fathom.core.web_tools import (
    WEB_ACTION_TOOLS,
    WEB_NAV_TOOLS,
    WEB_READ_TOOLS,
    parse_labels,
    parse_selected_url,
    wrap_web_tools,
)

HR = "https://hr.corp.example.com"


def hr_spec(**kw) -> SystemSpec:
    data = {
        "name": "hr",
        "kind": "web",
        "base_url": f"{HR}/",
        "safe_actions": ["Search"],
    }
    data.update(kw)
    return SystemSpec.model_validate(data)


def page(**kw) -> str:
    fm = {"type": "system", "kind": "web", "base_url": f"{HR}/", **kw}
    lines = "\n".join(f"{k}: {json.dumps(v)}" for k, v in fm.items())
    return f"---\n{lines}\n---\n# HR\n"


@pytest.fixture
def fathom_env(base_env, tmp_path):  # noqa: F811
    env = base_env
    env.chrome_log = tmp_path / "chrome.jsonl"
    (env.vault / "wiki" / "systems").mkdir(parents=True, exist_ok=True)

    def setup(chrome: bool = True, **limits) -> None:
        limits.setdefault("safe_actions", ["Search"])
        (env.vault / "wiki" / "systems" / "hr.md").write_text(
            page(**limits), encoding="utf-8"
        )
        if chrome:
            write_mcp(
                env,
                **{
                    "chrome-devtools": server(
                        "fake_chrome.py", FAKE_LOG=str(env.chrome_log)
                    )
                },
            )
        else:
            write_mcp(env)
        write_agent(env, "portal", ["system:hr"])
        add_rules(env, *(json.dumps(r) for r in proposed_rules(hr_spec(**limits))))

    env.setup = setup
    return env


def chrome_calls(env) -> list[dict]:
    if not env.chrome_log.exists():
        return []
    lines = [json.loads(line) for line in env.chrome_log.read_text().splitlines()]
    return [c for c in lines if c["tool"] != "list_pages"]  # the wrapper's own


def nav(url: str, cid: str):
    return call("navigate_page", {"url": url}, cid)


def snap(cid: str):
    return call("take_snapshot", {}, cid)


def click(uid: str, cid: str, **extra):
    return call("click", {"uid": uid, **extra}, cid)


def go(env, *steps):
    env.model.script.extend([task("look", "t1", agent="portal"), *steps])
    session = env.open()
    assert session.agent_errors == []
    return session, session.send("t", "look")


# -- the brief's tests ----------------------------------------------------------


def test_click_not_in_safe_actions_is_interrupted(fathom_env):
    fathom_env.setup()
    _, result = go(
        fathom_env, nav(f"{HR}/people", "n1"), snap("s1"), click("1_3", "c1")
    )
    assert result.interrupt is not None
    assert result.interrupt.payload["tool"] == "click"
    assert [c["tool"] for c in chrome_calls(fathom_env)] == [
        "navigate_page",
        "take_snapshot",
    ]
    lines = audit(fathom_env)
    nav_line = next(a for a in lines if a["tool"] == "navigate_page")
    assert nav_line["source"] == "system:hr" and nav_line["decision"] == "allow"


def test_click_safe_action_runs(fathom_env):
    fathom_env.setup()
    _, result = go(
        fathom_env, nav(f"{HR}/people", "n1"), snap("s1"), click("1_2", "c1")
    )
    assert result.interrupt is None
    calls = chrome_calls(fathom_env)
    assert calls[-1] == {"tool": "click", "args": {"uid": "1_2"}}  # no target
    line = next(a for a in audit(fathom_env) if a["tool"] == "click")
    assert line["decision"] == "allow" and line["source"] == "system:hr"
    assert line["args"]["target"] == "Search"


def test_click_unknown_uid_asks(fathom_env):
    fathom_env.setup()
    _, result = go(
        fathom_env, nav(f"{HR}/people", "n1"), snap("s1"), click("9_9", "c1")
    )
    assert result.interrupt is not None
    assert result.interrupt.payload["tool"] == "click"
    assert "click" not in [c["tool"] for c in chrome_calls(fathom_env)]


def test_navigation_outside_hosts_asks(fathom_env):
    fathom_env.setup()
    _, result = go(fathom_env, nav("https://hr.corp.example.com.evil.test/", "n1"))
    assert result.interrupt is not None
    assert result.interrupt.payload["tool"] == "navigate_page"
    assert chrome_calls(fathom_env) == []


def test_max_pages_enforced(fathom_env):
    fathom_env.setup(max_pages=2)
    session, result = go(
        fathom_env,
        nav(f"{HR}/a", "n1"),
        nav(f"{HR}/b", "n2"),
        nav(f"{HR}/c", "n3"),
    )
    assert result.interrupt is not None
    assert result.interrupt.payload["rule"] == "limit: over max_pages (2)"
    assert [c["args"]["url"] for c in chrome_calls(fathom_env)] == [
        f"{HR}/a",
        f"{HR}/b",
    ]
    session.resume("t", {"type": "approve"})
    assert len(chrome_calls(fathom_env)) == 3


def test_step_mode_asks_every_navigation(fathom_env):
    fathom_env.setup(explore_mode="step")
    session, result = go(fathom_env, nav(f"{HR}/a", "n1"), nav(f"{HR}/b", "n2"))
    assert result.interrupt is not None
    assert result.interrupt.payload["tool"] == "navigate_page"
    assert result.interrupt.payload["rule"].startswith("limit: step mode")
    assert chrome_calls(fathom_env) == []
    result = session.resume("t", {"type": "approve"})
    assert result.interrupt is not None  # the second navigation asks too
    assert len(chrome_calls(fathom_env)) == 1


def test_missing_chrome_server_is_registry_error(fathom_env):
    fathom_env.setup(chrome=False)
    session = fathom_env.open()
    msgs = [m for _, m in session.agent_errors]
    assert msgs == [
        "agent 'portal': web systems need the chrome-devtools MCP server in mcp.json"
    ]
    # system:* skipped the web system: a session warning, not an agent error
    assert session._mcp_warnings == [
        (
            "agent 'corp-systems': system 'hr' skipped: the browser MCP server is "
            "not configured, failed or has no tools"
        )
    ]


# -- more -----------------------------------------------------------------------


def test_target_supplied_by_the_model_is_ignored(fathom_env):
    fathom_env.setup()
    _, result = go(
        fathom_env,
        nav(f"{HR}/people", "n1"),
        snap("s1"),
        click("1_3", "c1", target="Search"),
    )
    assert result.interrupt is not None
    assert "click" not in [c["tool"] for c in chrome_calls(fathom_env)]


def test_always_allow_keeps_the_system_source(fathom_env):
    import yaml

    fathom_env.setup()
    session, result = go(
        fathom_env, nav(f"{HR}/people", "n1"), snap("s1"), click("1_3", "c1")
    )
    assert result.interrupt is not None
    session.resume("t", {"type": "always_allow"})
    rules = yaml.safe_load((fathom_env.home / "approvals.yaml").read_text())["rules"]
    assert {"source": "system:hr", "tool": "click", "decision": "allow"} in rules


def test_failed_navigation_keeps_the_current_url(fathom_env):
    fathom_env.setup()
    _, result = go(
        fathom_env,
        nav(f"{HR}/people", "n1"),
        nav(f"{HR}/unreachable", "n2"),
        snap("s1"),
    )
    assert result.interrupt is None
    line = [a for a in audit(fathom_env) if a["tool"] == "take_snapshot"][-1]
    assert line["source"] == "system:hr"


# -- the wrapper without a server -------------------------------------------------


def fake_tool(name: str, reply="ok", log: list | None = None) -> StructuredTool:
    def run(**kwargs) -> str:
        if log is not None:
            log.append((name, kwargs))
        return reply(kwargs) if callable(reply) else reply

    return StructuredTool.from_function(
        func=run,
        name=name,
        description=name,
        args_schema={"type": "object", "properties": {}},
    )


def wrapped(spec: SystemSpec | None = None, log=None, snapshot="", pages=None):
    """Fake tools; ``list_pages`` shows the last navigated URL as selected (or
    ``pages(url)`` when given)."""
    spec = spec or hr_spec()
    page = {"url": "about:blank"}

    def navigate(kwargs):
        page["url"] = kwargs.get("url", page["url"])
        return "ok"

    def listing(kwargs):
        if pages is not None:
            return pages(page["url"])
        return f"## Pages\n0: {page['url']} [selected]"

    tools = [
        fake_tool("navigate_page", navigate, log=log),
        fake_tool("list_pages", listing),
        fake_tool("take_snapshot", snapshot, log=log),
        fake_tool("click", log=log),
    ]
    out, ctx_of = wrap_web_tools(tools, {spec.name: spec}, SystemGate({"hr": spec}))
    return {t.name: t for t in out}, ctx_of


def test_constants_are_disjoint_and_match_proposed_rules():
    assert not (WEB_NAV_TOOLS & WEB_READ_TOOLS)
    assert not (WEB_ACTION_TOOLS & (WEB_NAV_TOOLS | WEB_READ_TOOLS))
    rules = proposed_rules(hr_spec())
    assert set(rules[0]["tool"].split("|")) == WEB_NAV_TOOLS | WEB_READ_TOOLS
    assert set(rules[2]["tool"].split("|")) == WEB_ACTION_TOOLS


def test_context_outside_registered_systems():
    _tools, ctx_of = wrapped()
    ctx = ctx_of("navigate_page", {"url": "http://hr.corp.example.com/"})
    assert ctx == CallContext(
        source="mcp:chrome-devtools",
        floor="ask",
        floor_reason="outside registered systems",
    )
    # No page yet: reads and actions are outside too.
    assert ctx_of("take_snapshot", {}).source == "mcp:chrome-devtools"


def test_blocked_path_is_outside_the_system():
    _tools, ctx_of = wrapped(hr_spec(paths=["-/admin"]))
    assert ctx_of("navigate_page", {"url": f"{HR}/admin/x"}).floor == "ask"
    inside = ctx_of("navigate_page", {"url": f"{HR}/people"})
    assert inside.source == "system:hr" and inside.floor is None
    assert inside.system["name"] == "hr"


def test_labels_from_snapshot_and_target_only_for_policy():
    log: list = []
    snapshot = 'uid=1_2 button "Search"\nuid=1_3 button "Delete record"\n'
    tools, ctx_of = wrapped(log=log, snapshot=snapshot)
    tools["navigate_page"].invoke({"url": f"{HR}/people"})
    tools["take_snapshot"].invoke({})
    ctx = ctx_of("click", {"uid": "1_2"})
    assert ctx.args == {"uid": "1_2", "target": "Search"} and ctx.floor is None
    risky = ctx_of("click", {"uid": "1_3"})
    assert risky.args["target"] == "Delete record" and risky.floor == "ask"
    unknown = ctx_of("click", {"uid": "7_7", "target": "Search"})
    assert "target" not in unknown.args and unknown.floor == "ask"
    tools["click"].invoke({"uid": "1_2", "target": "Search"})
    assert log[-1] == ("click", {"uid": "1_2"})


def test_duplicate_uid_lines_are_dropped():
    snapshot = (
        'uid=1_2 button "Delete\nuid=1_3 button "Search"\n'
        'uid=1_3 button "Delete record"\n'
    )
    tools, ctx_of = wrapped(snapshot=snapshot)
    tools["navigate_page"].invoke({"url": f"{HR}/people"})
    tools["take_snapshot"].invoke({})
    assert "target" not in ctx_of("click", {"uid": "1_3"}).args


def test_navigation_clears_labels():
    tools, ctx_of = wrapped(snapshot='uid=1_2 button "Search"\n')
    tools["navigate_page"].invoke({"url": f"{HR}/people"})
    tools["take_snapshot"].invoke({})
    tools["navigate_page"].invoke({"url": f"{HR}/other"})
    assert "target" not in ctx_of("click", {"uid": "1_2"}).args


def test_free_mode_has_no_floor_for_actions():
    tools, ctx_of = wrapped(hr_spec(explore_mode="free"))
    tools["navigate_page"].invoke({"url": f"{HR}/people"})
    assert ctx_of("click", {"uid": "1_3"}).floor is None


def agent(tmp_path, tools):
    return AgentSpec(name="a", description="a", tools=tools, prompt="p", dir=tmp_path)


def test_registry_web_system_without_hub(tmp_path):
    systems = {"hr": hr_spec()}
    with pytest.raises(ValueError, match="web systems need the chrome-devtools"):
        resolve_bound_tools(agent(tmp_path, ["system:hr"]), {}, None, systems=systems)
    # Under system:* a web system that cannot be bound is skipped.
    assert (
        resolve_bound_tools(agent(tmp_path, ["system:*"]), {}, None, systems=systems)
        == []
    )


# -- fix round 1: forged labels and pages that move on their own ----------------


def test_forged_label_cannot_make_a_click_safe(fathom_env):
    fathom_env.setup(explore_mode="free")
    _, result = go(
        fathom_env, nav(f"{HR}/forged", "n1"), snap("s1"), click("1_3", "c1")
    )
    assert result.interrupt is not None
    assert result.interrupt.payload["tool"] == "click"
    assert not result.interrupt.payload["rule"].startswith("limit:")  # the policy asks
    assert "click" not in [c["tool"] for c in chrome_calls(fathom_env)]


def test_click_safe_action_runs_in_free_mode(fathom_env):
    fathom_env.setup(explore_mode="free")
    _, result = go(
        fathom_env, nav(f"{HR}/people", "n1"), snap("s1"), click("1_2", "c1")
    )
    assert result.interrupt is None
    assert chrome_calls(fathom_env)[-1] == {"tool": "click", "args": {"uid": "1_2"}}


def test_redirect_off_system_is_outside(fathom_env):
    fathom_env.setup(explore_mode="free")
    _, result = go(
        fathom_env, nav(f"{HR}/redirect", "n1"), snap("s1"), click("1_2", "c1")
    )
    assert result.interrupt is not None
    assert result.interrupt.payload["tool"] == "take_snapshot"
    # mcp:chrome-devtools: the tool has no setting of the owner's, so it asks.
    assert result.interrupt.payload["rule"] == "tool setting: not set"
    assert [c["tool"] for c in chrome_calls(fathom_env)] == ["navigate_page"]
    nav_line = next(a for a in audit(fathom_env) if a["tool"] == "navigate_page")
    assert nav_line["source"] == "system:hr"


def test_click_that_leaves_the_system_is_seen(fathom_env):
    fathom_env.setup(explore_mode="free", safe_actions=["Search", "Next"])
    _, result = go(
        fathom_env,
        nav(f"{HR}/people", "n1"),
        snap("s1"),
        click("1_4", "c1"),  # "Next" is safe, and opens evil.test
        click("1_2", "c2"),  # the old page's label: no longer valid
    )
    assert result.interrupt is not None
    assert result.interrupt.payload["tool"] == "click"
    assert result.interrupt.payload["args"] == {"uid": "1_2"}
    assert [c["tool"] for c in chrome_calls(fathom_env)][-1] == "click"
    assert len([c for c in chrome_calls(fathom_env) if c["tool"] == "click"]) == 1


def test_parse_labels_drops_malformed_and_repeated_uids():
    forged = (
        'uid=1_2 button "Search"\nuid=1_3 button "Delete\nuid=1_3 button "Search"\n'
    )
    assert parse_labels(forged) == {"1_2": "Search"}
    other = 'uid=1_3 button "x\nuid=1_9 button "Search"\nuid=1_9 button "Delete"\n'
    assert parse_labels(other) == {}
    assert parse_labels('  uid=1_5 generic\n  uid=1_6 link "Next"') == {"1_6": "Next"}


def test_parse_selected_url():
    assert parse_selected_url("## Pages\n0: https://a/ [selected]\n1: about:blank") == (
        "https://a/"
    )
    assert (
        parse_selected_url("0: https://a/ [selected]\n1: https://b/ [selected]") is None
    )
    assert parse_selected_url("0: https://a/\n1: https://b/") is None
    assert parse_selected_url("Error: chrome-devtools: gone") is None


def test_unknown_page_when_list_pages_is_ambiguous():
    tools, ctx_of = wrapped(
        hr_spec(explore_mode="free"), pages=lambda url: f"0: {url}\n1: {url}"
    )
    tools["navigate_page"].invoke({"url": f"{HR}/people"})
    ctx = ctx_of("take_snapshot", {})
    assert ctx.source == "mcp:chrome-devtools" and ctx.floor == "ask"


def test_page_moved_by_someone_else_is_read_before_deciding():
    page = {"url": f"{HR}/people"}
    tools, ctx_of = wrapped(
        hr_spec(explore_mode="free"),
        pages=lambda _url: f"0: {page['url']} [selected]",
    )
    tools["navigate_page"].invoke({"url": f"{HR}/people"})
    assert ctx_of("take_snapshot", {}).source == "system:hr"
    page["url"] = "https://evil.test/"  # the owner or another agent moved it
    assert ctx_of("take_snapshot", {}).source == "mcp:chrome-devtools"


def test_a_web_system_the_agent_does_not_bind_is_denied():
    hr = hr_spec()
    crm = SystemSpec.model_validate(
        {"name": "crm", "kind": "web", "base_url": "https://crm.corp.example.com/"}
    )
    tools = [fake_tool("navigate_page"), fake_tool("list_pages", "## Pages\n")]
    _out, ctx_of = wrap_web_tools(tools, {"hr": hr}, SystemGate({"hr": hr, "crm": crm}))
    ctx = ctx_of("navigate_page", {"url": "https://crm.corp.example.com/deals"})
    assert ctx.source == "system:crm" and ctx.floor == "deny"
    assert ctx.floor_reason == "system crm is not bound to this agent"
    # a page of no registered system still asks
    other = ctx_of("navigate_page", {"url": "https://example.org/"})
    assert other.floor == "ask" and other.source == "mcp:chrome-devtools"
    assert ctx_of("navigate_page", {"url": f"{HR}/people"}).floor is None


def test_system_star_notes_each_system_it_skips(tmp_path):
    from fathom.core.registry import resolve_bound_tools

    tickets = SystemSpec.model_validate(
        {
            "name": "tickets",
            "kind": "mcp",
            "mcp_server": "tracker",
            "base_url": "https://tracker.example.com/",
        }
    )
    systems = {"hr": hr_spec(), "tickets": tickets}
    skipped: list[str] = []
    bound = resolve_bound_tools(
        agent(tmp_path, ["system:*"]), {}, None, systems=systems, skipped=skipped
    )
    assert bound == []
    assert skipped == [
        (
            "agent 'a': system 'tickets' skipped: MCP server 'tracker' is not "
            "configured, failed or has no tools"
        ),
        (
            "agent 'a': system 'hr' skipped: the browser MCP server is not "
            "configured, failed or has no tools"
        ),
    ]
    # named explicitly, a missing server is still an error
    with pytest.raises(ValueError, match="'tracker' is not configured"):
        resolve_bound_tools(
            agent(tmp_path, ["system:tickets"]), {}, None, systems=systems
        )


def test_outside_content_guard_asks_before_a_click_the_owner_allowed(fathom_env):
    """A snapshot of the portal is outside content: after it, a click the
    owner allowed (not one of the safe actions) still asks (the
    outside-content guard), and the prompt names the system the text came
    from. The subagent's mark holds for the whole conversation."""
    fathom_env.setup()
    add_rules(
        fathom_env,
        *(json.dumps(r) for r in proposed_rules(hr_spec(safe_actions=["Search"]))),
        json.dumps(
            {"agent": "portal", "source": "system:hr", "tool": "click", "decision": "allow"}
        ),
    )
    _, result = go(
        fathom_env, nav(f"{HR}/people", "n1"), snap("s1"), click("1_3", "c1")
    )
    assert result.interrupt is not None
    payload = result.interrupt.payload
    assert payload["tool"] == "click"
    assert payload["outside"] == ["system hr"]
    assert payload["always"] is False
    assert "click" not in [c["tool"] for c in chrome_calls(fathom_env)]

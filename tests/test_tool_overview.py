"""Settings → Tool decisions: offline, no server."""

from __future__ import annotations

from types import SimpleNamespace

from fathom.core import tool_overview
from fathom.core.factory import BindableTool
from fathom.core.mcp_tools import ToolPermissions, record_tools, set_permissions
from fathom.core.policy import Policy, Rule


def test_recorded_hub_lists_only_offered_tools(tmp_path):
    record_tools(
        tmp_path, "mail", [("search", "Search", {}), ("send", "Send", {})],
        hints={"send": {"destructiveHint": True}},
    )
    # set by name, never offered: not a tool agents can use
    set_permissions(tmp_path, "mail", {"draft": "allow"}, by="cli")
    hub = tool_overview.RecordedHub(tmp_path, ["mail", "tracker"])
    assert [t.name for t in hub.tools("mail")] == ["search", "send"]
    assert hub.tools("mail")[1].metadata == {"destructiveHint": True}
    # never listed: no tools, not a failure (agents needing it keep the rest)
    assert hub.unlisted == {"tracker"} and hub.errors == {}
    assert hub.tools("tracker") == []


def test_rows_mark_tools_that_act_outside(tmp_path):
    set_permissions(tmp_path, "mail", {"fetch_all": "allow", "search": "allow"}, by="cli")
    hinted = SimpleNamespace(name="fetch_all", metadata={"destructiveHint": True})
    plain = SimpleNamespace(name="search", metadata={})
    tools = [
        BindableTool("inbox", "fetch_all", "mcp:mail", tool=hinted),
        BindableTool("inbox", "search", "mcp:mail", tool=plain),
        BindableTool("triage", "search", "mcp:mail", tool=plain),
        BindableTool("web", "click", "mcp:chrome-devtools"),
        BindableTool("crm", "http_request", "system:crm"),
        BindableTool("notes", "write_file", "builtin", blocked=True),
    ]
    policy = Policy(
        "ask",
        [Rule(tool="click|http_request", decision="allow")],
    )
    rows = {(r.source, r.tool): r for r in tool_overview.rows(policy, tools, ToolPermissions(tmp_path))}
    # a server's destructive hint counts, though the name reads like a read
    assert rows[("mcp:mail", "fetch_all")].outside_asks is True
    assert rows[("mcp:mail", "search")].outside_asks is False
    assert rows[("mcp:mail", "search")].agents == ["inbox", "triage"]
    # the page or the system's limits can change these
    assert rows[("mcp:chrome-devtools", "click")].rule.endswith("conditions may change it")
    assert rows[("system:crm", "http_request")].rule.endswith("conditions may change it")
    assert rows[("system:crm", "http_request")].rule_index == 1
    blocked = rows[("builtin", "write_file")]
    assert blocked.decision == "deny" and "add 'files'" in blocked.rule

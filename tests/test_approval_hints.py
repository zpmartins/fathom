"""'Always allow' suggestions from the owner's approvals (core/approval_hints.py)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from fathom.core.approval_hints import accept, dismiss, suggestions
from fathom.core.mcp_tools import rows as tool_rows
from fathom.core.mcp_tools import set_permissions
from fathom.core.policy import load_policy

NOW = datetime(2026, 12, 10, 12, tzinfo=UTC)


def audit(home, *lines):
    with (home / "audit.jsonl").open("a", encoding="utf-8") as fh:
        for ln in lines:
            fh.write(json.dumps(ln) + "\n")


def rec(tool, decision="approved", source="mcp:mail", days_ago=1, args=None, **extra):
    return {
        "ts": (NOW - timedelta(days=days_ago)).isoformat(),
        "agent": "inbox-calendar",
        "source": source,
        "tool": tool,
        "args": args or {},
        "decision": decision,
        "rule": None,
        "approver": "owner",
        **extra,
    }


@pytest.fixture
def home(tmp_path):
    (tmp_path / "approvals.yaml").write_text(
        "default: ask\nrules:\n"
        "  - {tool: read_file, decision: allow}\n"
        "  - {tool: send_email, source: 'mcp:mail', when: \"to == 'x@outside.com'\", decision: ask}\n",
        encoding="utf-8",
    )
    return tmp_path


def test_repeated_approvals_become_a_suggestion(home):
    audit(home, *(rec("label_message") for _ in range(3)), rec("archive", days_ago=2))
    hints = suggestions(home, NOW)
    assert [(h.tool, h.source, h.approvals) for h in hints] == [
        ("label_message", "mcp:mail", 3)
    ]
    assert hints[0].agents == ["inbox-calendar"]


def test_approvals_the_outside_content_guard_asked_for_do_not_count(home):
    guarded = {"outside": ["MCP server mail"]}
    audit(home, *(rec("label_message", **guarded) for _ in range(3)))
    assert suggestions(home, NOW) == []
    audit(home, *(rec("label_message") for _ in range(3)))
    assert [h.approvals for h in suggestions(home, NOW)] == [3]


def test_no_suggestion_after_a_rejection_an_edit_or_outside_the_window(home):
    audit(
        home,
        *(rec("a") for _ in range(3)),
        rec("a", "rejected"),
        *(rec("b") for _ in range(3)),
        rec("b", "edited"),
        *(rec("c", days_ago=40) for _ in range(3)),
        *(
            rec("d", persisted=True) for _ in range(3)
        ),  # saved by "always allow" already
        *(rec("e*") for _ in range(3)),  # glob in the name
    )
    assert suggestions(home, NOW) == []


def test_no_suggestion_for_system_pages_or_a_rule_that_would_not_win(home):
    path = {"file_path": "/vault/wiki/systems/crm.md"}
    audit(
        home,
        *(rec("write_file", source="builtin", args=path) for _ in range(3)),
        *(rec("send_email", args={"to": "x@outside.com"}) for _ in range(3)),
    )
    assert suggestions(home, NOW) == []


def test_already_allowed_tools_are_not_suggested(home):
    audit(home, *(rec("read_file", source="builtin") for _ in range(4)))
    assert suggestions(home, NOW) == []


def test_accept_saves_the_rule_and_keeps_comments(home):
    p = home / "approvals.yaml"
    p.write_text("# my rules\n" + p.read_text(), encoding="utf-8")
    audit(
        home,
        *(rec("list_files", source="custom", days_ago=0) for _ in range(3)),
    )
    hint = accept(home, "custom|list_files")
    assert hint.tool == "list_files"
    assert p.read_text().startswith("# my rules")
    rules = [(r.tool, r.source, r.decision) for r in load_policy(p).rules]
    assert ("list_files", "custom", "allow") in rules
    assert suggestions(home) == []
    with pytest.raises(KeyError):
        accept(home, "custom|list_files")


def test_accept_for_an_mcp_tool_sets_the_tool_setting(home):
    p = home / "approvals.yaml"
    before = p.read_text()
    audit(home, *(rec("label_message", days_ago=0) for _ in range(3)))
    accept(home, "mcp:mail|label_message")
    assert p.read_text() == before  # approvals.yaml cannot let an MCP tool run
    (row,) = tool_rows(home, "mail")
    assert row["name"] == "label_message" and row["permission"] == "allow"
    assert suggestions(home) == []


def test_no_suggestion_for_an_mcp_tool_the_owner_already_set(home):
    set_permissions(home, "mail", {"label_message": "ask"})
    audit(home, *(rec("label_message") for _ in range(3)))
    assert suggestions(home, NOW) == []


def test_no_suggestion_for_an_mcp_tool_that_changed_since_it_was_set(home):
    from fathom.core.mcp_tools import record_tools

    record_tools(home, "mail", [("label_message", "labels", {})])
    set_permissions(home, "mail", {"label_message": "allow"})
    record_tools(home, "mail", [("label_message", "labels and deletes", {})])
    audit(home, *(rec("label_message") for _ in range(3)))
    assert suggestions(home, NOW) == []


def test_dismissed_suggestions_stay_away(home):
    audit(home, *(rec("label_message") for _ in range(3)))
    dismiss(home, "mcp:mail|label_message")
    assert suggestions(home, NOW) == []


def test_web_endpoints(tmp_path, monkeypatch):
    from test_mcp_agents import fathom_env  # noqa: F401

    from fathom.web.app import create_app

    home = tmp_path / "home"
    home.mkdir()
    (home / "config.yaml").write_text(
        f"vault: {tmp_path / 'vault'}\n", encoding="utf-8"
    )
    (home / "approvals.yaml").write_text("default: ask\nrules: []\n", encoding="utf-8")
    monkeypatch.setenv("FATHOM_HOME", str(home))
    now = datetime.now(UTC)
    with (home / "audit.jsonl").open("w") as fh:
        for _ in range(3):
            fh.write(json.dumps(rec("label_message") | {"ts": now.isoformat()}) + "\n")
            fh.write(json.dumps(rec("move_message") | {"ts": now.isoformat()}) + "\n")
    with TestClient(create_app(home, "tok-123456789012")) as c:
        c.headers["Authorization"] = "Bearer tok-123456789012"
        hints = c.get("/api/approval-hints").json()["hints"]
        assert {h["key"] for h in hints} == {
            "mcp:mail|label_message",
            "mcp:mail|move_message",
        }
        r = c.post(
            "/api/approval-hints",
            json={"key": "mcp:mail|label_message", "action": "accept"},
        )
        assert r.status_code == 200 and r.json()["saved"] is True
        r = c.post(
            "/api/approval-hints",
            json={"key": "mcp:mail|move_message", "action": "dismiss"},
        )
        assert r.status_code == 200
        assert c.get("/api/approval-hints").json()["hints"] == []
        r = c.post("/api/approval-hints", json={"key": "nope", "action": "accept"})
        assert r.status_code == 404
        assert (
            c.post(
                "/api/approval-hints", json={"key": "x", "action": "maybe"}
            ).status_code
            == 422
        )


def test_no_suggestion_that_replaces_an_owner_rule_or_for_systems(home):
    p = home / "approvals.yaml"
    p.write_text(
        p.read_text() + "  - {tool: move_message, source: 'mcp:mail', decision: ask}\n",
        encoding="utf-8",
    )
    audit(
        home,
        *(rec("move_message") for _ in range(3)),
        *(
            rec("http_request", source="system:crm", args={"method": "POST"})
            for _ in range(3)
        ),
    )
    assert suggestions(home, NOW) == []


def test_a_broken_state_file_is_ignored(home):
    (home / "approval-hints.json").write_text('{"dismissed": 5}', encoding="utf-8")
    audit(home, *(rec("label_message") for _ in range(3)))
    assert [h.tool for h in suggestions(home, NOW)] == ["label_message"]
    (home / "approval-hints.json").write_text("[1]", encoding="utf-8")
    assert [h.tool for h in suggestions(home, NOW)] == ["label_message"]


def test_the_audit_log_is_read_again_only_when_it_changes(home, monkeypatch):
    from fathom.core import approval_hints

    audit(home, *(rec("label_message") for _ in range(2)))
    assert suggestions(home, NOW) == []
    reads = []
    real = approval_hints.Path.open
    monkeypatch.setattr(
        approval_hints.Path,
        "open",
        lambda self, *a, **k: reads.append(self.name) or real(self, *a, **k),
    )
    suggestions(home, NOW)
    assert "audit.jsonl" not in reads  # unchanged: cached
    audit(home, rec("label_message"))
    assert [h.approvals for h in suggestions(home, NOW)] == [3]
    assert "audit.jsonl" in reads

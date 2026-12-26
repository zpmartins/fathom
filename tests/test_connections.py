"""Which MCP server does which job (core/connections.py, ADR-0018)."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from test_mail_capture import AUTH, TOKEN
from test_mcp_agents import fathom_env as env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app as cli_app
from fathom.core import connections as cn
from fathom.core.config import load_config
from fathom.core.settings import SettingsError, save_mcp_server
from fathom.web.app import create_app

ISSUES = {
    "server": "tracker",
    "get": {"tool": "issue_read", "args": {"n": "{number}"}, "status": "state"},
    "transition": {"tool": "issue_write", "args": {"n": "{number}", "state": "closed"}},
    "done": ["closed"],
}


@pytest.fixture
def home(env):  # noqa: F811
    save_mcp_server(env.home, "tracker", {"command": "x"}, create=True)
    return env.home


def test_save_and_clear_a_job(home):
    cn.save(home, "issues", ISSUES)
    src = load_config(home).issue_todos.source
    assert src.server == "tracker" and src.transitions is None and src.done == ["closed"]
    with pytest.raises(cn.BadConnection, match="no MCP server named 'nope'"):
        cn.save(home, "issues", {**ISSUES, "server": "nope"})
    with pytest.raises(SettingsError, match="issue_todos.source.transition"):
        cn.save(home, "issues", {k: v for k, v in ISSUES.items() if k != "transition"})
    assert load_config(home).issue_todos.source == src  # a bad save changes nothing
    cn.save(home, "issues", None)
    assert load_config(home).issue_todos.source is None
    with pytest.raises(cn.BadConnection, match="no connection"):
        cn.save(home, "weather", ISSUES)


def test_downloads_and_replies(home):
    d = {"server": "tracker", "tool": "get_file", "arg": "id", "content": "data"}
    cn.save_downloads(home, [d])
    assert cn.downloads(home)["tracker"]["tool"] == "get_file"
    with pytest.raises(cn.BadConnection, match="one download tool"):
        cn.save_downloads(home, [d, d])
    cn.save_downloads(home, [])
    assert cn.downloads(home) == {}
    cn.save_drafts(home, {"mail_server": "post", "chat_server": "talk"})
    assert load_config(home).drafts.chat_server == "talk"


def test_every_job_field_is_in_its_model():
    """What the Settings form asks for is what the config takes."""
    from fathom.core import config

    models = {
        "calendar": config.MailCalendarCfg,
        "issues": config.IssueSourceCfg,
        "publish": config.PublishSourceCfg,
    }
    for j in cn.JOBS:
        model = models[j.id]
        for f in j.fields:
            assert f["key"] in model.model_fields
        for part in j.parts:
            m = model
            if part["name"]:
                ann = model.model_fields[part["name"]].annotation
                m = next((a for a in getattr(ann, "__args__", ()) if hasattr(a, "model_fields")), ann)
            assert {"tool", "args"} <= set(m.model_fields)
            assert {f["key"] for f in part["fields"]} == set(m.model_fields) - {"tool", "args", "server"}


def test_cli_and_web(home):
    (home / "mcp_tools.json").write_text(
        json.dumps({"servers": {"tracker": {"tools": {"issue_read": {}, "issue_write": {}}}}})
    )
    with TestClient(create_app(home, TOKEN)) as c:
        c.headers.update(AUTH)
        got = c.get("/api/settings/connections").json()
        assert {"name": "tracker", "tools": ["issue_read", "issue_write"]} in got["servers"]
        assert [j["id"] for j in got["jobs"]] == ["calendar", "issues", "publish"]
        r = c.put("/api/settings/connections", json={"job": "issues", "value": ISSUES})
        assert r.status_code == 200, r.text
        assert r.json()["jobs"][1]["value"]["get"]["status"] == "state"
        for bad in ({"job": "issues", "value": {"server": "nope"}}, {"job": "x"}, {"colour": 1}):
            assert c.put("/api/settings/connections", json=bad).status_code == 422
        r = c.put("/api/settings/connections", json={"drafts": {"chat_server": "talk"}})
        assert r.json()["drafts"] == {"mail_server": "mail", "chat_server": "talk"}
        assert c.get("/api/settings/issue-todos").json()["source"] == "MCP server tracker"
    out = CliRunner().invoke(cli_app, ["connections"]).output
    assert "tracker: issue_read, issue_write" in out
    assert "(not set)" in out and "chat through talk" in out

"""The Settings screen's API: agents, routines, MCP servers, secrets. Offline."""

# ruff: noqa: F811
from __future__ import annotations

import json
import sys

import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import SERVERS
from test_mcp_agents import fathom_env as base_env  # noqa: F401

from fathom.core.config import load_config
from fathom.core.factory import agent_search_path
from fathom.core.registry import discover_agents
from fathom.core.scheduler import build_scheduler, sync_jobs
from fathom.web.app import create_app

TOKEN = "test-token-123456"
SECRET = "s3cr3t-value-98765"


@pytest.fixture
def env(base_env):
    return base_env


@pytest.fixture
def changed():
    return []


@pytest.fixture
def client(env, changed):
    app = create_app(env.home, TOKEN, on_routines_changed=lambda: changed.append(1))
    with TestClient(app) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        yield c


def agents(client) -> dict:
    return {a["name"]: a for a in client.get("/api/settings/agents").json()["agents"]}


# -- agents ---------------------------------------------------------------------------


def test_agents_list_builtins_and_customising_one_overrides_it(env, client):
    listed = agents(client)
    assert listed["librarian"]["source"] == "builtin"
    assert "search" in client.get("/api/settings/agents").json()["tools"]

    r = client.put(
        "/api/settings/agents/librarian",
        json={"enabled": False, "model": "main", "prompt": "Be brief."},
    )
    assert r.status_code == 200, r.text
    assert r.json()["source"] == "override" and r.json()["enabled"] is False
    copy = env.home / "agents" / "librarian"
    assert (copy / "prompt.md").read_text() == "Be brief."
    assert "model: main" in (copy / "agent.yaml").read_text()
    cfg = load_config(env.home)
    assert "librarian" not in {
        a.name for a in discover_agents(agent_search_path(cfg, env.home)).agents
    }

    assert client.delete("/api/settings/agents/librarian").status_code == 200
    assert not copy.exists()
    assert agents(client)["librarian"]["source"] == "builtin"
    # a built-in itself cannot be removed
    assert client.delete("/api/settings/agents/librarian").status_code == 422


def test_create_agent_and_reject_bad_input(env, client):
    r = client.post(
        "/api/settings/agents",
        json={
            "name": "release-notes",
            "description": "Writes release notes from merged work.",
            "tools": ["files", "search", "mcp:github?"],
            "prompt": "You write release notes.",
        },
    )
    assert r.status_code == 200, r.text
    a = agents(client)["release-notes"]
    assert a["source"] == "custom" and a["tools"] == ["files", "search", "mcp:github?"]
    assert (
        client.post("/api/settings/agents", json={"name": "release-notes"}).status_code
        == 422
    )
    bad_tool = client.put(
        "/api/settings/agents/release-notes", json={"tools": ["rm-rf"]}
    )
    assert bad_tool.status_code == 422 and "unknown tool" in bad_tool.text
    bad_model = client.put("/api/settings/agents/release-notes", json={"model": "nope"})
    assert bad_model.status_code == 422
    assert (
        client.post("/api/settings/agents", json={"name": "Bad Name"}).status_code
        == 422
    )
    assert client.delete("/api/settings/agents/release-notes").status_code == 200
    assert "release-notes" not in agents(client)


def test_agents_dir_is_added_to_config_when_missing(env, client):
    cfg = env.home / "config.yaml"
    cfg.write_text(
        cfg.read_text().replace("  agents_dirs: [agents]\n", ""), encoding="utf-8"
    )
    r = client.post("/api/settings/agents", json={"name": "helper", "prompt": "Hi."})
    assert r.status_code == 200, r.text
    assert load_config(env.home).orchestrator.agents_dirs
    assert (env.home / "agents" / "helper" / "agent.yaml").is_file()


def test_agent_prompt_holding_a_secret_is_read_only(env, client):
    client.post("/api/secrets", json={"name": "CRM_TOKEN", "value": SECRET})
    client.post(
        "/api/settings/agents", json={"name": "crm", "prompt": f"token {SECRET}"}
    )
    a = agents(client)["crm"]
    assert a["prompt_editable"] is False and SECRET not in a["prompt"]
    r = client.put("/api/settings/agents/crm", json={"prompt": "token ***"})
    assert r.status_code == 409
    assert SECRET in (env.home / "agents/crm/prompt.md").read_text()
    # other fields still save
    assert (
        client.put("/api/settings/agents/crm", json={"enabled": False}).status_code
        == 200
    )


# -- routines ---------------------------------------------------------------------------


def test_routine_schedule_edits_keep_config_comments(env, client, changed):
    cfg = env.home / "config.yaml"
    cfg.write_text("# my notes\n" + cfg.read_text(), encoding="utf-8")
    r = client.put(
        "/api/settings/routines/daily-brief", json={"schedule": "30 6 * * 1-5"}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["schedule"] == "30 6 * * 1-5" and body["next_run"]
    assert "# my notes" in cfg.read_text()
    assert load_config(env.home).routines["daily-brief"].schedule == "30 6 * * 1-5"
    assert changed == [1]

    bad = client.put("/api/settings/routines/daily-brief", json={"schedule": "nope"})
    assert bad.status_code == 422 and "cron" in bad.text
    assert load_config(env.home).routines["daily-brief"].schedule == "30 6 * * 1-5"

    off = client.put("/api/settings/routines/daily-brief", json={"enabled": False})
    assert off.json()["enabled"] is False and off.json()["next_run"] is None
    on = client.put("/api/settings/routines/daily-brief", json={"enabled": True})
    assert on.json()["enabled"] is True
    assert load_config(env.home).routines["daily-brief"].enabled is True


def test_create_edit_and_remove_a_routine(env, client):
    r = client.post(
        "/api/settings/routines",
        json={
            "name": "friday-wins",
            "description": "Wins of the week",
            "prompt": "List this week's wins.",
            "schedule": "0 17 * * 5",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["source"] == "custom"
    text = (env.home / "routines" / "friday-wins.md").read_text()
    assert "Wins of the week" in text and "List this week's wins." in text

    # editing a built-in's prompt writes an override; removing it resets
    r = client.put("/api/settings/routines/weekly-review", json={"prompt": "Short."})
    assert r.json()["source"] == "override"
    assert client.delete("/api/settings/routines/weekly-review").status_code == 200
    routines = {
        x["name"]: x for x in client.get("/api/settings/routines").json()["routines"]
    }
    assert routines["weekly-review"]["source"] == "builtin"

    assert client.delete("/api/settings/routines/friday-wins").status_code == 200
    assert "friday-wins" not in load_config(env.home).routines
    assert (
        client.post(
            "/api/settings/routines", json={"name": "empty", "prompt": " "}
        ).status_code
        == 422
    )


def test_sync_jobs_follows_the_config(env, client):
    # the gardener (F-029) and themes (F-030) are on by default
    nightly = {"fathom:gardener", "fathom:themes"}
    scheduler = build_scheduler(env.home, lambda name: None)
    assert {j.id for j in scheduler.get_jobs()} == nightly
    client.put("/api/settings/routines/daily-brief", json={"schedule": "0 7 * * *"})
    sync_jobs(scheduler, env.home, lambda name: None)
    assert {j.id for j in scheduler.get_jobs()} == {"daily-brief", *nightly}
    client.put("/api/settings/routines/daily-brief", json={"enabled": False})
    sync_jobs(scheduler, env.home, lambda name: None)
    assert {j.id for j in scheduler.get_jobs()} == nightly


# -- MCP servers ------------------------------------------------------------------------


def test_mcp_literal_credentials_are_never_returned(env, client):
    r = client.post(
        "/api/settings/mcp",
        json={
            "name": "tracker",
            "command": "npx",
            "args": ["-y", "tracker-mcp"],
            "env": {
                "API_TOKEN": "literal-tok-123456",
                "REGION": "eu",
                "KEY": "${TRK_KEY}",
            },
        },
    )
    assert r.status_code == 200, r.text
    assert "literal-tok-123456" not in r.text
    http = client.post(
        "/api/settings/mcp",
        json={
            "name": "docs",
            "transport": "streamable_http",
            "url": "https://docs.example.com/mcp",
            "headers": {"Authorization": "Bearer ${DOCS_TOKEN}", "X-Raw": "rawvalue99"},
        },
    )
    assert http.status_code == 200, http.text
    listed = {s["name"]: s for s in client.get("/api/settings/mcp").json()["servers"]}
    assert listed["tracker"]["env"] == {
        "API_TOKEN": None,
        "REGION": "eu",
        "KEY": "${TRK_KEY}",
    }
    assert listed["docs"]["headers"] == {
        "Authorization": "Bearer ${DOCS_TOKEN}",
        "X-Raw": None,
    }

    # saving with the hidden value as None keeps it; the UI never had it
    saved = client.put(
        "/api/settings/mcp/tracker",
        json={
            "command": "npx",
            "args": ["-y", "tracker-mcp@2"],
            "env": {"API_TOKEN": None},
        },
    )
    assert saved.status_code == 200, saved.text
    raw = json.loads((env.home / "mcp.json").read_text())["mcpServers"]["tracker"]
    assert raw["env"] == {"API_TOKEN": "literal-tok-123456"}
    assert raw["args"] == ["-y", "tracker-mcp@2"]

    # references show up as secrets to set
    names = {s["name"]: s for s in client.get("/api/secrets").json()["secrets"]}
    assert (
        names["DOCS_TOKEN"]["used_by"] == ["MCP docs"]
        and not names["DOCS_TOKEN"]["set"]
    )

    assert (
        client.put("/api/settings/mcp/docs", json={"transport": "sse"}).status_code
        == 422
    )
    assert client.delete("/api/settings/mcp/docs").status_code == 200
    assert "docs" not in json.loads((env.home / "mcp.json").read_text())["mcpServers"]


def test_mcp_test_lists_tools_with_decisions(env, client):
    client.post(
        "/api/settings/mcp",
        json={
            "name": "mail",
            "command": sys.executable,
            "args": [str(SERVERS / "fake_mail.py")],
            "env": {"FAKE_LOG": str(env.log)},
        },
    )
    r = client.post("/api/settings/mcp/mail/test")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] and body["tools"]
    assert {"allow", "ask"} & {t["decision"] for t in body["tools"]}

    client.put(
        "/api/settings/mcp/mail",
        json={
            "command": sys.executable,
            "args": [str(SERVERS / "fake_mail.py")],
            "disabled": True,
        },
    )
    assert client.post("/api/settings/mcp/mail/test").status_code == 409


# -- secrets and models -------------------------------------------------------------------


def test_secret_can_be_removed_and_models_report_key_status(env, client):
    client.post("/api/secrets", json={"name": "ANTHROPIC_API_KEY", "value": SECRET})
    models = client.get("/api/settings/models").json()["models"]
    assert models[0]["name"] == "main" and models[0]["key_set"] is True
    assert SECRET not in json.dumps(models)
    assert client.delete("/api/secrets/ANTHROPIC_API_KEY").status_code == 200
    assert SECRET not in (env.home / ".env").read_text()
    assert client.delete("/api/secrets/ANTHROPIC_API_KEY").status_code == 404
    listed = {s["name"]: s for s in client.get("/api/secrets").json()["secrets"]}
    assert listed["ANTHROPIC_API_KEY"] == {
        "name": "ANTHROPIC_API_KEY",
        "set": False,
        "stored": False,
        "used_by": ["model main"],
    }


# -- safety fixes (Dec 2026) -----------------------------------------------------------


def test_mcp_save_keeps_a_stored_secret_the_ui_got_masked(env, client):
    client.post("/api/secrets", json={"name": "TRK_TOKEN", "value": SECRET})
    r = client.post(
        "/api/settings/mcp",
        json={"name": "tracker", "command": "npx", "args": ["--token", SECRET]},
    )
    assert r.status_code == 200, r.text
    listed = {s["name"]: s for s in client.get("/api/settings/mcp").json()["servers"]}
    shown = listed["tracker"]["args"]
    assert SECRET not in json.dumps(shown) and shown[0] == "--token"
    # the UI saves what it was shown, plus one real change
    saved = client.put(
        "/api/settings/mcp/tracker",
        json={"command": "npx", "args": [*shown, "--verbose"]},
    )
    assert saved.status_code == 200, saved.text
    raw = json.loads((env.home / "mcp.json").read_text())["mcpServers"]["tracker"]
    assert raw["args"] == ["--token", SECRET, "--verbose"]


def test_agent_save_keeps_a_masked_description_and_its_lines(env, client):
    client.post("/api/secrets", json={"name": "CRM_TOKEN", "value": SECRET})
    made = client.post(
        "/api/settings/agents",
        json={"name": "crm", "description": f"Uses {SECRET}.\nSecond line."},
    )
    assert made.status_code == 200, made.text
    shown = agents(client)["crm"]["description"]
    assert SECRET not in shown
    r = client.put(
        "/api/settings/agents/crm", json={"description": shown, "enabled": True}
    )
    assert r.status_code == 200, r.text
    text = (env.home / "agents/crm/agent.yaml").read_text()
    assert SECRET in text and "***" not in text
    found = discover_agents(agent_search_path(load_config(env.home), env.home))
    a = {s.name: s for s in found.agents}
    assert a["crm"].description.splitlines() == [f"Uses {SECRET}.", "Second line."]


def test_broken_agent_and_routine_files_are_422_not_500(env, client):
    cfg = env.home / "config.yaml"
    cfg.write_text(cfg.read_text() + "\nroutines: [not, a, mapping\n", encoding="utf-8")
    r = client.put("/api/settings/routines/daily-brief", json={"enabled": False})
    assert r.status_code == 422, r.text


def test_routine_save_says_whether_the_scheduler_took_it(env):
    app = create_app(env.home, TOKEN, on_routines_changed=lambda: False)
    with TestClient(app) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        r = c.put("/api/settings/routines/daily-brief", json={"enabled": False})
        assert r.status_code == 200 and r.json()["rescheduled"] is False
    app = create_app(env.home, TOKEN)
    with TestClient(app) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        r = c.put("/api/settings/routines/daily-brief", json={"enabled": True})
        assert r.json()["rescheduled"] is False


def test_routine_save_reports_rescheduled(env, client, changed):
    r = client.put("/api/settings/routines/daily-brief", json={"enabled": False})
    assert r.json()["rescheduled"] is True and changed == [1]


def test_a_removed_secret_stays_masked(env, client):
    client.post("/api/secrets", json={"name": "OLD_TOKEN", "value": SECRET})
    page = env.vault / "wiki/people/leak.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(f"# Leak\n\nold token {SECRET}\n", encoding="utf-8")
    assert client.delete("/api/secrets/OLD_TOKEN").status_code == 200
    r = client.get("/api/wiki/page", params={"path": "wiki/people/leak.md"})
    assert r.status_code == 200, r.text
    assert SECRET not in r.text


def test_routine_last_run_is_the_latest_by_time(env, client):
    lines = [
        {
            "at": "2026-12-09T07:00:00+00:00",
            "routine": "daily-brief",
            "outcome": "done",
        },
        {
            "at": "2026-12-08T07:00:00+00:00",
            "routine": "daily-brief",
            "outcome": "error",
        },
        {"at": "bad", "routine": "daily-brief", "outcome": "error"},
    ]
    (env.home / "routines.log").write_text(
        "".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8"
    )
    routines = client.get("/api/settings/routines").json()["routines"]
    last = {r["name"]: r for r in routines}["daily-brief"]["last_run"]
    assert last["at"] == "2026-12-09T07:00:00+00:00" and last["outcome"] == "done"


def test_masked_list_items_that_could_be_two_secrets_are_refused(env, client):
    other = "0th3r-secret-55555"
    client.post("/api/secrets", json={"name": "A_TOKEN", "value": SECRET})
    client.post("/api/secrets", json={"name": "B_TOKEN", "value": other})
    client.post(
        "/api/settings/mcp",
        json={"name": "t", "command": "npx", "args": ["--a", SECRET, "--b", other]},
    )
    shown = {s["name"]: s for s in client.get("/api/settings/mcp").json()["servers"]}[
        "t"
    ]["args"]
    assert shown == ["--a", "***", "--b", "***"]
    # same shape: each stays in its place
    ok = client.put("/api/settings/mcp/t", json={"command": "npx", "args": shown})
    assert ok.status_code == 200, ok.text
    raw = json.loads((env.home / "mcp.json").read_text())["mcpServers"]["t"]
    assert raw["args"] == ["--a", SECRET, "--b", other]
    # the first pair dropped: which secret "***" was is unknown, so refuse
    bad = client.put("/api/settings/mcp/t", json={"command": "npx", "args": shown[2:]})
    assert bad.status_code == 409
    raw = json.loads((env.home / "mcp.json").read_text())["mcpServers"]["t"]
    assert raw["args"] == ["--a", SECRET, "--b", other]


# -- per-tool settings for MCP tools ------------------------------------------------------


def _add_fake_mail(env, client):
    r = client.post(
        "/api/settings/mcp",
        json={
            "name": "mail",
            "command": sys.executable,
            "args": [str(SERVERS / "fake_mail.py")],
            "env": {"FAKE_LOG": str(env.log)},
        },
    )
    assert r.status_code == 200, r.text


def test_mcp_test_records_tools_and_owner_sets_each_one(env, client):
    _add_fake_mail(env, client)
    assert client.get("/api/settings/mcp/mail/tools").json()["tools"] == []
    body = client.post("/api/settings/mcp/mail/test").json()
    assert body["ok"]
    by_name = {t["name"]: t for t in body["tools"]}
    # Nothing set yet: every tool asks, a deny rule still blocks, and the
    # shipped rules show up as suggestions.
    assert by_name["search_messages"]["decision"] == "ask"
    assert by_name["search_messages"]["state"] == "unset"
    assert by_name["search_messages"]["suggested"] == "allow"
    assert by_name["trash_message"]["decision"] == "deny"
    servers = {s["name"]: s for s in client.get("/api/settings/mcp").json()["servers"]}
    assert servers["mail"]["tools_count"] == 8
    assert servers["mail"]["tools_unset"] == 8

    r = client.put(
        "/api/settings/mcp/mail/tools",
        json={"permissions": {"search_messages": "allow", "send_message": "deny"}},
    )
    assert r.status_code == 200, r.text
    rows = {t["name"]: t for t in r.json()["tools"]}
    assert rows["search_messages"]["permission"] == "allow"
    assert rows["search_messages"]["decision"] == "allow"
    assert rows["search_messages"]["set_by"] == "web"
    assert rows["send_message"]["decision"] == "deny"
    # Clearing a setting makes the tool ask again.
    r = client.put(
        "/api/settings/mcp/mail/tools",
        json={"permissions": {"send_message": None}},
    )
    assert {t["name"]: t for t in r.json()["tools"]}["send_message"]["state"] == "unset"
    servers = {s["name"]: s for s in client.get("/api/settings/mcp").json()["servers"]}
    assert servers["mail"]["tools_unset"] == 7

    # Only tools the server offered, and only allow / ask / deny / null.
    r = client.put(
        "/api/settings/mcp/mail/tools", json={"permissions": {"made_up": "allow"}}
    )
    assert r.status_code == 422 and "made_up" in r.json()["detail"]
    r = client.put(
        "/api/settings/mcp/mail/tools",
        json={"permissions": {"search_messages": "sometimes"}},
    )
    assert r.status_code == 422

    # Removing the server forgets its tools and settings.
    assert client.delete("/api/settings/mcp/mail").status_code == 200
    assert client.get("/api/settings/mcp/mail/tools").json()["tools"] == []


def test_mcp_token_cannot_change_settings(env):
    mcp_token = "mcp-token-123456789"
    app = create_app(env.home, TOKEN, mcp_token=mcp_token)
    with TestClient(app) as c:
        for method, path, body in (
            ("put", "/api/settings/mcp/mail/tools", {"permissions": {}}),
            ("put", "/api/settings/approvals", {"default": "allow", "rules": []}),
            ("get", "/api/settings/mcp", None),
        ):
            r = c.request(
                method.upper(),
                path,
                json=body,
                headers={"Authorization": f"Bearer {mcp_token}"},
            )
            assert r.status_code == 401, path


def test_one_screen_of_tool_decisions(env, client):
    """Every bound tool of every agent on one page, from the recorded lists:
    no MCP server is started to draw it."""
    _add_fake_mail(env, client)
    body = client.get("/api/settings/tools").json()
    assert body["servers"]["mail"]["listed"] is False
    assert "press Test" in body["servers"]["mail"]["error"]
    assert not [r for r in body["rows"] if r["source"] == "mcp:mail"]
    assert "orchestrator" in body["agents"] and "inbox-calendar" in body["agents"]
    by = {(r["source"], r["tool"]): r for r in body["rows"]}
    assert by[("builtin", "task")]["agents"] == ["orchestrator"]
    assert by[("builtin", "search_wiki")]["decision"] == "allow"

    assert client.post("/api/settings/mcp/mail/test").json()["ok"]
    client.put(
        "/api/settings/mcp/mail/tools",
        json={"permissions": {"search_messages": "allow", "send_message": "allow"}},
    )
    log_before = env.log.read_text() if env.log.exists() else ""
    body = client.get("/api/settings/tools").json()
    assert (env.log.read_text() if env.log.exists() else "") == log_before
    assert body["servers"]["mail"] == {"listed": True, "error": None}
    by = {(r["source"], r["tool"]): r for r in body["rows"]}
    search = by[("mcp:mail", "search_messages")]
    send = by[("mcp:mail", "send_message")]
    assert search["decision"] == "allow" and search["setting"] == "set"
    assert search["outside_asks"] is False  # it only reads
    assert send["decision"] == "allow" and send["outside_asks"] is True
    assert "inbox-calendar" in send["agents"]
    fwd = by[("mcp:mail", "forward_message")]
    assert fwd["decision"] == "ask" and fwd["setting"] == "unset"
    assert by[("mcp:mail", "trash_message")]["decision"] == "deny"

"""A home written by 0.1.0 keeps working (core/upgrade.py)."""

from __future__ import annotations

import json

import pytest
from test_mcp_agents import fathom_env as env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import drafts, upgrade
from fathom.core.config import load_config
from fathom.core.settings import user_agents_dir
from fathom.core.vault import Vault

OLD = """plugins:
  microsoft-365: {}
  atlassian-cloud: {url: "https://mcp.example.com", cloud_id: c1, confluence_space: "987"}
  code: {}
jira_todos:
  enabled: true
mail_capture:
  enabled: true  # mine
  safe_senders: [me@corp.example]
"""


def _old_home(env, text=OLD):  # noqa: F811
    agents = user_agents_dir(env.home, create=True)
    cfg = env.home / "config.yaml"
    cfg.write_text(cfg.read_text() + text)
    for name, plugin in (("teams", "microsoft-365"), ("code-analyst", "code")):
        (agents / name).mkdir(parents=True)
        (agents / name / ".fathom-plugin").write_text(plugin + "\n")
        (agents / name / "agent.yaml").write_text(f"name: {name}\n")
        (agents / name / "prompt.md").write_text('Use `draft_reply` (channel "teams", id).\n')
    return agents


def test_named_integrations_become_connections(env):  # noqa: F811
    agents = _old_home(env)
    (env.home / "mcp.json").write_text('{"mcpServers": {"mail": {"command": "npx"}}}')
    (env.home / "jira-todos.json").write_text('{"answered": ["aaa1"]}')
    d = drafts.create(env.home, channel="chat", to="a", subject="", body="Hi")
    p = env.home / "drafts" / f"{d.id}.json"
    p.write_text(p.read_text().replace('"chat"', '"teams"'))
    page = env.vault / "wiki/initiatives/kelp.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text('---\ntype: initiative\nconfluence_page: "42"\n---\nconfluence_page: in the text\n')
    Vault(env.vault).commit("kelp")

    lines = upgrade.run(env.home)
    assert any("jira_todos: is now issue_todos:" in x for x in lines)
    cfg = load_config(env.home)
    assert cfg.plugins == {"code": {}}
    assert cfg.issue_todos.enabled and cfg.mail_capture.enabled
    assert cfg.issue_todos.source.get.args["cloudId"] == "c1"
    assert cfg.issue_todos.source.transition.args["transition"] == {"id": "{transition}"}
    assert cfg.publish.source.space == "987" and cfg.publish.source.create.args["cloudId"] == "c1"
    assert cfg.mail_capture.source.tool == "list-mail-messages"
    assert cfg.mail_capture.calendar.server == "calendar"
    assert [x.server for x in cfg.downloads] == ["mail", "teams"]
    assert cfg.drafts.chat_server == "teams"
    assert "# mine" in (env.home / "config.yaml").read_text()
    assert "microsoft-365" in (env.home / upgrade.BACKUP).read_text()
    # servers and agents are the owner's now; other plugins' agents are not touched
    assert "npx" in (env.home / "mcp.json").read_text()
    assert not (agents / "teams" / ".fathom-plugin").exists()
    assert 'channel "chat"' in (agents / "teams" / "prompt.md").read_text()
    assert (agents / "code-analyst" / ".fathom-plugin").exists()
    assert json.loads((env.home / "issue-todos.json").read_text())["answered"] == ["aaa1"]
    assert drafts.load(env.home, d.id).channel == "chat"
    assert page.read_text() == '---\ntype: initiative\npublish_page: "42"\n---\nconfluence_page: in the text\n'
    assert Vault(env.vault).changed_paths() == set()
    assert upgrade.run(env.home) == []  # once


def test_the_owners_own_choices_win(env):  # noqa: F811
    _old_home(
        env,
        "plugins:\n  microsoft-365: {}\n  atlassian-server: {jira_url: 'https://j'}\n"
        "mail_capture:\n  source: {server: post, tool: find, items: messages}\n"
        "confluence:\n  source:\n    server: docs\n    create: {tool: c}\n    update: {tool: u}\n",
    )
    upgrade.run(env.home)
    cfg = load_config(env.home)
    src = cfg.mail_capture.source
    # what 0.1.0 filled in by default is now written out
    assert (src.server, src.items, src.from_) == ("post", "messages", "from.emailAddress.address")
    assert cfg.publish.source.server == "docs" and cfg.plugins == {}


def test_a_new_home_is_not_touched(env):  # noqa: F811
    before = (env.home / "config.yaml").read_text()
    assert upgrade.run(env.home) == []
    assert (env.home / "config.yaml").read_text() == before
    assert not (env.home / upgrade.BACKUP).exists()


def test_every_command_upgrades_first_and_says_so_once(env):  # noqa: F811
    _old_home(env)
    r = CliRunner().invoke(app, ["connections"])
    assert r.exit_code == 0, r.output
    assert "Upgraded from 0.1.0" in r.stderr and "Upgraded" not in r.stdout
    assert "atlassian: getJiraIssue" in r.stdout
    assert "Upgraded" not in CliRunner().invoke(app, ["connections"]).output


@pytest.mark.parametrize("text", ["plugins: [", "plugins:\n  microsoft-365: {}\nvault: 3\nmcp_timeout_s: x\n"])
def test_a_broken_config_is_left_for_the_owner(env, text):  # noqa: F811
    cfg = env.home / "config.yaml"
    cfg.write_text(text)
    r = CliRunner().invoke(app, ["connections"])
    assert r.exit_code != 0 and cfg.read_text() == text


def test_a_missing_site_id_is_said(env):  # noqa: F811
    _old_home(env, "plugins:\n  atlassian-cloud: {url: x}\n")
    assert any("fill in cloudId" in x for x in upgrade.run(env.home))
    assert load_config(env.home).issue_todos.source.server == "atlassian"

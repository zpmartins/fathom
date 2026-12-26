"""CLI tests (Task 11): CliRunner, FATHOM_HOME=tmp, scripted fake model. Offline."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fakes import ScriptedChatModel
from langchain_core.messages import AIMessage
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import models
from fathom.core.vault import Vault

runner = CliRunner()


def call(name: str, args: dict, cid: str) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": cid}])


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    vault = tmp_path / "vault"
    home.mkdir()
    (home / "config.yaml").write_text(
        f"vault: {vault}\n"
        "models:\n  main: {provider: anthropic, model: x, api_key_env: ANTHROPIC_KEY}\n"
        "orchestrator:\n  model: main\n  agents_dirs: []\n",
        encoding="utf-8",
    )
    Vault(vault).init()
    model = ScriptedChatModel()
    monkeypatch.setenv("FATHOM_HOME", str(home))
    monkeypatch.delenv("ANTHROPIC_KEY", raising=False)
    monkeypatch.setattr(models, "MODEL_OVERRIDE", lambda name: model)
    return SimpleNamespace(home=home, vault=vault, model=model, tmp=tmp_path)


def invoke(*args: str, input: str | None = None):
    return runner.invoke(app, list(args), input=input)


def seed_old(env):
    (env.vault / "wiki/concepts").mkdir(parents=True, exist_ok=True)
    (env.vault / "wiki/concepts/old.md").write_text("# Old\n", encoding="utf-8")
    Vault(env.vault).commit("seed old")


def test_init_creates_vault(tmp_path, monkeypatch):
    monkeypatch.setenv("FATHOM_HOME", str(tmp_path / "home"))
    v = tmp_path / "v"
    r = invoke("init", "--vault", str(v))
    assert r.exit_code == 0, r.output
    assert (v / "AGENTS.md").exists()
    assert str(v) in (tmp_path / "home" / "config.yaml").read_text()


def test_approvals_explain_default_ask(env):
    r = invoke("approvals", "explain", "mystery_tool")
    assert r.exit_code == 0
    assert "ask" in r.stdout and "default" in r.stdout


def test_approvals_list_shows_default_and_indexes(env):
    r = invoke("approvals", "list")
    assert r.exit_code == 0
    assert "default" in r.stdout and "1" in r.stdout and "delete" in r.stdout


def test_approvals_set_then_explain(env):
    r = invoke("approvals", "set", "send_email", "deny", "--source", "mcp:mail")
    assert r.exit_code == 0, r.output
    r = invoke("approvals", "explain", "send_email", "--source", "mcp:mail")
    assert "deny" in r.stdout


def test_approvals_explain_args_normalised(env):
    r = invoke(
        "approvals",
        "explain",
        "write_file",
        "--args",
        json.dumps({"file_path": "/vault/raw/../raw//x.md"}),
    )
    assert r.exit_code == 0
    assert "deny" in r.stdout and "locked" in r.stdout


def test_approvals_bad_decision_clean_error(env):
    r = invoke("approvals", "set", "x", "maybe", "--source", "builtin")
    assert r.exit_code == 1 and "Traceback" not in r.output


def test_config_check_exit_code(env):
    (env.home / "config.yaml").write_text("vault: [\n", encoding="utf-8")
    r = invoke("config", "check")
    assert r.exit_code == 1
    assert "config.yaml:" in r.stdout


def test_config_check_ok(env):
    r = invoke("config", "check")
    assert r.exit_code == 0


def test_secret_never_printed(env):
    r = invoke("secret", "set", "K", input="zzz\n")
    assert r.exit_code == 0 and "zzz" not in r.output
    r = invoke("config", "show")
    assert r.exit_code == 0
    assert "zzz" not in r.stdout and "K: set" in r.stdout
    assert "ANTHROPIC_KEY: not set" in r.stdout
    assert (env.home / ".env").stat().st_mode & 0o777 == 0o600


def test_new_agent_then_list(env):
    d = env.tmp / "myagents"
    r = invoke("new-agent", "foo", "--dir", str(d))
    assert r.exit_code == 0, r.output
    (env.home / "config.yaml").write_text(
        (env.home / "config.yaml")
        .read_text()
        .replace("agents_dirs: []", f"agents_dirs: [{d}]"),
        encoding="utf-8",
    )
    r = invoke("agents", "list")
    assert r.exit_code == 0
    assert "foo" in r.stdout and "librarian" in r.stdout


def test_agents_list_shows_broken_agent(env):
    bad = env.home / "agents" / "broken"
    bad.mkdir(parents=True)
    (bad / "agent.yaml").write_text("name: [oops\n", encoding="utf-8")
    ok = env.home / "agents" / "fine"
    ok.mkdir()
    (ok / "agent.yaml").write_text(
        "name: fine\ndescription: d\ntools: [nonexistent_tool]\n", encoding="utf-8"
    )
    (ok / "prompt.md").write_text("p", encoding="utf-8")
    (env.home / "config.yaml").write_text(
        (env.home / "config.yaml")
        .read_text()
        .replace("agents_dirs: []", f"agents_dirs: [{env.home / 'agents'}]"),
        encoding="utf-8",
    )
    r = invoke("agents", "list")
    assert r.exit_code == 0, r.output
    assert "✗ broken:" in r.stdout
    assert "✗ fine:" in r.stdout and "nonexistent_tool" in r.stdout


def test_new_agent_default_dir_and_duplicate(env):
    assert invoke("new-agent", "bar").exit_code == 0
    assert (env.home / "agents" / "bar" / "agent.yaml").exists()
    r = invoke("new-agent", "bar")
    assert r.exit_code == 1 and "Traceback" not in r.output


def test_chat_approval_prompt(env):
    seed_old(env)
    env.model.script.extend(
        [
            call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1"),
            AIMessage("deleted old"),
        ]
    )
    r = invoke("chat", input="delete old page\na\n/exit\n")
    assert r.exit_code == 0, r.output
    assert "Approval needed" in r.stdout
    assert "[a]pprove" in r.stdout
    assert "deleted old" in r.stdout
    assert "thread" in r.stdout.lower()
    assert not (env.vault / "wiki/concepts/old.md").exists()


def test_chat_reject(env):
    seed_old(env)
    env.model.script.extend(
        [
            call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1"),
            AIMessage("ok, kept"),
        ]
    )
    r = invoke("chat", input="delete old page\nr\n/exit\n")
    assert r.exit_code == 0, r.output
    assert (env.vault / "wiki/concepts/old.md").exists()


def test_chat_always_allow_persists(env):
    seed_old(env)
    env.model.script.extend(
        [
            call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1"),
            AIMessage("gone"),
        ]
    )
    r = invoke("chat", input="delete old page\nA\n/exit\n")
    assert r.exit_code == 0, r.output
    assert "delete" in (env.home / "approvals.yaml").read_text()
    assert not (env.vault / "wiki/concepts/old.md").exists()


def test_chat_edit_args(env):
    seed_old(env)
    (env.vault / "wiki/concepts/other.md").write_text("# O\n", encoding="utf-8")
    Vault(env.vault).commit("seed other")
    env.model.script.extend(
        [
            call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1"),
            AIMessage("done"),
        ]
    )
    new = json.dumps({"file_path": "/vault/wiki/concepts/other.md"})
    r = invoke("chat", input=f"delete\ne\n{new}\n/exit\n")
    assert r.exit_code == 0, r.output
    assert (env.vault / "wiki/concepts/old.md").exists()
    assert not (env.vault / "wiki/concepts/other.md").exists()


def test_ask_answers_question_interrupt(env):
    env.model.script.extend(
        [
            call("ask_user", {"questions": ["Is Atlas a project?", "Owner?"]}, "q1"),
            AIMessage("thanks"),
        ]
    )
    r = invoke("ask", "what is atlas", input="yes\n\n")
    assert r.exit_code == 0, r.output
    assert "Is Atlas a project?" in r.stdout
    assert "thanks" in r.stdout


def test_ingest_sends_virtual_path(env):
    src = env.tmp / "note.md"
    src.write_text("# Note\n", encoding="utf-8")
    env.model.script.append(AIMessage("Ingested."))
    r = invoke("ingest", str(src))
    assert r.exit_code == 0, r.output
    assert (env.vault / "raw" / "docs" / "note.md").exists()
    assert "Ingested." in r.stdout


def test_lint_prints_reply(env):
    env.model.script.append(AIMessage("all clean"))
    r = invoke("lint")
    assert r.exit_code == 0 and "all clean" in r.stdout


def test_agents_test(env):
    env.model.script.append(AIMessage("librarian says hi"))
    r = invoke("agents", "test", "librarian", "say hi")
    assert r.exit_code == 0 and "librarian says hi" in r.stdout


def test_non_git_vault_clean_error(env):
    import shutil

    shutil.rmtree(env.vault / ".git")
    r = invoke("ask", "hi")
    assert r.exit_code == 1
    assert "Traceback" not in r.output


def test_broken_config_clean_error(env):
    (env.home / "config.yaml").write_text("vault: [\n", encoding="utf-8")
    r = invoke("ask", "hi")
    assert r.exit_code == 1
    assert "Traceback" not in r.output
    assert "config.yaml" in r.output


def test_approvals_set_replaces_default_rule_then_explain(env):
    args0 = json.dumps({"file_path": "/vault/wiki/concepts/x.md"})
    assert (
        "decision: ask"
        in invoke("approvals", "explain", "delete", "--args", args0).stdout
    )
    r = invoke("approvals", "set", "delete", "allow", "--source", "builtin")
    assert r.exit_code == 0, r.output
    args = json.dumps({"file_path": "/vault/wiki/concepts/x.md"})
    r = invoke("approvals", "explain", "delete", "--args", args)
    assert "decision: allow" in r.stdout


def test_approvals_set_requires_source(env):
    r = invoke("approvals", "set", "delete", "allow")
    assert r.exit_code == 1 and "Traceback" not in r.output
    assert "--source is required" in r.output and "mcp:<server>" in r.output


# ---- final review I3: provider auth / connection errors are one clean line ----


def _provider_error(kind: str) -> Exception:
    import anthropic
    import httpx

    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    if kind == "auth":
        resp = httpx.Response(401, request=req)
        return anthropic.AuthenticationError(
            "invalid x-api-key", response=resp, body=None
        )
    return anthropic.APIConnectionError(request=req)


@pytest.mark.parametrize("kind", ["auth", "conn"])
@pytest.mark.parametrize("cmd", [("ask", "hi"), ("lint",)])
def test_provider_errors_clean_line(env, monkeypatch, kind, cmd):
    class Failing(ScriptedChatModel):
        def _generate(self, *a, **k):  # type: ignore[override]
            raise _provider_error(kind)

    monkeypatch.setattr(models, "MODEL_OVERRIDE", lambda name: Failing())
    (env.home / ".env").write_text("ANTHROPIC_KEY=sk-secret-value\n")
    r = invoke(*cmd)
    assert r.exit_code == 1
    assert "Traceback" not in r.output and "sk-secret-value" not in r.output
    errors = [ln for ln in r.output.splitlines() if ln.startswith("error:")]
    assert len(errors) == 1
    if kind == "auth":
        assert "authentication failed" in errors[0]
        # the key the profile names, not a provider's usual one
        assert "fathom secret set ANTHROPIC_KEY," in errors[0]
        assert "fathom setup" in errors[0]
    else:
        assert "cannot reach the model provider" in errors[0]


def test_config_show_of_a_new_home_asks_for_no_key(tmp_path, monkeypatch):
    monkeypatch.setenv("FATHOM_HOME", str(tmp_path / "home"))
    r = invoke("config", "show")
    assert r.exit_code == 0
    assert "ANTHROPIC" not in r.stdout and "not set" not in r.stdout


# ---- final review minors ----


def test_approvals_set_delete_allow_no_false_shadow_note(env):
    """M1: locked raw rules (and when-rules) must not produce a shadow note."""
    r = invoke("approvals", "set", "delete", "allow", "--source", "builtin")
    assert r.exit_code == 0, r.output
    assert "note:" not in r.output and "takes precedence" not in r.output


def test_approvals_set_real_shadow_still_noted(env):
    path = env.home / "approvals.yaml"
    invoke("approvals", "list")  # creates the default file
    path.write_text(
        path.read_text()
        + "  - {agent: orchestrator, source: builtin, tool: delete, decision: deny}\n"
    )
    r = invoke("approvals", "set", "delete", "allow", "--source", "builtin")
    assert r.exit_code == 0, r.output
    assert "still takes precedence" in r.output


def test_default_agents_dir_new_agent_then_list(tmp_path, monkeypatch):
    """M2: default config's agents_dirs: [agents] resolves against Fathom home."""
    monkeypatch.setenv("FATHOM_HOME", str(tmp_path / "home"))
    assert invoke("new-agent", "zeta").exit_code == 0
    r = invoke("agents", "list")
    assert r.exit_code == 0, r.output
    assert "zeta" in r.stdout and "librarian" in r.stdout


def test_one_shot_abort_prints_thread_id(env):
    """M5: a one-shot turn that stops at an unanswered approval names its thread."""
    import re

    seed_old(env)
    env.model.script.extend(
        [
            call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1"),
            AIMessage("deleted old"),
        ]
    )
    r = invoke("ask", "delete old page", input="")
    assert r.exit_code != 0
    m = re.search(r"fathom chat --thread ([0-9a-f-]+)", r.output)
    assert m, r.output
    r2 = invoke("chat", "--thread", m.group(1), input="a\n/exit\n")
    assert r2.exit_code == 0, r2.output
    assert "Approval needed" in r2.stdout and "deleted old" in r2.stdout
    assert not (env.vault / "wiki/concepts/old.md").exists()


def test_provider_error_one_shot_prints_thread_id(env, monkeypatch):
    class Failing(ScriptedChatModel):
        def _generate(self, *a, **k):  # type: ignore[override]
            raise _provider_error("conn")

    monkeypatch.setattr(models, "MODEL_OVERRIDE", lambda name: Failing())
    r = invoke("ask", "hi")
    assert r.exit_code == 1 and "fathom chat --thread" in r.output


def test_fathom_home_created_private(tmp_path, monkeypatch):
    """M11: a Fathom home created by fathom is 0700."""
    home = tmp_path / "newhome"
    monkeypatch.setenv("FATHOM_HOME", str(home))
    r = invoke("init", "--vault", str(tmp_path / "v"))
    assert r.exit_code == 0, r.output
    assert home.stat().st_mode & 0o777 == 0o700
    home2 = tmp_path / "home2"
    monkeypatch.setenv("FATHOM_HOME", str(home2))
    assert invoke("approvals", "list").exit_code == 0
    assert home2.stat().st_mode & 0o777 == 0o700
    home3 = tmp_path / "home3"
    monkeypatch.setenv("FATHOM_HOME", str(home3))
    assert invoke("secret", "set", "K", input="v\n").exit_code == 0
    assert home3.stat().st_mode & 0o777 == 0o700


# -- fathom search / reindex (Task 5) -------------------------------------------


@pytest.fixture
def pages(env):
    for rel, text in {
        "wiki/funding.md": "---\ntype: decision\ntitle: Funding\n---\n# Funding\n\nBudget cut for Atlas.\n",
        "wiki/hiring.md": "---\ntype: page\ntitle: Hiring\n---\n# Hiring\n\nHeadcount plan.\n",
    }.items():
        p = env.vault / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return env


def test_cli_search_and_reindex_offline(pages):
    r = invoke("reindex")
    assert r.exit_code == 0, r.output
    assert "indexed " in r.output
    assert "embedded" in r.output
    r = invoke("search", "budget cut")
    assert r.exit_code == 0, r.output
    assert "[[funding]]" in r.output
    assert "keyword search" not in r.output
    r = invoke("reindex", "--full")
    assert r.exit_code == 0, r.output
    assert "(full rebuild)" in r.output
    r = invoke("search", "budget", "--type", "page")
    assert "[[funding]]" not in r.output


def test_cli_search_without_embedding_profile_falls_back(pages):
    (pages.home / "config.yaml").write_text(
        (pages.home / "config.yaml").read_text()
        + "search:\n  embedding_profile: null\n"
    )
    r = invoke("search", "budget")
    assert r.exit_code == 0, r.output
    assert "keyword search" in r.output
    assert "[[funding]]" in r.output
    r = invoke("reindex")
    assert r.exit_code == 1
    assert "no embedding model" in r.output + (r.stderr if r.stderr_bytes else "")


# -- fathom graph (Task 6) --------------------------------------------------------


def test_cli_graph_builds_commits_and_prints_initiative(env):
    for rel, text in {
        "wiki/initiatives/atlas.md": "---\ntype: initiative\ntitle: Atlas\n---\n# Atlas\n",
        "wiki/kickoff.md": "---\ntype: meeting\ntitle: Kickoff\ninitiatives: ['[[Atlas]]']\n---\n",
    }.items():
        p = env.vault / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    r = invoke("graph", "--focus", "atlas")
    assert r.exit_code == 0, r.output
    assert "graph LR" in r.output and "|initiatives|" in r.output
    assert (env.vault / "graph/graph.json").is_file()
    log = Vault(env.vault)._run("log", "--format=%s", "-3")
    assert "fathom: graph" in log and "owner edits" in log
    assert (
        "<!-- graph:start -->" in (env.vault / "wiki/initiatives/atlas.md").read_text()
    )
    r = invoke("graph")
    assert r.exit_code == 0
    assert Vault(env.vault)._run("log", "--format=%s", "-1") == "fathom: graph"


def test_cli_graph_unknown_focus_errors(env):
    r = invoke("graph", "--focus", "nope")
    assert r.exit_code == 1
    assert "nope" in r.output


def test_cli_graph_focus_accepts_title(env):
    for rel, text in {
        "wiki/initiatives/cloud-migration.md": (
            "---\ntype: initiative\ntitle: Cloud migration\n---\n# Cloud migration\n"
        ),
        "wiki/platforms/billing.md": "---\ntype: platform\ntitle: Billing Core\n---\n",
    }.items():
        p = env.vault / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    r = invoke("graph", "--focus", "Cloud migration")
    assert r.exit_code == 0, r.output
    assert 'n0["Cloud migration"]' in r.output
    r = invoke("graph", "--focus", "billing core")
    assert r.exit_code == 0, r.output
    assert '["Billing Core"]' in r.output


def test_cli_search_platform_flag(env):
    for rel, fm in {
        "wiki/a.md": "platforms: ['[[Billing]]']\n",
        "wiki/b.md": "",
    }.items():
        p = env.vault / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"---\ntype: page\n{fm}---\n# T\n\nxylophone\n", encoding="utf-8")
    r = invoke("search", "xylophone", "--platform", "billing")
    assert r.exit_code == 0, r.output
    assert "[[a]]" in r.output and "[[b]]" not in r.output
    r = invoke("search", "xylophone", "--initiative", "nope")
    assert "No results." in r.output


def test_config_show_marks_vault_from_env(tmp_path, monkeypatch):
    monkeypatch.setenv("FATHOM_HOME", str(tmp_path))
    monkeypatch.setenv("FATHOM_VAULT", "/vault")
    out = CliRunner().invoke(app, ["config", "show"]).output
    assert "vault: /vault  (from FATHOM_VAULT)" in out


# ---- plan 1C: MCP servers and the every-tool view ----

MCP_SERVERS = __import__("pathlib").Path(__file__).parent / "mcp_servers"


def _mcp_server(script: str, *args: str, **env: str) -> dict:
    import sys

    return {
        "command": sys.executable,
        "args": [str(MCP_SERVERS / script), *args],
        "env": env,
    }


def _write_mcp(env, **servers) -> None:
    (env.home / "mcp.json").write_text(json.dumps({"mcpServers": servers}))


def test_mcp_servers_test_lists_tools_and_decisions(env, monkeypatch):
    monkeypatch.setenv("FAKE_TOKEN", "tok-very-secret-123")
    _write_mcp(
        env,
        mail=_mcp_server("fake_mail.py", "${FAKE_TOKEN}", TOKEN="${FAKE_TOKEN}"),
        calendar=_mcp_server("fake_calendar.py"),
    )
    r = invoke("mcp-servers", "test")
    assert r.exit_code == 0, r.output
    out = r.stdout
    assert "✓ mail (8 tools)" in out and "✓ calendar (" in out
    # Nothing is set yet: every tool asks, but a deny rule still blocks.
    assert "send_message  ask  (mcp:mail send_message has no setting yet" in out
    assert "search_messages  ask" in out
    assert "trash_message  deny" in out
    assert "create_event  ask" in out
    assert "tok-very-secret-123" not in r.output and "FAKE_TOKEN" not in r.output
    r = invoke("mcp-servers", "test", "calendar")
    assert "calendar" in r.stdout and "mail" not in r.stdout
    # The test recorded what each server offers; set a tool and list again.
    r = invoke("mcp-servers", "tools", "mail")
    assert r.exit_code == 0, r.output
    assert "  search_messages  not set (asks)" in r.stdout
    r = invoke("mcp-servers", "set", "mail", "allow", "search_messages", "get_message")
    assert r.exit_code == 0, r.output
    assert "mcp:mail search_messages -> allow" in r.stdout
    r = invoke("mcp-servers", "tools", "mail")
    assert "  search_messages  allow" in r.stdout
    r = invoke("mcp-servers", "test", "mail")
    assert "search_messages  allow  (tool setting: mcp:mail search_messages" in r.stdout
    r = invoke("mcp-servers", "set", "mail", "unset", "search_messages")
    assert r.exit_code == 0
    r = invoke("mcp-servers", "set", "mail", "allow", "no_such_tool")
    assert r.exit_code == 1 and "not offered by mcp:mail" in r.output
    r = invoke("mcp-servers", "set", "mail", "maybe", "get_message")
    assert r.exit_code == 1 and "allow, ask, deny, unset" in r.output
    r = invoke("approvals", "explain", "get_message", "--source", "mcp:mail")
    assert "decision: allow" in r.stdout and "rule: tool setting: allow" in r.stdout


def test_mcp_servers_tools_before_any_listing(env):
    r = invoke("mcp-servers", "tools")
    assert r.exit_code == 0 and "no MCP tools recorded yet" in r.stdout
    r = invoke("mcp-servers", "tools", "mail")
    assert r.exit_code == 1 and "no tools recorded for MCP server 'mail'" in r.output


def test_mcp_servers_test_failed_server_one_line(env, monkeypatch):
    monkeypatch.setenv("FAKE_TOKEN", "tok-very-secret-123")
    _write_mcp(
        env,
        broken=_mcp_server("broken.py", "${FAKE_TOKEN}", TOKEN="${FAKE_TOKEN}"),
        unset=_mcp_server("fake_mail.py", TOKEN="${FATHOM_TEST_UNSET_Y}"),
        mail=_mcp_server("fake_mail.py"),
    )
    r = invoke("mcp-servers", "test")
    assert r.exit_code == 1
    lines = r.stdout.splitlines()
    assert any(line.startswith("✗ broken: ") for line in lines)
    assert any(
        line.startswith("✗ unset: ") and "FATHOM_TEST_UNSET_Y" in line for line in lines
    )
    assert "✓ mail (8 tools)" in r.stdout
    assert "tok-very-secret-123" not in r.output


def test_mcp_servers_test_unknown_name(env):
    _write_mcp(env)
    r = invoke("mcp-servers", "test", "nope")
    assert r.exit_code == 1 and "'nope' is not configured" in r.output
    r = invoke("mcp-servers", "test")
    assert r.exit_code == 0 and "no MCP servers configured" in r.stdout


def _custom_agent(env, name: str, tools: list[str], tools_py: str | None = None):
    d = env.home / "agents" / name
    d.mkdir(parents=True)
    (d / "agent.yaml").write_text(
        f"name: {name}\ndescription: d\ntools: {json.dumps(tools)}\n"
    )
    (d / "prompt.md").write_text("p")
    if tools_py:
        (d / "tools.py").write_text(tools_py)
    cfg = env.home / "config.yaml"
    cfg.write_text(cfg.read_text().replace("agents_dirs: []", "agents_dirs: [agents]"))


def test_approvals_tools_shows_every_source(env):
    _write_mcp(env, mail=_mcp_server("fake_mail.py"))
    _custom_agent(
        env,
        "inbox",
        ["mcp:mail/search_*|send_*", "tools.py"],
        "from langchain_core.tools import tool\n"
        "@tool\ndef shout() -> str:\n    '''doc'''\n    return 'x'\n"
        "TOOLS = [shout]\n",
    )
    r = invoke("approvals", "tools")
    assert r.exit_code == 0, r.output
    out = r.stdout
    sections = [line for line in out.splitlines() if not line.startswith(" ")]
    assert sections[:3] == ["builtin", "custom", "mcp:mail"]
    assert "  search_wiki  allow" in out
    assert "  shout  ask  (default)  [inbox]" in out
    assert "  send_message  ask  (tool setting: not set)" in out and "[inbox]" in out
    fwd = [ln for ln in out.splitlines() if "forward_message" in ln]
    assert fwd
    assert all(ln.endswith("[inbox-calendar]") for ln in fwd)  # not bound by inbox
    # inbox lacks `files`: its write tools are blocked whatever the policy says
    assert "  write_file  deny  (not permitted for inbox: add 'files')  [inbox]" in out
    assert "  task  allow" in out and "[orchestrator]" in out
    r = invoke("approvals", "tools", "--agent", "inbox")
    assert r.exit_code == 0, r.output
    assert "[" not in r.stdout and "send_message  ask" in r.stdout
    assert "task  allow" not in r.stdout
    r = invoke("approvals", "tools", "--agent", "nobody")
    assert r.exit_code == 1 and "unknown agent 'nobody'" in r.output


def test_approvals_tools_reports_failed_server(env):
    _write_mcp(env, broken=_mcp_server("broken.py"))
    _custom_agent(env, "inbox", ["mcp:broken?"])
    r = invoke("approvals", "tools")
    assert r.exit_code == 0, r.output
    assert any(
        line.startswith("✗ mcp.json: MCP server 'broken' failed: ")
        for line in r.stdout.splitlines()
    )


def test_agents_list_names_failed_mcp_server(env):
    _write_mcp(env, broken=_mcp_server("broken.py"))
    _custom_agent(env, "inbox", ["mcp:broken"])
    r = invoke("agents", "list")
    assert r.exit_code == 0, r.output
    assert "inbox: agent 'inbox': MCP server 'broken' failed: " in r.stdout
    assert r.stdout.count("MCP server 'broken' failed") == 1  # shown once

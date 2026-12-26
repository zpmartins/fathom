"""Making agents easy (F-022): plain-words drafts, templates, create, import,
export, duplicate, chat drafts; core, web and CLI. Offline: the model is a
scripted fake and no MCP server starts."""

from __future__ import annotations

import io
import json
import zipfile

import pytest
import yaml
from fakes import ScriptedChatModel
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import agent_files, agent_kit, models
from fathom.core.config import load_config
from fathom.core.factory import agent_search_path
from fathom.core.policy import load_policy
from fathom.core.policy_edit import _path as approvals_path
from fathom.core.registry import discover_agents
from fathom.core.routines import discover_routines
from fathom.core.settings import SettingsError, list_agents
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault
from fathom.web.app import create_app

TOKEN = "test-token-123456"
runner = CliRunner()


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    vault = tmp_path / "vault"
    home.mkdir()
    (home / "config.yaml").write_text(
        f"vault: {vault}\n"
        "models:\n  main: {provider: anthropic, model: x}\n"
        "  small: {provider: anthropic, model: y}\n"
        "orchestrator:\n  model: main\n  agents_dirs: [agents]\n",
        encoding="utf-8",
    )
    Vault(vault).init()
    model = ScriptedChatModel()
    monkeypatch.setenv("FATHOM_HOME", str(home))
    monkeypatch.setattr(models, "MODEL_OVERRIDE", lambda name: model)
    from types import SimpleNamespace

    return SimpleNamespace(home=home, vault=vault, model=model, tmp=tmp_path)


def loaded(env) -> dict:
    cfg = load_config(env.home)
    return {a.name: a for a in discover_agents(agent_search_path(cfg, env.home)).agents}


def rules_for(env, agent: str) -> list[tuple]:
    approvals_path(env.home)
    return [
        (r.tool, r.source, r.decision)
        for r in load_policy(env.home / "approvals.yaml").rules
        if r.agent == agent
    ]


# -- schedules in words --------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "cron"),
    [
        ("every Friday at 4pm write notes", "0 16 * * 5"),
        ("each morning check mail", "0 8 * * *"),
        ("weekdays at 8:30 list to-dos", "30 8 * * 1-5"),
        ("on Monday and Thursday at 10 review", "0 10 * * 1,4"),
        ("Fridays at 9am", "0 9 * * 5"),
        ("daily at 18:15", "15 18 * * *"),
        ("weekly status", "0 9 * * 1"),
        ("monthly report", "0 9 1 * *"),
        ("every hour check the build", "0 * * * *"),
        ("every month at 7am", "0 7 1 * *"),
        ("at 12am every day", "0 0 * * *"),
    ],
)
def test_schedule_from_words(text, cron):
    assert agent_kit.schedule_from_words(text)[0] == cron


def test_schedule_from_words_leaves_other_text_and_ignores_month_names():
    cron, rest = agent_kit.schedule_from_words(
        "Every Friday at 4pm, write release notes"
    )
    assert cron == "0 16 * * 5" and rest == "write release notes"
    assert agent_kit.schedule_from_words("answer questions about Atlas") == (
        None,
        "answer questions about Atlas",
    )
    # "every month" is not Monday
    assert agent_kit.schedule_from_words("every month")[0] == "0 9 1 * *"
    assert agent_kit.describe_schedule("0 16 * * 5") == "every Friday at 16:00"
    assert agent_kit.describe_schedule("30 8 * * 1-5") == "weekdays at 08:30"


# -- drafting -------------------------------------------------------------------------


def test_draft_from_words_reads_tools_services_schedule_and_rules(env):
    d = agent_kit.draft_from_words(
        env.home, "Every Friday at 4pm, write release notes from merged tickets"
    )
    assert d["name"] == "release-notes"
    assert {"search", "files", "graph"} <= set(d["tools"])
    # no issues server here: optional until one is added, with a note
    assert "mcp:issues?" in d["tools"]
    assert any("MCP servers" in n for n in d["notes"])
    assert (
        d["schedule"] == "0 16 * * 5" and d["schedule_text"] == "every Friday at 16:00"
    )
    assert (
        d["task"]
        == "Use the release-notes agent: write release notes from merged tickets."
    )
    assert d["approvals"] == [
        {
            "tool": agent_kit._READ_TOOLS,
            "agent": "release-notes",
            "decision": "allow",
            "source": "mcp:issues",
            "why": "Let it read issues without asking each time.",
        }
    ]
    assert "You are the release-notes agent" in d["prompt"]
    assert "## Report" in d["prompt"] and "Change any page" not in d["prompt"]


def test_draft_read_only_drops_files_and_denies_writes(env):
    (env.home / "mcp.json").write_text(
        json.dumps({"mcpServers": {"mail": {"command": "x"}}}), encoding="utf-8"
    )
    d = agent_kit.draft_from_words(
        env.home,
        "An agent that watches my inbox and drafts replies, never send anything",
    )
    assert (
        "files" not in d["tools"]
        and "mcp:mail" in d["tools"]
        and "drafts" in d["tools"]
    )
    assert ("deny", "mcp:mail") in {
        (r["decision"], r["source"]) for r in d["approvals"]
    }
    assert d["description"].startswith("Watches my inbox")
    assert "Change any page" in d["prompt"]
    assert d["schedule"] is None


def test_draft_name_never_clashes(env):
    d = agent_kit.draft_from_words(env.home, "librarian")
    assert d["name"] == "librarian-2"
    assert agent_kit.free_name(env.home, "Orchestrator") == "orchestrator-2"
    assert agent_kit.free_name(env.home, "9 lives!") == "agent-9-lives"


def test_from_template(env):
    d = agent_kit.clean_draft(
        env.home, agent_kit.from_template("reporter", "", "the team")
    )
    assert d["name"] == "team" and d["schedule"] == "0 16 * * 5"
    assert (
        d["description"] == "The team."
        and "regular report about the team" in d["prompt"]
    )
    blank = agent_kit.from_template("blank", "x-1")
    assert blank["prompt"] == "" and blank["tools"] == []
    with pytest.raises(ValueError, match="unknown template"):
        agent_kit.from_template("nope")
    assert [t["id"] for t in agent_kit.templates()][-1] == "blank"


def test_clean_draft_fixes_what_it_can(env):
    d = agent_kit.clean_draft(
        env.home,
        {
            "name": "Bad Name",
            "description": "  Does   things. ",
            "tools": [
                "search",
                "tools.py",
                "nope",
                "system:ghost",
                "mcp:tracker",
                "search",
            ],
            "model": "missing",
            "schedule": "every friday",
            "approvals": [
                {"tool": "*", "decision": "allow"},
                {"tool": "x", "decision": "maybe"},
                {
                    "tool": "*get*",
                    "source": "mcp:tracker",
                    "decision": "allow",
                    "agent": "other",
                },
                {"tool": "y", "source": "elsewhere", "decision": "ask"},
                "junk",
            ],
        },
    )
    assert d["name"] == "bad-name" and d["description"] == "Does things."
    assert d["tools"] == ["search", "mcp:tracker?"]
    assert d["model"] is None and d["schedule"] is None and d["task"] == ""
    # the rule names this agent, whatever the draft said
    assert d["approvals"] == [
        {
            "tool": "*get*",
            "agent": "bad-name",
            "decision": "allow",
            "source": "mcp:tracker",
        }
    ]
    text = " ".join(d["notes"])
    for bit in (
        "tools.py",
        "'nope'",
        "system:ghost",
        "'missing'",
        "every friday",
        "every tool",
    ):
        assert bit in text
    with pytest.raises(ValueError, match="description"):
        agent_kit.clean_draft(env.home, {"name": "x", "description": " "})


def test_rename_updates_prompt_and_task(env):
    d = agent_kit.draft_from_words(env.home, "every day at 9 summarise to-dos")
    out = agent_kit.renamed(d, d["name"], "daily-todos")
    assert "the daily-todos agent" in out["prompt"] and out["task"].startswith(
        "Use the daily-todos agent"
    )


# -- the model's draft -------------------------------------------------------------------


def test_draft_with_model_is_checked_like_any_draft(env):
    env.model.script.append(
        AIMessage(
            "Here it is:\n```json\n"
            + json.dumps(
                {
                    "name": "ticket-scribe",
                    "description": "Writes release notes from tickets.",
                    "tools": ["files", "search", "tools.py", "mcp:issues"],
                    "prompt": "You are the ticket-scribe agent.",
                    "schedule": "0 16 * * 5",
                    "task": "Use the ticket-scribe agent: write the notes.",
                    "approvals": [
                        {"tool": "*", "decision": "allow"},
                        {
                            "tool": "*get*",
                            "source": "mcp:issues",
                            "decision": "allow",
                        },
                    ],
                    "notes": ["Assumed Friday."],
                }
            )
            + "\n```"
        )
    )
    d = agent_kit.draft_with_model(env.home, "release notes from tickets on fridays")
    assert d["origin"] == "ai" and d["name"] == "ticket-scribe"
    assert d["tools"] == ["files", "search", "mcp:issues?"]
    assert [r["tool"] for r in d["approvals"]] == ["*get*"]
    assert "Assumed Friday." in d["notes"] and any("tools.py" in n for n in d["notes"])


def test_draft_with_model_falls_back_to_the_quick_draft(env):
    env.model.script.append(AIMessage("I would rather not."))
    d = agent_kit.draft_with_model(env.home, "summarise my meetings")
    assert d["origin"] == "words" and "could not draft it" in d["notes"][0]


# -- creating ---------------------------------------------------------------------------


def test_create_from_draft_writes_agent_routine_and_rules(env):
    d = agent_kit.draft_from_words(
        env.home, "Every Friday at 4pm, write release notes from merged tickets"
    )
    out = agent_kit.create_from_draft(env.home, d)
    assert out["agent"]["name"] == "release-notes"
    assert out["routine"] == "release-notes" and out["rules"] == 1
    spec = loaded(env)["release-notes"]
    assert "mcp:issues?" in spec.tools and spec.prompt.startswith(
        "You are the release-notes"
    )
    routine = discover_routines(env.home)["release-notes"]
    assert routine.prompt == d["task"]
    assert load_config(env.home).routines["release-notes"].schedule == "0 16 * * 5"
    assert rules_for(env, "release-notes") == [
        (agent_kit._READ_TOOLS, "mcp:issues", "allow")
    ]
    # a schedule the owner typed wrong is an error, not dropped
    bad = {**d, "name": "other-notes", "schedule": "every friday"}
    with pytest.raises(SettingsError, match="cron"):
        agent_kit.create_from_draft(env.home, bad)
    # the name is taken now
    with pytest.raises(SettingsError, match="already exists"):
        agent_kit.create_from_draft(env.home, d)


def test_create_rolls_back_the_agent_when_the_routine_fails(env, monkeypatch):
    from fathom.core import settings as st

    def boom(*a, **k):
        raise st.SettingsError("disk full")

    monkeypatch.setattr(st, "save_routine", boom)
    d = agent_kit.draft_from_words(env.home, "every day at 9 summarise to-dos")
    with pytest.raises(SettingsError, match="disk full"):
        agent_kit.create_from_draft(env.home, d)
    assert d["name"] not in {a["name"] for a in list_agents(env.home)["agents"]}


# -- chat drafts --------------------------------------------------------------------------


def test_draft_agent_tool_saves_a_draft_and_creates_nothing(env):
    tools = make_core_tools(Vault(env.vault), home=env.home)
    out = tools["draft_agent"].invoke(
        {"request": "weekly summary of initiative status", "name": "weekly-status"}
    )
    assert "Nothing is created yet" in out and "weekly-status" in out
    [d] = agent_kit.list_drafts(env.home)
    assert "the weekly-status agent" in d["prompt"]
    assert d["origin"] == "chat" and d["schedule"] == "0 9 * * 1"
    assert "weekly-status" not in {a["name"] for a in list_agents(env.home)["agents"]}
    assert (
        oct((env.home / "agent-drafts" / f"{d['id']}.json").stat().st_mode & 0o777)
        == "0o600"
    )
    assert agent_kit.get_draft(env.home, d["id"])["name"] == "weekly-status"
    assert agent_kit.get_draft(env.home, "../x") is None
    assert (
        agent_kit.discard_draft(env.home, d["id"])
        and agent_kit.list_drafts(env.home) == []
    )
    assert tools["draft_agent"].invoke({"request": "  "}).startswith("Error:")


def test_default_policy_allows_draft_agent(env):
    from fathom.core.policy import ToolCall

    approvals_path(env.home)
    policy = load_policy(env.home / "approvals.yaml")
    call = ToolCall(name="draft_agent", source="builtin", agent="orchestrator", args={})
    assert policy.decide(call).decision == "allow"


# -- export, import, duplicate --------------------------------------------------------------


def make_custom(env, name="scribe", tools=("search",), extra: dict | None = None):
    agent_kit.create_from_draft(
        env.home,
        {
            "name": name,
            "description": "Writes things.",
            "tools": list(tools),
            "prompt": f"You are the {name} agent.\n\nLine two.\n",
            "approvals": [{"tool": "*get*", "source": "mcp:mail", "decision": "allow"}],
        },
    )
    folder = env.home / "agents" / name
    for rel, text in (extra or {}).items():
        (folder / rel).write_text(text, encoding="utf-8")
    return folder


def test_export_one_file_and_import_it_under_a_new_name(env):
    make_custom(env)
    filename, data = agent_files.export_agent(env.home, "scribe")
    assert filename == "scribe.agent.yaml"
    doc = yaml.safe_load(data)
    assert doc["fathom_agent"] == 1 and doc["prompt"].startswith(
        "You are the scribe agent."
    )
    assert doc["approvals"] == [
        {"tool": "*get*", "source": "mcp:mail", "agent": "scribe", "decision": "allow"}
    ]
    [bundle] = agent_files.read_any(data, filename)
    info = agent_files.check(env.home, bundle)
    assert info["conflict"] == "custom"
    with pytest.raises(SettingsError, match="replace"):
        agent_files.install(env.home, bundle)
    out = agent_files.install(env.home, bundle, name="scribe-2", with_approvals=True)
    assert out["rules"] == 1 and loaded(env)["scribe-2"].description == "Writes things."
    assert rules_for(env, "scribe-2") == [("*get*", "mcp:mail", "allow")]
    # replace keeps one folder
    agent_files.install(env.home, bundle, replace=True)
    assert sorted(p.name for p in (env.home / "agents").iterdir()) == [
        "scribe",
        "scribe-2",
    ]


def test_export_zip_with_code_and_import_needs_allow_code(env):
    make_custom(env, tools=("search", "tools.py"), extra={"tools.py": "TOOLS = []\n"})
    filename, data = agent_files.export_agent(env.home, "scribe")
    assert filename == "scribe.zip"
    assert sorted(zipfile.ZipFile(io.BytesIO(data)).namelist()) == [
        "scribe/agent.yaml",
        "scribe/prompt.md",
        "scribe/tools.py",
    ]
    [bundle] = agent_files.read_any(data)
    assert bundle.has_code
    with pytest.raises(SettingsError, match="Python code"):
        agent_files.install(env.home, bundle, name="other")
    agent_files.install(env.home, bundle, name="other", allow_code=True)
    assert (env.home / "agents" / "other" / "tools.py").is_file()
    with pytest.raises(SettingsError, match="more files"):
        agent_files.export_agent(env.home, "scribe", as_zip=False)


def test_export_refuses_a_secret(env):
    make_custom(env)
    with pytest.raises(SettingsError, match="secret"):
        agent_files.export_agent(env.home, "scribe", secrets=["Line two"])


def zip_of(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return buf.getvalue()


AGENT = "name: {n}\ndescription: Helps.\ntools: [search]\n"


def test_read_zip_finds_one_or_many_agents_and_refuses_unsafe_paths():
    many = zip_of(
        {
            "pack/a-one/agent.yaml": AGENT.format(n="a-one"),
            "pack/a-one/prompt.md": "One.",
            "pack/b-two/agent.yaml": AGENT.format(n="b-two"),
            "pack/b-two/prompt.md": "Two.",
            "__MACOSX/._x": "junk",
        }
    )
    assert [b.name for b in agent_files.read_zip(many)] == ["a-one", "b-two"]
    flat = zip_of({"agent.yaml": AGENT.format(n="flat"), "prompt.md": "Flat."})
    assert [b.name for b in agent_files.read_zip(flat)] == ["flat"]
    with pytest.raises(SettingsError, match="unsafe"):
        agent_files.read_zip(zip_of({"../evil/agent.yaml": "x"}))
    with pytest.raises(SettingsError, match="no agent.yaml"):
        agent_files.read_zip(zip_of({"readme.txt": "hi"}))
    with pytest.raises(SettingsError, match="not a valid"):
        agent_files.read_zip(b"PK\x03\x04 nope")
    link = io.BytesIO()
    with zipfile.ZipFile(link, "w") as zf:
        info = zipfile.ZipInfo("agent.yaml")
        info.external_attr = 0o120777 << 16
        zf.writestr(info, "/etc/passwd")
    with pytest.raises(SettingsError, match="link"):
        agent_files.read_zip(link.getvalue())


def test_read_yaml_checks_the_one_file_form():
    with pytest.raises(SettingsError, match="prompt"):
        agent_files.read_yaml(b"name: x\ndescription: y\n")
    with pytest.raises(SettingsError, match="unknown keys"):
        agent_files.read_yaml(b"name: x\ndescription: y\nprompt: p\nrm: -rf\n")
    with pytest.raises(SettingsError, match="mapping"):
        agent_files.read_yaml(b"- a\n")


def test_import_checks_tools_model_and_reserved_names(env):
    bundle = agent_files.read_yaml(
        b"name: helper\ndescription: Helps.\nmodel: gone\n"
        b"tools: [search, mcp:nowhere, system:ghost]\nprompt: Help.\n"
    )
    info = agent_files.check(env.home, bundle)
    text = " ".join(info["warnings"])
    assert "'nowhere'" in text and "'ghost'" in text and "'gone'" in text
    agent_files.install(env.home, bundle)
    # the unknown model is dropped so the agent loads on the default
    assert "model" not in (env.home / "agents" / "helper" / "agent.yaml").read_text()
    with pytest.raises(SettingsError, match="reserved"):
        agent_files.check(env.home, bundle, "orchestrator")
    bad = agent_files.read_yaml(b"name: x\ndescription: y\ntools: 3\nprompt: p\n")
    with pytest.raises(SettingsError, match="does not load"):
        agent_files.check(env.home, bad)


def test_import_refuses_a_plugin_agent_name(env):
    folder = make_custom(env, name="chat")
    (folder / ".fathom-plugin").write_text("chat\n")
    assert {a["name"]: a for a in list_agents(env.home)["agents"]}["chat"][
        "plugin"
    ] == ("chat")
    bundle = agent_files.read_yaml(b"name: chat\ndescription: Mine.\nprompt: p\n")
    with pytest.raises(SettingsError, match="plugin"):
        agent_files.install(env.home, bundle, replace=True)


def test_import_folder_from_disk(env, tmp_path):
    src = tmp_path / "shared" / "notes-bot"
    src.mkdir(parents=True)
    (src / "agent.yaml").write_text(AGENT.format(n="notes-bot"))
    (src / "prompt.md").write_text("Hi.")
    (src / "__pycache__").mkdir()
    (src / "__pycache__" / "x.pyc").write_bytes(b"\0")
    [bundle] = agent_files.read_path(tmp_path / "shared")
    assert sorted(bundle.files) == ["agent.yaml", "prompt.md"]
    (src / "evil").symlink_to("/etc")
    with pytest.raises(SettingsError, match="link"):
        agent_files.read_path(src)


def test_copy_a_builtin_with_its_rules(env):
    from fathom.core.policy_edit import add_rules

    add_rules(
        env.home, [{"tool": "lint_scan", "agent": "librarian", "decision": "deny"}]
    )
    out = agent_files.copy_agent(env.home, "librarian", "my-librarian")
    assert out["agent"]["source"] == "custom"
    assert loaded(env)["my-librarian"].prompt == loaded(env)["librarian"].prompt
    assert rules_for(env, "my-librarian") == [("lint_scan", None, "deny")]
    with pytest.raises(SettingsError, match="exists"):
        agent_files.copy_agent(env.home, "librarian", "my-librarian")
    with pytest.raises(SettingsError, match="no agent"):
        agent_files.copy_agent(env.home, "ghost", "ghost-2")


# -- web ---------------------------------------------------------------------------------


@pytest.fixture
def client(env):
    app_ = create_app(env.home, TOKEN)
    with TestClient(app_) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        yield c


def test_web_draft_review_create(env, client):
    base = "/api/settings/agent-kit"
    assert client.get(f"{base}/templates").json()["templates"][0]["id"] == "researcher"
    r = client.post(
        f"{base}/draft", json={"text": "every Monday at 9 list overdue to-dos"}
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["schedule"] == "0 9 * * 1" and "actions" in d["tools"]
    assert client.post(f"{base}/draft", json={"text": " "}).status_code == 422
    t = client.post(
        f"{base}/draft", json={"template": "writer", "about": "the roadmap"}
    ).json()
    assert t["template"] == "writer" and "files" in t["tools"]
    d["name"] = "overdue"
    r = client.post(f"{base}/create", json={"draft": d})
    assert r.status_code == 200, r.text
    assert r.json()["routine"] == "overdue"
    assert client.post(f"{base}/create", json={"draft": d}).status_code == 422
    agents = client.get("/api/settings/agents").json()["agents"]
    assert {a["name"]: a for a in agents}["overdue"]["plugin"] is None


def test_web_chat_drafts(env, client):
    base = "/api/settings/agent-kit"
    saved = agent_kit.save_draft(
        env.home, agent_kit.draft_from_words(env.home, "answer questions on risks")
    )
    assert client.get(f"{base}/drafts").json()["drafts"][0]["id"] == saved["id"]
    r = client.post(f"{base}/create", json={"draft": saved, "draft_id": saved["id"]})
    assert r.status_code == 200, r.text
    assert agent_kit.list_drafts(env.home) == []
    assert client.delete(f"{base}/drafts/a-00000000").status_code == 404


def test_web_import_export_copy(env, client):
    base = "/api/settings/agent-kit"
    make_custom(env)
    r = client.get(f"{base}/export/scribe")
    assert r.status_code == 200
    assert 'filename="scribe.agent.yaml"' in r.headers["content-disposition"]
    data = r.content
    r = client.post(f"{base}/import?filename=x.agent.yaml&dry_run=true", content=data)
    assert r.json()["agents"][0]["conflict"] == "custom"
    r = client.post(f"{base}/import?filename=x.agent.yaml", content=data)
    assert r.status_code == 422 and "replace" in r.json()["detail"]
    r = client.post(f"{base}/import?name=scribe-copy&with_approvals=true", content=data)
    assert r.status_code == 200, r.text
    assert r.json()["agents"][0]["rules"] == 1
    code = zip_of(
        {
            "c/agent.yaml": "name: c\ndescription: Helps.\ntools: [search, tools.py]\n",
            "c/prompt.md": "C.",
            "c/tools.py": "TOOLS = []\n",
        }
    )
    r = client.post(f"{base}/import?filename=c.zip", content=code)
    assert r.status_code == 422 and "Python code" in r.json()["detail"]
    assert (
        client.post(
            f"{base}/import?filename=c.zip&allow_code=true", content=code
        ).status_code
        == 200
    )
    r = client.post(f"{base}/copy", json={"source": "librarian", "name": "lib-two"})
    assert r.status_code == 200 and r.json()["name"] == "lib-two"
    assert client.get(f"{base}/export/ghost").status_code == 422


# -- CLI ---------------------------------------------------------------------------------------


def invoke(*args: str, input: str | None = None):
    return runner.invoke(app, list(args), input=input)


def test_cli_new_from_words_templates_and_drafts(env):
    r = invoke("agents", "new", "-d", "every Friday at 4pm write release notes", "-y")
    assert r.exit_code == 0, r.output
    assert (
        "Created agent release-notes, routine release-notes (every Friday at 16:00)"
        in r.output
    )
    r = invoke(
        "agents", "new", "road", "-t", "writer", "-d", "the roadmap", input="n\n"
    )
    assert r.exit_code == 0 and "Nothing created." in r.output
    r = invoke("agents", "new", "road", "-t", "writer", "-y")
    assert r.exit_code == 0 and "road" in loaded(env)
    assert "researcher" in invoke("agents", "templates").output
    saved = agent_kit.save_draft(
        env.home, agent_kit.draft_from_words(env.home, "list overdue to-dos")
    )
    assert saved["id"] in invoke("agents", "drafts").output
    r = invoke("agents", "new", "--from-draft", saved["id"], "-y")
    assert r.exit_code == 0, r.output
    assert invoke("agents", "drafts").output.startswith("No agent drafts")
    assert invoke("agents", "new", "--from-draft", "a-zzzzzzzz", "-y").exit_code == 1


def test_cli_import_export_copy(env, tmp_path):
    make_custom(env)
    out = tmp_path / "out"
    out.mkdir()
    r = invoke("agents", "export", "scribe", "-o", str(out))
    assert r.exit_code == 0, r.output
    file = out / "scribe.agent.yaml"
    assert file.is_file()
    assert (
        invoke("agents", "export", "scribe", "-o", str(file)).exit_code == 1
    )  # exists
    r = invoke("agents", "import", str(file), "--dry-run")
    assert r.exit_code == 0 and "exists already (custom)" in r.output
    r = invoke("agents", "import", str(file), "--name", "scribe-b", "--with-approvals")
    assert r.exit_code == 0 and "Imported scribe-b, 1 approval rule(s)." in r.output
    r = invoke("agents", "copy", "librarian", "lib-b")
    assert r.exit_code == 0 and "lib-b" in loaded(env)


def test_cli_new_with_a_name_alone_scaffolds_the_folder(env):
    r = invoke("agents", "new", "plain-one")
    assert r.exit_code == 0 and "edit agent.yaml" in r.output
    assert "plain-one" in loaded(env)


def test_cli_new_agent_alias_uses_the_agents_folder(env):
    r = invoke("new-agent", "zed")
    assert r.exit_code == 0, r.output
    assert "zed" in loaded(env)

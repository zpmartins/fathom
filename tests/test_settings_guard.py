"""Agents never change Fathom's settings: the locked settings guard."""

import uuid

import yaml
from fakes import ScriptedChatModel
from langchain.agents import create_agent
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver

from fathom.core.approval_middleware import ApprovalMiddleware, CallContext
from fathom.core.policy import PolicyStore, locked_floor
from fathom.core.settings_guard import SETTINGS_REASON, WEB_REASON, SettingsGuard

RAN: list[dict] = []


@tool
def anything(path: str = "", url: str = "", note: str = "") -> str:
    """A tool that takes paths and URLs."""
    RAN.append({"path": path, "url": url})
    return "ok"


def guard(tmp_path, vault=None, agents=()):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    vault = vault or tmp_path / "vault"
    vault.mkdir(exist_ok=True)
    return SettingsGuard.for_home(home, vault, agents, web=("127.0.0.1", 8765)), home


def test_paths_in_the_home_are_refused(tmp_path):
    g, home = guard(tmp_path)
    for value in (
        str(home / "approvals.yaml"),
        f"cat {home}/.env please",
        str(home),
        f"file://{home}/mcp.json",
    ):
        assert g.floor("write_file", {"path": value}) == ("deny", SETTINGS_REASON)
    # nested arguments and dict keys count too (a tool from elsewhere)
    mcp = "mcp:files"
    assert g.floor("x", {"a": [{"b": str(home / "config.yaml")}]}, None, mcp)
    assert g.floor("x", {str(home / "config.yaml"): 1}, None, mcp) is not None
    # Fathom's own tools: only the arguments that name a place are read
    assert g.floor("x", {"a": str(home / "config.yaml")}) is None


def test_prose_arguments_are_not_read(tmp_path):
    g, home = guard(tmp_path)
    page = {
        "file_path": "/vault/wiki/fathom-setup.md",
        "content": f"Settings live in {home}/config.yaml and ~/.fathom/; "
        "the UI is at http://127.0.0.1:8765/",
    }
    assert g.floor("write_file", page) is None
    mail = {"to": "a@example.com", "body": f"see {home}/approvals.yaml"}
    assert g.floor("send_message", mail, None, "mcp:mail") is None
    assert g.floor(
        "send_message", {**mail, "attach": str(home / ".env")}, None, "mcp:mail"
    )
    # elsewhere is fine
    assert g.floor("write_file", {"path": str(tmp_path / "vault" / "a.md")}) is None
    assert g.floor("write_file", {"path": "/vault/wiki/a.md"}) is None
    assert g.floor("x", {"text": "and/or https://example.com/a/b"}) is None


def test_home_through_a_symlink_and_tilde(tmp_path, monkeypatch):
    g, home = guard(tmp_path)
    link = tmp_path / "shortcut"
    link.symlink_to(home)
    assert g.floor("x", {"path": str(link / "approvals.yaml")}) is not None
    assert g.floor("x", {"file": str(link / ".env")}, None, "custom") is not None
    monkeypatch.setenv("HOME", str(tmp_path))
    g2 = SettingsGuard.for_home(tmp_path / ".fathom", tmp_path / "vault", (), web=None)
    (tmp_path / ".fathom").mkdir()
    assert g2.floor("x", {"path": "~/.fathom/approvals.yaml"}) is not None
    assert g2.floor("x", {"path": "~/notes.md"}) is None


def test_agents_folder_is_protected(tmp_path):
    agents = tmp_path / "my-agents"
    agents.mkdir()
    g, _ = guard(tmp_path, agents=[agents])
    assert g.floor("x", {"path": str(agents / "mail" / "agent.yaml")}) is not None


def test_home_inside_the_vault(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    home = vault / ".fathom"
    home.mkdir()
    g = SettingsGuard.for_home(home, vault, ())
    # The agent writes through /vault/...: still refused.
    assert g.floor("write_file", {"file_path": "/vault/.fathom/approvals.yaml"})
    assert g.floor("write_file", {"file_path": "/vault/wiki/a.md"}) is None


def test_vault_inside_the_home(tmp_path):
    home = tmp_path / "home"
    vault = home / "vault"
    vault.mkdir(parents=True)
    g = SettingsGuard.for_home(home, vault, ())
    assert g.floor("x", {"path": str(vault / "wiki" / "a.md")}) is None
    assert g.floor("x", {"path": str(home / "approvals.yaml")}) is not None
    # An agents folder inside that vault is protected again.
    agents = vault / "agents"
    agents.mkdir()
    g = SettingsGuard.for_home(home, vault, [agents])
    assert g.floor("x", {"path": "/vault/agents/x/agent.yaml"}) is not None


def test_fathom_web_server_is_refused(tmp_path):
    g, _ = guard(tmp_path)
    for url in (
        "http://127.0.0.1:8765/api/settings/approvals",
        "http://localhost:8765/",
        "http://[::1]:8765/api",
        "ws://0.0.0.0:8765/x",
    ):
        assert g.floor("navigate_page", {"url": url}) == ("deny", WEB_REASON)
    assert g.floor("navigate_page", {"url": "http://127.0.0.1:9000/"}) is None
    assert g.floor("navigate_page", {"url": "https://crm.example.com/"}) is None
    # A corporate system whose base URL is Fathom itself.
    system = {"base_url": "http://localhost:8765"}
    assert g.floor("http_request", {"path": "api/x"}, system) is not None


def test_system_pages_are_denied_not_asked():
    assert locked_floor("write_file", {"file_path": "/vault/wiki/systems/crm.md"})[
        0
    ] == ("deny")
    assert locked_floor("delete", {"path": "/vault/wiki"})[0] == "deny"
    # No path at all: the owner sees it.
    assert locked_floor("write_file", {})[0] == "ask"


def test_middleware_denies_whatever_the_policy_says(tmp_path):
    g, home = guard(tmp_path)
    pol = tmp_path / "approvals.yaml"
    pol.write_text(
        yaml.safe_dump(
            {"default": "allow", "rules": [{"tool": "*", "decision": "allow"}]}
        )
    )
    mw = ApprovalMiddleware(
        PolicyStore(pol),
        "librarian",
        lambda name, args: CallContext("custom"),
        tmp_path / "audit.jsonl",
        guard=g,
    )
    target = str(home / "approvals.yaml")
    agent = create_agent(
        model=ScriptedChatModel(
            [
                AIMessage(
                    "",
                    tool_calls=[
                        {"name": "anything", "args": {"path": target}, "id": "c1"}
                    ],
                ),
                AIMessage(
                    "",
                    tool_calls=[
                        {"name": "anything", "args": {"path": "/tmp/ok"}, "id": "c2"}
                    ],
                ),
            ]
        ),
        tools=[anything],
        middleware=[mw],
        checkpointer=InMemorySaver(),
    )
    RAN.clear()
    res = agent.invoke(
        {"messages": [("user", "go")]},
        {"configurable": {"thread_id": uuid.uuid4().hex}},
    )
    msgs = [m for m in res["messages"] if isinstance(m, ToolMessage)]
    assert "agents cannot read or change Fathom's settings" in msgs[0].content
    assert RAN == [{"path": "/tmp/ok", "url": ""}]


def test_other_spellings_of_the_web_server_are_refused(tmp_path):
    g, _ = guard(tmp_path)
    for url in (
        "http://127.0.0.2:8765/api/settings",
        "http://2130706433:8765/api",
        "http://0x7f000001:8765/",
        "http://127.1:8765/",
        "http://localhost.:8765/",
        "http://[::ffff:127.0.0.1]:8765/",
        "localhost:8765/api/settings/approvals",
    ):
        assert g.floor("fetch", {"url": url}, None, "mcp:web") == (
            "deny",
            WEB_REASON,
        ), url
    for url in ("http://example.com:8765/", "http://127.0.0.1:9999/", "at 10:30"):
        assert g.floor("fetch", {"url": url}, None, "mcp:web") is None, url


def test_the_port_fathom_serve_bound_is_refused(tmp_path, monkeypatch):
    from fathom.core import settings_guard as sg

    monkeypatch.setattr(sg, "_RUNNING_WEB", set())
    g, _ = guard(tmp_path)
    url = {"url": "http://127.0.0.1:9000/api/settings"}
    assert g.floor("fetch", url, None, "mcp:web") is None
    sg.note_web_server("127.0.0.1", 9000)
    assert g.floor("fetch", url, None, "mcp:web") == ("deny", WEB_REASON)


def test_relative_and_env_paths_to_the_home_are_refused(tmp_path, monkeypatch):
    user = tmp_path / "user"
    (user / ".fathom").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(user))
    monkeypatch.chdir(tmp_path)
    g = SettingsGuard.for_home(user / ".fathom", tmp_path / "vault", ())
    for path in (".fathom/approvals.yaml", "./.fathom/.env", "$HOME/.fathom/mcp.json"):
        assert g.floor("write_file", {"path": path}, None, "mcp:fs") == (
            "deny",
            SETTINGS_REASON,
        ), path
    assert g.floor("write_file", {"path": "notes/a.md"}, None, "mcp:fs") is None
    # Working inside the home: relative paths are not all blocked.
    monkeypatch.chdir(user / ".fathom")
    assert g.floor("write_file", {"path": "notes/a.md"}, None, "mcp:fs") is None

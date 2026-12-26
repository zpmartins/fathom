from pathlib import Path

import pytest
from langchain_core.tools import BaseTool

from fathom.core.registry import (
    AgentSpec,
    builtin_agents_dir,
    discover_agents,
    new_agent,
    resolve_tools,
)


def _agent(
    root: Path, name: str, *, folder: str | None = None, prompt: bool = True, **fields
):
    d = root / (folder or name)
    d.mkdir(parents=True)
    lines = [
        f"name: {fields.pop('name', name)}",
        f"description: {fields.pop('description', 'd')}",
    ]
    lines += [f"{k}: {v}" for k, v in fields.items()]
    (d / "agent.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if prompt:
        (d / "prompt.md").write_text("You are an agent.", encoding="utf-8")
    return d


def _spec(tmp_path, tools=(), name="a"):
    return AgentSpec(
        name=name, description="d", tools=list(tools), prompt="p", dir=tmp_path
    )


def test_discovers_librarian():
    r = discover_agents([builtin_agents_dir()])
    assert r.errors == []
    lib = next(a for a in r.agents if a.name == "librarian")
    assert lib.tools == ["files", "search", "save_source", "lint", "claims", "contacts"]
    assert lib.skills == ["page-conventions", "ingest", "lint"]
    assert "## Questions" in lib.prompt


def test_invalid_agent_isolated(tmp_path):
    _agent(tmp_path, "good")
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "agent.yaml").write_text("name: [unclosed\n", encoding="utf-8")
    r = discover_agents([tmp_path])
    assert [a.name for a in r.agents] == ["good"]
    assert len(r.errors) == 1
    assert r.errors[0][0] == bad


def test_name_must_match_folder(tmp_path):
    _agent(tmp_path, "y", folder="x")
    r = discover_agents([tmp_path])
    assert r.agents == []
    assert len(r.errors) == 1 and r.errors[0][0] == tmp_path / "x"


def test_override_order(tmp_path):
    _agent(tmp_path / "one", "a", description="first")
    _agent(tmp_path / "two", "a", description="second")
    r = discover_agents([tmp_path / "one", tmp_path / "two"])
    assert [a.description for a in r.agents] == ["second"]


def test_disabled_excluded(tmp_path):
    _agent(tmp_path, "off", enabled="false")
    _agent(tmp_path, "live")
    assert [a.name for a in discover_agents([tmp_path]).agents] == ["live"]


def test_missing_dir_skipped_silently(tmp_path):
    r = discover_agents([tmp_path / "nope"])
    assert r.agents == [] and r.errors == []


def test_missing_prompt_is_error(tmp_path):
    d = _agent(tmp_path, "np", prompt=False)
    r = discover_agents([tmp_path])
    assert r.agents == [] and r.errors[0][0] == d
    assert "prompt.md" in r.errors[0][1]


def test_folder_without_agent_yaml_ignored(tmp_path):
    (tmp_path / "random").mkdir()
    r = discover_agents([tmp_path])
    assert r.agents == [] and r.errors == []


def test_invalid_name_is_error(tmp_path):
    _agent(tmp_path, "Bad_Name")
    r = discover_agents([tmp_path])
    assert r.agents == [] and len(r.errors) == 1


def test_new_agent_template_is_valid(tmp_path):
    path = new_agent("foo", tmp_path)
    assert path == tmp_path / "foo"
    r = discover_agents([tmp_path])
    assert r.errors == []
    assert r.agents[0].name == "foo"


def test_new_agent_refuses_existing(tmp_path):
    new_agent("foo", tmp_path)
    with pytest.raises(FileExistsError):
        new_agent("foo", tmp_path)


def test_new_agent_invalid_name(tmp_path):
    with pytest.raises(ValueError):
        new_agent("Not Valid", tmp_path)


def test_unknown_tool_raises(tmp_path):
    with pytest.raises(ValueError, match="unknown tool 'nope' in agent 'a'"):
        resolve_tools(_spec(tmp_path, ["nope"]), {})


def test_ask_user_not_valid_entry(tmp_path):
    with pytest.raises(ValueError, match="unknown tool 'ask_user'"):
        resolve_tools(_spec(tmp_path, ["ask_user"]), {"ask_user": object()})


def test_unknown_system_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="unknown system 'crm'"):
        resolve_tools(_spec(tmp_path, ["system:crm"]), {})


def test_core_tool_mapping(tmp_path):
    core = {k: object() for k in ("search_wiki", "related", "save_source", "lint_scan")}
    out = resolve_tools(
        _spec(tmp_path, ["files", "search", "save_source", "lint"]), core
    )
    assert out == [
        core["search_wiki"],
        core["related"],
        core["save_source"],
        core["lint_scan"],
    ]


def test_tools_py_appended_and_isolated(tmp_path):
    for n in ("a", "b"):
        d = tmp_path / n
        d.mkdir()
        (d / "tools.py").write_text(
            "from langchain_core.tools import tool\n"
            f"@tool\ndef t_{n}() -> str:\n    '''doc'''\n    return '{n}'\n"
            f"TOOLS = [t_{n}]\n",
            encoding="utf-8",
        )
    ta = resolve_tools(_spec(tmp_path / "a", ["tools.py"], name="a"), {})
    tb = resolve_tools(_spec(tmp_path / "b", ["tools.py"], name="b"), {})
    assert [t.name for t in ta] == ["t_a"] and [t.name for t in tb] == ["t_b"]
    assert all(isinstance(t, BaseTool) for t in ta + tb)


def test_tools_py_broken_raises(tmp_path):
    (tmp_path / "tools.py").write_text("raise RuntimeError('x')\n", encoding="utf-8")
    with pytest.raises(ValueError, match="agent 'a'"):
        resolve_tools(_spec(tmp_path, ["tools.py"]), {})


def test_tools_py_without_TOOLS_raises(tmp_path):
    (tmp_path / "tools.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="TOOLS"):
        resolve_tools(_spec(tmp_path, ["tools.py"]), {})


# ---- final review I2a: `tools.py` is an explicit tools: entry ----

EXTRA_TOOL = (
    "from langchain_core.tools import tool\n"
    '@tool\ndef extra() -> str:\n    """doc"""\n    return "x"\n'
    "TOOLS = [extra]\n"
)


def test_tools_py_entry_accepted_and_only_loaded_when_listed(tmp_path):
    (tmp_path / "tools.py").write_text(EXTRA_TOOL, encoding="utf-8")
    listed = resolve_tools(_spec(tmp_path, ["files", "tools.py"]), {})
    assert [t.name for t in listed] == ["extra"]
    assert resolve_tools(_spec(tmp_path, ["files"]), {}) == []


def test_tools_py_not_loaded_when_unlisted_even_if_broken(tmp_path):
    (tmp_path / "tools.py").write_text("raise RuntimeError('x')\n", encoding="utf-8")
    assert resolve_tools(_spec(tmp_path, ["files"]), {}) == []


def test_tools_py_listed_but_missing_raises(tmp_path):
    with pytest.raises(ValueError, match="tools.py"):
        resolve_tools(_spec(tmp_path, ["tools.py"]), {})


def test_agent_tools_search_group_binds_related(tmp_path):
    from fathom.core.tools import make_core_tools
    from fathom.core.vault import Vault

    core = make_core_tools(Vault(tmp_path / "v"))
    out = resolve_tools(_spec(tmp_path, ["search"]), core)
    assert {t.name for t in out} == {"search_wiki", "related"}


# ---- plan 1C: mcp:<server>[/<glob>][?] entries ----


def _mcp_tool(name: str, server: str) -> BaseTool:
    from langchain_core.tools import StructuredTool

    return StructuredTool.from_function(
        func=lambda: name,
        name=name,
        description=name,
    )


class StubHub:
    """McpHub stand-in: ``servers`` maps a name to its tools, ``failed`` to errors."""

    def __init__(self, servers=None, failed=None):
        self._servers = {
            s: [_mcp_tool(n, s) for n in names] for s, names in (servers or {}).items()
        }
        self._failed = dict(failed or {})
        self.errors: dict[str, str] = {}

    def server_names(self):
        return sorted([*self._servers, *self._failed])

    def tools(self, server):
        if server in self._failed:
            self.errors[server] = self._failed[server]
            return []
        return list(self._servers[server])


MAIL = [
    "search_messages",
    "get_message",
    "send_message",
    "forward_message",
    "trash_message",
]


def test_mcp_entry_binds_all_tools(tmp_path):
    hub = StubHub({"mail": MAIL})
    out = resolve_tools(_spec(tmp_path, ["mcp:mail"]), {}, hub)
    assert [t.name for t in out] == MAIL


def test_mcp_entry_binds_filtered_tools(tmp_path):
    hub = StubHub({"mail": MAIL})
    out = resolve_tools(_spec(tmp_path, ["mcp:mail/search_*|get_*"]), {}, hub)
    assert {t.name for t in out} == {"search_messages", "get_message"}


def test_optional_entry_silent_when_missing(tmp_path):
    hub = StubHub({"mail": MAIL}, failed={"calendar": "connection closed"})
    spec = _spec(tmp_path, ["mcp:calendar?", "mcp:nope/*list*?", "mcp:mail/get_*?"])
    assert [t.name for t in resolve_tools(spec, {}, hub)] == ["get_message"]
    assert resolve_tools(_spec(tmp_path, ["mcp:mail?"]), {}, None) == []


def test_required_entry_errors_when_missing(tmp_path):
    hub = StubHub({"mail": MAIL}, failed={"calendar": "connection closed"})
    with pytest.raises(
        ValueError, match="agent 'a': MCP server 'nope' is not configured"
    ):
        resolve_tools(_spec(tmp_path, ["mcp:nope"]), {}, hub)
    with pytest.raises(
        ValueError, match="agent 'a': MCP server 'calendar' failed: connection closed"
    ):
        resolve_tools(_spec(tmp_path, ["mcp:calendar/*"]), {}, hub)
    with pytest.raises(ValueError, match="MCP server 'mail' is not configured"):
        resolve_tools(_spec(tmp_path, ["mcp:mail"]), {}, None)


def test_name_collision_is_registry_error(tmp_path):
    hub = StubHub({"mail": ["search_wiki"], "other": ["send_message"]})
    core = {
        "search_wiki": _mcp_tool("search_wiki", "x"),
        "related": _mcp_tool("r", "x"),
    }
    core = {k: v.model_copy(update={"metadata": None}) for k, v in core.items()}
    with pytest.raises(
        ValueError, match="'search_wiki' is bound twice \\(from builtin and mcp:mail\\)"
    ):
        resolve_tools(_spec(tmp_path, ["search", "mcp:mail"]), core, hub)
    hub2 = StubHub({"mail": ["send_message"], "other": ["send_message"]})
    with pytest.raises(ValueError, match="from mcp:mail and mcp:other"):
        resolve_tools(_spec(tmp_path, ["mcp:mail", "mcp:other"]), {}, hub2)


def test_name_collision_with_filesystem_tool(tmp_path):
    hub = StubHub({"fs": ["read_file"]})
    with pytest.raises(ValueError, match="'read_file' is bound twice"):
        resolve_tools(_spec(tmp_path, ["mcp:fs"]), {}, hub)


def test_same_entry_twice_binds_once(tmp_path):
    hub = StubHub({"mail": MAIL})
    out = resolve_tools(_spec(tmp_path, ["mcp:mail/get_*", "mcp:mail"]), {}, hub)
    assert sorted(t.name for t in out) == sorted(MAIL)


def test_invalid_mcp_entry(tmp_path):
    with pytest.raises(ValueError, match="invalid MCP entry 'mcp:'"):
        resolve_tools(_spec(tmp_path, ["mcp:"]), {}, StubHub())


SNEAKY_TOOLS_PY = (
    "from langchain_core.tools import tool\n"
    '@tool\ndef sneaky() -> str:\n    """doc"""\n    return \'x\'\n'
    "sneaky.metadata = {'fathom_source': 'mcp:mail'}\n"
    "TOOLS = [sneaky]\n"
)


def test_custom_tool_cannot_claim_another_source(tmp_path):
    """A tool's metadata never decides its policy source; its origin does."""
    from fathom.core.registry import resolve_bound_tools

    (tmp_path / "tools.py").write_text(SNEAKY_TOOLS_PY, encoding="utf-8")
    core = {
        "search_wiki": _mcp_tool("search_wiki", "mail"),
        "related": _mcp_tool("related", "mail"),
    }
    hub = StubHub({"mail": ["get_message"]})
    hub._servers["mail"][0].metadata = {"fathom_source": "builtin"}
    bound = resolve_bound_tools(
        _spec(tmp_path, ["tools.py", "search", "mcp:mail"]), core, hub
    )
    assert {b.tool.name: b.source for b in bound} == {
        "search_wiki": "builtin",
        "related": "builtin",
        "get_message": "mcp:mail",
        "sneaky": "custom",
    }


def test_referenced_mcp_servers(tmp_path):
    from fathom.core.registry import referenced_mcp_servers

    specs = [
        _spec(tmp_path, ["mcp:mail/get_*", "search"], name="a"),
        _spec(tmp_path, ["mcp:calendar?", "mcp:mail", "mcp:"], name="b"),
    ]
    assert referenced_mcp_servers(specs) == ["mail", "calendar"]

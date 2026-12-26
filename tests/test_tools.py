import uuid
from pathlib import Path

import pytest
from fakes import ScriptedChatModel
from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from fathom.core.registry import resolve_tools
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault


def _write(vault: Vault, rel: str, text: str) -> None:
    p = vault.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture
def vault(tmp_path):
    v = Vault(tmp_path / "vault")
    v.root.mkdir()
    return v


@pytest.fixture
def tools(vault):
    return make_core_tools(vault)


def test_tool_keys_and_names(tools):
    assert set(tools) == {
        "ask_user",
        "search_wiki",
        "related",
        "graph_neighbors",
        "save_source",
        "claims_check",
        "claims_as_of",
        "code_status",
        "code_read",
        "code_analysis",
        "lint_scan",
        "list_actions",
        "update_action",
        "status_check",
        "find_duplicates",
        "meeting_gaps",
        "read_transcript",
        "working_notes",
        "add_note",
        "remove_note",
        "system_check",
        "list_systems",
        "draft_reply",
        "draft_agent",
        "attach_file",
    }
    for key, t in tools.items():
        assert t.name == key
        assert t.description


@pytest.fixture
def vault_with_pages(vault):
    _write(
        vault,
        "wiki/people/joao.md",
        "---\ntype: person\ntitle: João Costa\ninitiatives: ['[[Project Átlas]]']\n---\n\nJoão leads the steering group.\n",
    )
    _write(
        vault,
        "wiki/projects/atlas.md",
        "---\ntype: project\ntitle: Atlas\n---\n\nAtlas is steered by Joao and Ana.\n",
    )
    _write(
        vault,
        "wiki/concepts/broken.md",
        "---\ntype: [unclosed\n---\n\nJOAO appears here too.\n",
    )
    return vault


def test_search_accent_insensitive(vault_with_pages):
    out = make_core_tools(vault_with_pages)["search_wiki"].invoke({"query": "joao"})
    assert "[[joao]]" in out and "(person)" in out
    assert "[[atlas]]" in out
    assert "[[broken]]" in out  # invalid frontmatter still searchable
    assert "João leads the steering group." in out


def test_search_type_filter(vault_with_pages):
    out = make_core_tools(vault_with_pages)["search_wiki"].invoke(
        {"query": "joao", "type": "person"}
    )
    assert "[[joao]]" in out and "[[atlas]]" not in out


def test_search_project_filter(vault_with_pages):
    out = make_core_tools(vault_with_pages)["search_wiki"].invoke(
        {"query": "joao", "initiative": "project atlas"}
    )
    assert "[[joao]]" in out and "[[atlas]]" not in out


def test_search_scoring_limit_and_empty(vault_with_pages):
    t = make_core_tools(vault_with_pages)["search_wiki"]
    lines = t.invoke({"query": "joao ana"}).splitlines()
    assert lines[0].startswith("- [[atlas]]")  # two terms beats one
    assert len(t.invoke({"query": "joao", "limit": 1}).splitlines()) == 1
    assert t.invoke({"query": "zzzz"}) == "No results."
    assert t.invoke({"query": "   "}) == "No results."


def test_save_source_returns_virtual_path(vault, tools):
    out = tools["save_source"].invoke(
        {"kind": "email", "title": "Hi", "content": "body"}
    )
    assert out.startswith("/vault/raw/email/")
    assert str(vault.root) not in out
    assert (vault.root / out.removeprefix("/vault/")).exists()


def test_save_source_bad_kind_is_error_string(tools):
    out = tools["save_source"].invoke({"kind": "../x", "title": "Hi", "content": "b"})
    assert out.startswith("Error: ")


def test_lint_scan_finds_orphan_and_broken(vault):
    _write(vault, "wiki/index.md", "# Index\n- [[a]]\n")
    _write(
        vault,
        "wiki/a.md",
        "links [[b]] and [[missing]] and [[2026-12-04-hi]] and [[B|alias]]\n",
    )
    _write(vault, "wiki/b.md", "b\n")
    _write(vault, "wiki/c.md", "c\n")
    _write(vault, "raw/email/2026-12-04-hi.md", "raw\n")
    out = make_core_tools(vault)["lint_scan"].invoke({})
    orphans, not_idx, broken = (
        out.split("## Not in index")[0],
        *out.split("## Not in index")[1].split("## Broken links"),
    )
    assert (
        out.index("## Orphans")
        < out.index("## Not in index")
        < out.index("## Broken links")
    )
    assert (
        "- [[c]]" in orphans
        and "- [[b]]" not in orphans
        and "- [[index]]" not in orphans
    )
    assert "- [[b]]" in not_idx and "- [[c]]" in not_idx and "- [[a]]" not in not_idx
    assert "- [[missing]] (in [[a]])" in broken
    assert "2026-12-04-hi" not in broken


def test_lint_scan_clean(vault):
    _write(vault, "wiki/index.md", "[[a]]\n")
    _write(vault, "wiki/a.md", "x\n")
    out = make_core_tools(vault)["lint_scan"].invoke({})
    assert out.count("- (none)") == 4  # orphans, index, links, notes


def _run_ask(tools, resume_value, questions):
    model = ScriptedChatModel(
        [
            AIMessage(
                "",
                tool_calls=[
                    {"name": "ask_user", "args": {"questions": questions}, "id": "c1"}
                ],
            )
        ]
    )
    agent = create_agent(
        model=model, tools=[tools["ask_user"]], checkpointer=InMemorySaver()
    )
    cfg = {"configurable": {"thread_id": str(uuid.uuid4())}}
    first = agent.invoke({"messages": [HumanMessage("go")]}, cfg)
    assert first["__interrupt__"][0].value == {
        "type": "question",
        "questions": questions,
    }
    final = agent.invoke(Command(resume=resume_value), cfg)
    return next(m for m in final["messages"] if isinstance(m, ToolMessage)).content


def test_ask_user_formats_answers(tools):
    content = _run_ask(tools, {"answers": ["Ana", None]}, ["Who?", "When?"])
    assert content == "Q: Who?\nA: Ana\n\nQ: When?\nA: (skipped)"


def test_ask_user_short_empty_and_malformed(tools):
    assert (
        _run_ask(tools, {"answers": [""]}, ["Q1", "Q2"])
        == "Q: Q1\nA: (skipped)\n\nQ: Q2\nA: (skipped)"
    )
    assert _run_ask(tools, {"answers": "nope"}, ["Q1"]) == "Q: Q1\nA: (skipped)"
    assert _run_ask(tools, {"answers": ["a", "extra"]}, ["Q1"]) == "Q: Q1\nA: a"


# -- hybrid search_wiki and related (Task 5) -----------------------------------


@pytest.fixture
def indexed(vault):
    from fakes import KeywordEmbeddings

    from fathom.core.search.indexer import Indexer
    from fathom.core.search.store import SqliteVecStore

    _write(
        vault,
        "wiki/funding-reduction.md",
        "---\ntype: decision\ntitle: Funding reduction\n---\n# Funding reduction\n\nBudget cut for Atlas.\n",
    )
    _write(
        vault,
        "wiki/hiring.md",
        "---\ntype: page\ntitle: Hiring\n---\n# Hiring\n\nHeadcount plan.\n",
    )
    _write(
        vault,
        "wiki/cost-worry.md",
        "---\ntype: page\ntitle: Cost worry\n---\n# Cost worry\n\nWorried about money and costs.\n",
    )
    ix = Indexer(
        vault,
        SqliteVecStore(vault.root / ".index" / "index.sqlite"),
        KeywordEmbeddings(),
        "m@",
    )
    ix.sync()
    return ix


def test_search_wiki_uses_indexer_and_keeps_format(vault, indexed):
    out = make_core_tools(vault, indexed)["search_wiki"].invoke(
        {"query": "funding reduction"}
    )
    assert out.splitlines()[0].startswith("- [[funding-reduction]] (decision) — ")
    assert not out.startswith("(keyword search")


def test_search_wiki_reports_keyword_fallback(vault, indexed):
    indexed.embeddings.fail = True
    out = make_core_tools(vault, indexed)["search_wiki"].invoke({"query": "funding"})
    lines = out.splitlines()
    assert lines[0].startswith("(keyword search: ")
    assert "keyword search used" in lines[0]
    assert any(line.startswith("- [[funding-reduction]]") for line in lines[1:])


def test_search_wiki_no_indexer_and_no_results(vault):
    t = make_core_tools(vault)["search_wiki"]
    assert t.invoke({"query": "zzzzqq"}) == "No results."


def test_related_tool_accepts_stem_and_link(vault, indexed):
    related = make_core_tools(vault, indexed)["related"]
    outs = {
        form: related.invoke({"page": form})
        for form in (
            "funding-reduction",
            "[[funding-reduction]]",
            "wiki/funding-reduction.md",
            "/vault/wiki/funding-reduction.md",
        )
    }
    assert len(set(outs.values())) == 1
    out = next(iter(outs.values()))
    assert "[[cost-worry]]" in out
    assert "[[funding-reduction]]" not in out
    assert related.invoke({"page": "nope"}).startswith("(")


def test_related_without_indexer(vault):
    out = make_core_tools(vault)["related"].invoke({"page": "x"})
    assert "not available" in out


def _status_page(kind: str, title: str, cited: bool = True) -> str:
    from fathom.core.status_pages import KINDS

    body = f"---\ntype: {kind}\ntitle: {title}\nstatus: green\nstatus_reason: ok\nstatus_date: 2026-12-01\ngoal: Ship\n---\n# {title}\n\n"
    for s in KINDS[kind].sections:
        body += f"## {s}\n\n"
        if s == "Status":
            body += "Fine, see [[sync]].\n\n" if cited else "Fine.\n\n"
    return body


def test_status_check_tool_ok_and_problems(vault, tools):
    _write(vault, "wiki/platforms/billing.md", _status_page("platform", "Billing"))
    _write(
        vault,
        "wiki/initiatives/cloud.md",
        _status_page("initiative", "Cloud", cited=False),
    )
    assert tools["status_check"].invoke({"page": "billing"}) == "OK."
    assert tools["status_check"].invoke({"page": "[[billing]]"}) == "OK."
    assert tools["status_check"].invoke({"page": "[[billing|Billing]]"}) == "OK."
    assert (
        tools["status_check"].invoke({"page": "/vault/wiki/platforms/billing.md"})
        == "OK."
    )
    out = tools["status_check"].invoke({"page": "cloud"})
    assert out.startswith("- ") and "no cited source" in out
    assert "no initiative, platform or community page" in tools["status_check"].invoke(
        {"page": "nope"}
    )


def test_portfolio_group_and_approval_allow():
    from fathom.core.registry import _CORE_TOOL_MAP

    assert _CORE_TOOL_MAP["portfolio"] == ("status_check",)
    assert "projects" not in _CORE_TOOL_MAP
    from importlib.resources import files

    from fathom.core.policy import ToolCall, load_policy

    path = files("fathom") / "resources/defaults/approvals.yaml"
    policy = load_policy(str(path))
    for name, want in (("status_check", "allow"), ("project_check", "ask")):
        call = ToolCall(name=name, source="builtin", agent="initiatives", args={})
        assert policy.decide(call).decision == want


def test_builtin_agents_include_initiatives_and_platforms_not_projects():
    from fathom.core.registry import builtin_agents_dir, discover_agents

    r = discover_agents([builtin_agents_dir()])
    assert r.errors == []
    by = {a.name: a for a in r.agents}
    assert set(by) == {
        "librarian",
        "actions",
        "contacts",
        "meetings",
        "initiatives",
        "platforms",
        "inbox-calendar",
        "corp-systems",
        "communities",
    }
    assert by["initiatives"].tools == [
        "files",
        "search",
        "actions",
        "portfolio",
        "graph",
    ]
    assert by["initiatives"].skills == ["page-conventions", "initiative-page"]
    assert by["platforms"].tools == [
        "files",
        "search",
        "actions",
        "portfolio",
        "graph",
        "contacts",
    ]
    assert by["platforms"].skills == ["page-conventions", "platform-page"]
    core = make_core_tools(Vault(Path("/nonexistent-vault")))
    for name in ("initiatives", "platforms"):
        names = [t.name for t in resolve_tools(by[name], core)]
        assert "status_check" in names and "list_actions" in names


def test_no_resource_mentions_project_tag():
    from importlib.resources import files

    root = files("fathom") / "resources"
    bad = []

    def walk(node):
        for child in node.iterdir():
            if child.is_dir():
                walk(child)
            elif child.name.endswith((".md", ".yaml")):
                text = child.read_text(encoding="utf-8")
                if "#project/" in text or "wiki/projects" in text:
                    bad.append(child.name)

    walk(root)
    assert bad == []

"""Phase 1A acceptance: one test per criterion in F-001, F-002, F-013 and F-014.

Each docstring quotes the spec line it proves. Everything runs offline with the
scripted fake model; the one criterion that needs a real LLM is marked ``llm``.
"""

from __future__ import annotations

import pytest
import yaml
from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI

# Fixtures and helpers shared with the earlier session and CLI tests.
from test_cli import env as cli_env  # noqa: F401
from test_cli import invoke
from test_session import (  # noqa: F401
    DOC_A,
    audit,
    call,
    fathom_env,
    git_log,
    task,
    tool_messages,
)

from fathom.core import models
from fathom.core.config import check_config, load_config
from fathom.core.models import chat_model_for
from fathom.core.policy import Policy, Rule, ToolCall
from fathom.core.registry import discover_agents
from fathom.core.secrets import Secrets, set_secret
from fathom.core.session import FathomSession
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault


def script(env, *msgs: AIMessage) -> None:
    env.model.script.extend(msgs)


def _write(root, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _count_commits(vault) -> int:
    return len(git_log(vault))


# ======================================================================
# F-001 Knowledge wiki
# ======================================================================


def test_f001_init_creates_valid_vault_and_is_idempotent(tmp_path):
    """`fathom init` creates a valid vault, and running it again on an existing vault does no harm."""
    vault = tmp_path / "v"
    assert invoke("init", "--vault", str(vault)).exit_code == 0
    for rel in ("AGENTS.md", "wiki/index.md", "wiki/log.md", "raw", ".git"):
        assert (vault / rel).exists(), rel
    _write(vault, "wiki/concepts/mine.md", "# Mine\n")
    Vault(vault).commit("owner page")
    before_commits = _count_commits(vault)
    before_index = (vault / "wiki/index.md").read_bytes()
    agents_md = (vault / "AGENTS.md").read_bytes()

    r = invoke("init", "--vault", str(vault))
    assert r.exit_code == 0, r.output
    assert (vault / "wiki/concepts/mine.md").read_text() == "# Mine\n"
    assert (vault / "wiki/index.md").read_bytes() == before_index
    assert (vault / "AGENTS.md").read_bytes() == agents_md
    assert _count_commits(vault) == before_commits
    assert not Vault(vault).is_dirty()


def test_f001_ingest_creates_source_page_index_log_and_one_commit(fathom_env):
    """Ingesting a sample document creates a source page, updates at least the linked entity
    pages and `index.md`, appends one `log.md` entry, and makes one git commit."""
    vault = fathom_env.vault
    log_before = (vault / "wiki/log.md").read_text().count("## [")
    _write(
        vault,
        "wiki/projects/atlas.md",
        "---\ntype: project\ntitle: Atlas\n---\n\nAtlas project.\n",
    )
    Vault(vault).commit("seed atlas")
    commits_before = _count_commits(vault)
    script(
        fathom_env,
        task("ingest /vault/raw/docs/doc-a.md", "c1"),
        call(
            "write_file",
            {
                "file_path": "/vault/wiki/sources/doc-a.md",
                "content": "---\ntype: source\ntitle: Doc A\n---\n\nAtlas kicked off. See [[atlas]].\n",
            },
            "l1",
        ),
        call(
            "edit_file",
            {
                "file_path": "/vault/wiki/projects/atlas.md",
                "old_string": "Atlas project.\n",
                "new_string": "Atlas project.\n\nKicked off 2026-12-01 ([[doc-a]]).\n",
            },
            "l2",
        ),
        call(
            "edit_file",
            {
                "file_path": "/vault/wiki/index.md",
                "old_string": "grouped by category.\n",
                "new_string": "grouped by category.\n\n## Sources\n- [[doc-a]] — Doc A\n",
            },
            "l3",
        ),
        call(
            "edit_file",
            {
                "file_path": "/vault/wiki/log.md",
                "old_string": "<title>`.\n",
                "new_string": "<title>`.\n\n## [2026-12-04] ingest | Doc A\n",
            },
            "l4",
        ),
        AIMessage("Changed: [[doc-a]] (new), [[atlas]] (+1 line), index.md, log.md"),
        AIMessage("Ingested Doc A."),
    )
    with FathomSession() as s:
        res = s.send("t1", "ingest /vault/raw/docs/doc-a.md")
    assert res.interrupt is None
    assert (vault / "wiki/sources/doc-a.md").exists()
    assert "[[doc-a]]" in (vault / "wiki/projects/atlas.md").read_text()
    assert "[[doc-a]]" in (vault / "wiki/index.md").read_text()
    assert (vault / "wiki/log.md").read_text().count("## [") == log_before + 1
    assert _count_commits(vault) == commits_before + 1
    assert res.commit and not Vault(vault).is_dirty()


def test_f001_raw_files_byte_identical_after_session(fathom_env):
    """Raw files are byte-identical after any agent session."""
    raw = fathom_env.vault / "raw/docs/doc-a.md"
    script(
        fathom_env,
        call(
            "write_file",
            {"file_path": "/vault/raw/docs/doc-a.md", "content": "x"},
            "w1",
        ),
        call(
            "edit_file",
            {
                "file_path": "/vault/raw/docs/doc-a.md",
                "old_string": "Atlas",
                "new_string": "Zed",
            },
            "w2",
        ),
        call("delete", {"file_path": "/vault/raw/docs/doc-a.md"}, "w3"),
        AIMessage("could not"),
    )
    with FathomSession() as s:
        res = s.send("t1", "tamper with raw")
    assert res.interrupt is None
    assert raw.read_bytes() == DOC_A


def test_f001_query_citation_plumbing(fathom_env):
    """Plumbing check only; does NOT prove "Every query answer cites at least one page, or says
    that it found nothing" (that is model behaviour, live check pending).

    Offline we only prove the mechanism: the librarian prompt instructs citation, and
    search_wiki hands back `[[page]]` citations for a hit and "No results." for a miss.
    """
    from fathom.core.registry import builtin_agents_dir

    prompt = (builtin_agents_dir() / "librarian" / "prompt.md").read_text()
    assert (
        "Every answer cites at least one page, or says that you found nothing" in prompt
    )

    vault = fathom_env.vault
    _write(
        vault,
        "wiki/projects/atlas.md",
        "---\ntype: project\ntitle: Atlas\n---\n\nAtlas steering group.\n",
    )
    search = make_core_tools(Vault(vault))["search_wiki"]
    assert "[[atlas]]" in search.invoke({"query": "steering"})
    assert search.invoke({"query": "zzzzqqqq"}) == "No results."

    # and the end-to-end shape through the session: search, then a cited answer
    script(
        fathom_env,
        call("search_wiki", {"query": "steering"}, "s1"),
        AIMessage("Atlas has a steering group [[atlas]]."),
    )
    with FathomSession() as s:
        s.send("t1", "who steers atlas?")
    hit = next(m for m in tool_messages(fathom_env.model) if m.tool_call_id == "s1")
    assert "[[atlas]]" in hit.content


def test_f001_lint_detects_planted_orphan(tmp_path):
    """Lint detects a planted orphan page (and a planted contradiction: see the llm test)."""
    v = Vault(tmp_path / "v")
    v.init()
    _write(v.root, "wiki/concepts/linked.md", "# Linked\n")
    _write(v.root, "wiki/index.md", "# Index\n- [[linked]]\n")
    _write(v.root, "wiki/concepts/lonely.md", "# Lonely\nNobody links here.\n")
    out = make_core_tools(v)["lint_scan"].invoke({})
    orphans = out.split("## Orphans")[1].split("## Not in index")[0]
    assert "[[lonely]]" in orphans
    assert "[[linked]]" not in orphans


# A planted contradiction needs a real model: live check R3 (tests/live).


# ======================================================================
# F-002 Agent platform
# ======================================================================


def _helper_agent(home, name="helper"):
    d = home / "agents" / name
    d.mkdir(parents=True)
    (d / "agent.yaml").write_text(f"name: {name}\ndescription: helps\ntools: [files]\n")
    (d / "prompt.md").write_text("You help.")
    return d


def _use_agents_dir(home):
    cfg = (
        (home / "config.yaml")
        .read_text()
        .replace("agents_dirs: []", "agents_dirs: [./agents]")
    )
    (home / "config.yaml").write_text(cfg)


def test_f002_new_folder_available_after_reload_without_code_change(fathom_env):
    """Adding a valid folder under an agents directory makes the agent available after a
    reload, with no code change."""
    _use_agents_dir(fathom_env.home)
    (fathom_env.home / "agents").mkdir()
    script(fathom_env, task("help", "c0", agent="helper"), AIMessage("fin0"))
    with FathomSession() as s:
        s.send("t0", "help me")
    miss = next(m for m in tool_messages(fathom_env.model) if m.tool_call_id == "c0")
    assert "helper" in miss.content and "helped" not in miss.content  # not yet known

    _helper_agent(fathom_env.home)
    assert invoke_agents_list_has(fathom_env, "helper")
    fathom_env.model.seen.clear()
    script(
        fathom_env,
        task("help", "c1", agent="helper"),
        AIMessage("helped"),
        AIMessage("fin"),
    )
    with FathomSession() as s:  # a reload
        res = s.send("t1", "help me again")
    assert res.reply == "fin"
    ok = next(m for m in tool_messages(fathom_env.model) if m.tool_call_id == "c1")
    assert "helped" in ok.content


def invoke_agents_list_has(env, name) -> bool:
    r = invoke("agents", "list")
    return r.exit_code == 0 and name in r.stdout


def test_f002_invalid_agent_yaml_is_readable_error_and_isolated(fathom_env):
    """An invalid `agent.yaml` produces a readable error and does not stop the other agents."""
    _use_agents_dir(fathom_env.home)
    _helper_agent(fathom_env.home)
    bad = fathom_env.home / "agents" / "broken"
    bad.mkdir()
    (bad / "agent.yaml").write_text("name: [unclosed\n")
    script(
        fathom_env,
        task("help", "c1", agent="helper"),
        AIMessage("helped"),
        AIMessage("fin"),
    )
    with FathomSession() as s:
        assert [(p.name, bool(msg)) for p, msg in s.agent_errors] == [("broken", True)]
        res = s.send("t1", "help")
    assert res.reply == "fin"
    ok = next(m for m in tool_messages(fathom_env.model) if m.tool_call_id == "c1")
    assert "helped" in ok.content


def test_f002_new_agent_template_passes_validation(tmp_path):
    """`fathom new-agent foo` creates a template that passes validation."""
    d = tmp_path / "agents"
    r = invoke("new-agent", "foo", "--dir", str(d))
    assert r.exit_code == 0, r.output
    result = discover_agents([d])
    assert result.errors == []
    assert [a.name for a in result.agents] == ["foo"]


def test_f002_subagent_questions_reach_user_and_answers_return(fathom_env):
    """A subagent's `## Questions` reach the user and the answers are passed back to it, as
    shown by an end-to-end test with a fake model."""
    script(
        fathom_env,
        task("ingest doc-a", "c1"),
        AIMessage("Report.\n\n## Questions\n- Is Atlas a project?"),
        call("ask_user", {"questions": ["Is Atlas a project?"]}, "q1"),
        # second delegation carries the answer back to the subagent
        task("ingest doc-a; owner says: yes, Atlas is a project", "c2"),
        AIMessage("Filed Atlas as a project."),
        AIMessage("All done."),
    )
    with FathomSession() as s:
        res = s.send("t1", "ingest doc-a")
        assert res.interrupt is not None and res.interrupt.kind == "question"
        assert res.interrupt.payload["questions"] == ["Is Atlas a project?"]
        res2 = s.resume("t1", {"answers": ["yes"]})
    assert res2.interrupt is None and res2.reply == "All done."
    answer = next(m for m in tool_messages(fathom_env.model) if m.tool_call_id == "q1")
    assert "A: yes" in answer.content
    # the answer was visible to the model that re-delegated, and the subagent got it
    sub_seen = [
        m
        for msgs in fathom_env.model.seen
        for m in msgs
        if getattr(m, "type", None) == "human" and "owner says: yes" in str(m.content)
    ]
    assert sub_seen


# ======================================================================
# F-013 Approval policy
# ======================================================================


def _tc(tool="x", source="builtin", agent="librarian", args=None):
    return ToolCall(tool, source, agent, args or {}, None)


def test_f013_tool_with_no_matching_rule_is_ask(cli_env):
    """A tool with no matching rule is set to `ask`."""
    assert Policy("ask", []).decide(_tc("never_heard_of_it")).decision == "ask"
    r = invoke("approvals", "explain", "never_heard_of_it")
    assert r.exit_code == 0 and "ask" in r.stdout and "default" in r.stdout


@pytest.mark.parametrize("order", [0, 1])
def test_f013_equal_specificity_deny_beats_ask_beats_allow(order):
    """When two rules are equally specific, `deny` beats `ask`, and `ask` beats `allow`."""
    for hi, lo in (("deny", "ask"), ("ask", "allow"), ("deny", "allow")):
        rules = [Rule(tool="t", decision=hi), Rule(tool="t", decision=lo)]
        if order:
            rules.reverse()
        assert Policy("allow", rules).decide(_tc("t")).decision == hi


def _always_allow_delete(fathom_env):
    vault = fathom_env.vault
    _write(vault, "wiki/concepts/one.md", "# One\n")
    _write(vault, "wiki/concepts/two.md", "# Two\n")
    Vault(vault).commit("seed")
    script(
        fathom_env,
        call("delete", {"file_path": "/vault/wiki/concepts/one.md"}, "d1"),
        call("delete", {"file_path": "/vault/wiki/concepts/two.md"}, "d2"),
        AIMessage("both gone"),
    )
    with FathomSession() as s:
        res = s.send("t1", "delete both")
        assert res.interrupt is not None and res.interrupt.payload["tool"] == "delete"
        res2 = s.resume("t1", {"type": "always_allow"})
    rules = yaml.safe_load((fathom_env.home / "approvals.yaml").read_text())["rules"]
    assert any(
        r.get("tool") == "delete" and r.get("decision") == "allow" for r in rules
    )
    return res2


def test_f013_always_allow_writes_visible_rule_effective_next_call(fathom_env):
    """ "Always allow" writes a rule that the owner can see, and it applies from the next call.

    Policy with no explicit rule for the tool (it falls to the default `ask`).
    """
    (fathom_env.home / "approvals.yaml").write_text(
        'default: ask\nrules:\n  - {source: builtin, tool: "task|read_file", decision: allow}\n'
    )
    res2 = _always_allow_delete(fathom_env)
    assert res2.interrupt is None and res2.reply == "both gone"
    assert not (fathom_env.vault / "wiki/concepts/one.md").exists()
    assert not (fathom_env.vault / "wiki/concepts/two.md").exists()


def test_f013_always_allow_effective_next_call_with_default_policy(fathom_env):
    """ "Always allow" ... applies from the next call, under the shipped default policy."""
    res2 = _always_allow_delete(
        fathom_env
    )  # default approvals.yaml (has `delete: ask`)
    assert res2.interrupt is None and res2.reply == "both gone"


def test_f013_policy_edit_applies_without_restart(fathom_env):
    """Policy changes apply without a restart."""
    vault = fathom_env.vault
    _write(vault, "wiki/concepts/one.md", "# One\n")
    _write(vault, "wiki/concepts/two.md", "# Two\n")
    Vault(vault).commit("seed")
    policy = fathom_env.home / "approvals.yaml"
    policy.write_text("default: ask\nrules:\n  - {tool: delete, decision: allow}\n")
    script(
        fathom_env,
        call("delete", {"file_path": "/vault/wiki/concepts/one.md"}, "d1"),
        AIMessage("first"),
        call("delete", {"file_path": "/vault/wiki/concepts/two.md"}, "d2"),
        AIMessage("second"),
    )
    with FathomSession() as s:  # one process, one session throughout
        s.send("t1", "delete one")
        assert not (vault / "wiki/concepts/one.md").exists()
        policy.write_text("default: ask\nrules:\n  - {tool: delete, decision: deny}\n")
        s.send("t2", "delete two")
    assert (vault / "wiki/concepts/two.md").exists()
    d2 = next(m for m in tool_messages(fathom_env.model) if m.tool_call_id == "d2")
    assert "Blocked by approval policy" in d2.content


def test_f013_policy_applies_to_orchestrator_and_subagents(fathom_env):
    """The policy applies the same way to the orchestrator, every subagent and calls from Fathom's
    MCP server. (The MCP server is Phase 2; orchestrator and subagents are proven here.)"""
    (fathom_env.home / "approvals.yaml").write_text(
        "default: allow\nrules:\n  - {tool: write_file, decision: deny}\n"
    )
    script(
        fathom_env,
        task("write a", "c1"),
        call(
            "write_file",
            {"file_path": "/vault/wiki/concepts/lib.md", "content": "L"},
            "lw",
        ),
        AIMessage("librarian report"),
        task("write b", "c2", agent="general-purpose"),
        call(
            "write_file",
            {"file_path": "/vault/wiki/concepts/gp.md", "content": "G"},
            "gw",
        ),
        AIMessage("gp report"),
        call(
            "write_file",
            {"file_path": "/vault/wiki/concepts/orch.md", "content": "O"},
            "ow",
        ),
        AIMessage("done"),
    )
    with FathomSession() as s:
        s.send("t1", "write things")
    for rel in ("lib", "gp", "orch"):
        assert not (fathom_env.vault / f"wiki/concepts/{rel}.md").exists()
    msgs = {m.tool_call_id: m for m in tool_messages(fathom_env.model)}
    for cid in ("lw", "gw", "ow"):
        assert "Blocked by approval policy" in msgs[cid].content
    agents = {a["agent"] for a in audit(fathom_env.home) if a["tool"] == "write_file"}
    assert {"librarian", "orchestrator"} <= agents


# ======================================================================
# F-014 Configuration
# ======================================================================


def test_f014_switch_anthropic_to_openai_compatible_is_config_only(
    fathom_env, monkeypatch
):
    """Switching the main profile from Anthropic to an OpenAI-compatible local endpoint needs a
    config change only."""
    monkeypatch.setattr(models, "MODEL_OVERRIDE", None)
    home = fathom_env.home
    set_secret(home, "ANTHROPIC_KEY", "not-a-real-key")
    (home / "config.yaml").write_text(
        f"vault: {fathom_env.vault}\n"
        "models:\n  main: {provider: anthropic, model: claude-sonnet-5-5, api_key_env: ANTHROPIC_KEY}\n"
        "orchestrator:\n  model: main\n  agents_dirs: []\n"
    )
    cfg = load_config(home)
    first = chat_model_for(cfg, "main", Secrets(home))
    assert type(first).__name__ == "ChatAnthropic"

    # the only change: the profile in config.yaml
    (home / "config.yaml").write_text(
        f"vault: {fathom_env.vault}\n"
        "models:\n  main: {provider: openai-compatible, base_url: 'http://localhost:11434/v1', model: qwen3:32b}\n"
        "orchestrator:\n  model: main\n  agents_dirs: []\n"
    )
    cfg = load_config(home)
    second = chat_model_for(cfg, "main", Secrets(home))
    assert isinstance(second, ChatOpenAI)
    assert str(second.openai_api_base).startswith("http://localhost:11434")
    with FathomSession(home):  # the whole agent graph builds on the new profile
        pass


def test_f014_config_check_reports_file_and_line(cli_env):
    """`fathom config check` reports invalid entries with the file and the line."""
    (cli_env.home / "config.yaml").write_text(
        "vault: ~/K\nmodels:\n  main: {provider: anthropic, model: x}\n"
        "orchestrator:\n  model: nope\n",
        encoding="utf-8",
    )
    errs = check_config(cli_env.home)
    assert errs[0].line == 5
    r = invoke("config", "check")
    assert r.exit_code == 1
    assert "config.yaml:5:" in r.stdout


def test_f014_no_command_prints_a_secret_value(cli_env):
    """No command or endpoint ever prints a secret value."""
    secret = "sk-live-TOPSECRET-123"
    r = invoke("secret", "set", "ANTHROPIC_KEY", input=secret + "\n")
    assert r.exit_code == 0
    outputs = [r.output]
    for args in (
        ("config", "show"),
        ("config", "check"),
        ("agents", "list"),
        ("approvals", "list"),
        ("approvals", "explain", "delete"),
    ):
        res = invoke(*args)
        outputs.append(res.output)
    assert all(secret not in o for o in outputs)
    assert "ANTHROPIC_KEY: set" in outputs[1]
    # nor does the audit log, even when a tool is called with a secret argument
    cli_env.model.script.extend(
        [call("search_wiki", {"query": "x", "api_key": secret}, "s1"), AIMessage("ok")]
    )
    assert invoke("ask", "hi").exit_code == 0
    audit_path = cli_env.home / "audit.jsonl"
    assert audit_path.exists() and secret not in audit_path.read_text()
    # the value lives only in .env
    leaks = [
        p
        for p in cli_env.home.rglob("*")
        if p.is_file()
        and p.name != ".env"
        and p.suffix != ".sqlite"
        and secret in p.read_text(errors="ignore")
    ]
    assert leaks == []

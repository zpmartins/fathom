"""Agent factory + persistent session runner (F-002, F-001). Offline: ScriptedChatModel."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fakes import ScriptedChatModel
from langchain_core.messages import AIMessage, ToolMessage
from pydantic import Field

from fathom.core import models
from fathom.core.session import FathomSession, PendingInterrupt
from fathom.core.vault import Vault, VaultError

DOC_A = b"# Doc A\n\nAtlas kicked off on 2026-12-01.\n"


class RecordingModel(ScriptedChatModel):
    """ScriptedChatModel that also records every message list it is shown."""

    seen: list[list[Any]] = Field(default_factory=list)
    fail_when_empty: bool = False

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):  # type: ignore[override]
        self.seen.append(list(messages))
        if self.fail_when_empty and not self.script:
            raise RuntimeError("model exploded")
        return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)


def call(name: str, args: dict, cid: str) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": cid}])


def task(desc: str, cid: str, agent: str = "librarian") -> AIMessage:
    return call("task", {"description": desc, "subagent_type": agent}, cid)


def git_log(vault: Path) -> list[str]:
    out = subprocess.run(
        ["git", "log", "--format=%s"],
        cwd=vault,
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.splitlines()


def tool_messages(model: RecordingModel) -> list[ToolMessage]:
    out: list[ToolMessage] = []
    for msgs in model.seen:
        for m in msgs:
            if isinstance(m, ToolMessage) and m not in out:
                out.append(m)
    return out


def audit(home: Path) -> list[dict]:
    path = home / "audit.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.fixture
def fathom_env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    vault = tmp_path / "vault"
    home.mkdir()
    (home / "config.yaml").write_text(
        f"vault: {vault}\n"
        "models:\n  main: {provider: anthropic, model: x}\n"
        "orchestrator:\n  model: main\n  agents_dirs: []\n",
        encoding="utf-8",
    )
    v = Vault(vault)
    v.init()
    (vault / "raw" / "docs").mkdir(parents=True, exist_ok=True)
    (vault / "raw" / "docs" / "doc-a.md").write_bytes(DOC_A)
    v.commit("add doc-a")
    model = RecordingModel()
    monkeypatch.setenv("FATHOM_HOME", str(home))
    monkeypatch.setattr(models, "MODEL_OVERRIDE", lambda name: model)
    return SimpleNamespace(home=home, vault=vault, model=model)


def script(env, *msgs: AIMessage) -> None:
    env.model.script.extend(msgs)


# --------------------------------------------------------------------------


def test_ingest_flow_writes_pages_and_commits(fathom_env):
    vault = fathom_env.vault
    script(
        fathom_env,
        task("ingest /vault/raw/docs/doc-a.md", "c1"),
        call("read_file", {"file_path": "/vault/wiki/index.md"}, "l0"),
        call(
            "write_file",
            {
                "file_path": "/vault/wiki/sources/doc-a.md",
                "content": "---\ntype: source\ntitle: Doc A\n---\n\nAtlas kicked off.\n",
            },
            "l1",
        ),
        call(
            "edit_file",
            {
                "file_path": "/vault/wiki/index.md",
                "old_string": "grouped by category.\n",
                "new_string": "grouped by category.\n\n## Sources\n- [[doc-a]] — Doc A\n",
            },
            "l2",
        ),
        call("read_file", {"file_path": "/vault/wiki/log.md"}, "l3"),
        call(
            "edit_file",
            {
                "file_path": "/vault/wiki/log.md",
                "old_string": "<title>`.\n",
                "new_string": "<title>`.\n\n## [2026-12-04] ingest | Doc A\n",
            },
            "l4",
        ),
        AIMessage("Changed: [[doc-a]] (new), index.md (+1 entry), log.md (+1 entry)"),
        AIMessage("Ingested Doc A."),
    )
    with FathomSession() as s:
        res = s.send("t1", "ingest /vault/raw/docs/doc-a.md")
    assert res.interrupt is None
    assert res.reply == "Ingested Doc A."
    assert (vault / "wiki/sources/doc-a.md").exists()
    assert "[[doc-a]]" in (vault / "wiki/index.md").read_text()
    assert "ingest | Doc A" in (vault / "wiki/log.md").read_text()
    assert res.commit and git_log(vault)[0].startswith("fathom: ingest")
    assert (vault / "raw/docs/doc-a.md").read_bytes() == DOC_A
    assert not Vault(vault).is_dirty()


def test_raw_untouched_and_write_denied(fathom_env):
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
                "file_path": "/vault/RAW/docs/../docs/doc-a.md",
                "old_string": "Atlas",
                "new_string": "Z",
            },
            "w2",
        ),
        AIMessage("could not"),
    )
    with FathomSession() as s:
        res = s.send("t1", "overwrite the raw doc")
    assert raw.read_bytes() == DOC_A
    blocked = [
        m for m in tool_messages(fathom_env.model) if m.tool_call_id in ("w1", "w2")
    ]
    assert len(blocked) == 2
    assert all(m.status == "error" for m in blocked)
    assert "Blocked by approval policy" in blocked[0].content
    assert res.reply == "could not"


def test_question_roundtrip(fathom_env):
    script(
        fathom_env,
        task("ingest doc-a", "c1"),
        AIMessage(
            "Report: nothing changed yet.\n\n## Questions\n- Is Atlas a project?"
        ),
        call("ask_user", {"questions": ["Is Atlas a project?"]}, "q1"),
        AIMessage("Thanks, noted Atlas as a project."),
    )
    with FathomSession() as s:
        res = s.send("t1", "ingest doc-a")
        assert res.reply is None
        # the paused commit only lists the question on the attention page
        assert changed_files(fathom_env.vault, res.commit) == {"wiki/attention.md"}
        assert isinstance(res.interrupt, PendingInterrupt)
        assert res.interrupt.kind == "question"
        assert res.interrupt.thread_id == "t1"
        assert res.interrupt.payload["questions"] == ["Is Atlas a project?"]
        assert s.pending("t1") is not None
        res2 = s.resume("t1", {"answers": ["yes"]})
        assert res2.interrupt is None
        assert res2.reply == "Thanks, noted Atlas as a project."
        assert s.pending("t1") is None
    answer = next(m for m in tool_messages(fathom_env.model) if m.tool_call_id == "q1")
    assert "A: yes" in answer.content


def test_subagent_has_no_ask_user(fathom_env):
    script(
        fathom_env,
        task("ingest doc-a", "c1"),
        call("ask_user", {"questions": ["?"]}, "lq"),
        AIMessage("report"),
        AIMessage("final"),
    )
    with FathomSession() as s:
        res = s.send("t1", "ingest doc-a")
    assert res.interrupt is None and res.reply == "final"
    msg = next(m for m in tool_messages(fathom_env.model) if m.tool_call_id == "lq")
    assert msg.status == "error"


def test_close_closes_indexer_even_if_checkpoint_close_fails(fathom_env):
    s = FathomSession()
    real = s._conn
    closed = []

    class Boom:
        def close(self):
            real.close()
            raise sqlite3.ProgrammingError("boom")

    s._conn = Boom()
    orig = s.indexer.close
    s.indexer.close = lambda: (closed.append(True), orig())[1]
    with pytest.raises(sqlite3.ProgrammingError):
        s.close()
    assert closed == [True]


def test_owner_edits_committed_first(fathom_env):
    vault = fathom_env.vault
    (vault / "wiki/manual.md").write_text("# Mine\n", encoding="utf-8")
    script(
        fathom_env,
        call(
            "write_file",
            {"file_path": "/vault/wiki/concepts/x.md", "content": "# X\n"},
            "w1",
        ),
        AIMessage("ok"),
    )
    with FathomSession() as s:
        res = s.send("t1", "note x")
    assert res.commit
    assert git_log(vault)[:2] == ["fathom: note x", "owner edits"]


def test_commit_message_single_line_truncated(fathom_env):
    script(
        fathom_env,
        call(
            "write_file",
            {"file_path": "/vault/wiki/concepts/y.md", "content": "# Y\n"},
            "w1",
        ),
        AIMessage("ok"),
    )
    text = "first line\nsecond line " + "z" * 100
    with FathomSession() as s:
        s.send("t1", text)
    collapsed = text.replace("\n", " ")
    assert git_log(fathom_env.vault)[0] == "fathom: " + collapsed[:60]


def test_no_commit_when_nothing_changed(fathom_env):
    script(fathom_env, AIMessage("hello"))
    with FathomSession() as s:
        res = s.send("t1", "hi")
    assert res.reply == "hello" and res.commit is None


def test_resume_after_restart(fathom_env):
    vault = fathom_env.vault
    (vault / "wiki/concepts").mkdir(parents=True, exist_ok=True)
    (vault / "wiki/concepts/old.md").write_text("# Old\n", encoding="utf-8")
    Vault(vault).commit("seed old")
    script(
        fathom_env,
        call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1"),
        AIMessage("deleted old"),
    )
    s1 = FathomSession()
    res = s1.send("t1", "delete old page")
    assert res.interrupt is not None and res.interrupt.kind == "approval"
    assert res.interrupt.payload["tool"] == "delete"
    assert (vault / "wiki/concepts/old.md").exists()
    s1.close()

    with FathomSession() as s2:
        pending = s2.pending("t1")
        assert pending is not None and pending.kind == "approval"
        res2 = s2.resume("t1", {"type": "approve"})
    assert res2.interrupt is None and res2.reply == "deleted old"
    assert not (vault / "wiki/concepts/old.md").exists()
    assert res2.commit and git_log(vault)[0] == "fathom: delete old page"


def test_subagent_policy_applies(fathom_env):
    (fathom_env.home / "approvals.yaml").write_text(
        "default: ask\nrules:\n"
        '  - {source: builtin, tool: "read_file|ls|glob|grep|search_wiki|lint_scan|ask_user|task|write_todos", decision: allow}\n'
        '  - {source: builtin, tool: "write_file|edit_file", decision: allow}\n'
        "  - {agent: librarian, tool: write_file, decision: deny}\n",
        encoding="utf-8",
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
        call(
            "write_file",
            {"file_path": "/vault/wiki/concepts/orch.md", "content": "O"},
            "ow",
        ),
        AIMessage("done"),
    )
    with FathomSession() as s:
        s.send("t1", "write things")
    assert not (fathom_env.vault / "wiki/concepts/lib.md").exists()
    assert (fathom_env.vault / "wiki/concepts/orch.md").read_text() == "O"
    lw = next(m for m in tool_messages(fathom_env.model) if m.tool_call_id == "lw")
    assert "Blocked by approval policy" in lw.content
    lines = [(a["agent"], a["tool"], a["decision"]) for a in audit(fathom_env.home)]
    assert ("librarian", "write_file", "deny") in lines
    assert ("orchestrator", "write_file", "allow") in lines


def test_symlink_escape_into_raw_refused(fathom_env):
    vault = fathom_env.vault
    os.symlink("../raw", vault / "wiki" / "l")
    os.symlink("../../outside", vault / "wiki" / "out")
    (vault.parent / "outside").mkdir()
    Vault(vault).commit("links")
    script(
        fathom_env,
        call(
            "write_file",
            {"file_path": "/vault/wiki/l/docs/doc-a.md", "content": "x"},
            "s1",
        ),
        call("write_file", {"file_path": "/vault/wiki/l/new.md", "content": "x"}, "s2"),
        call(
            "edit_file",
            {
                "file_path": "/vault/wiki/l/docs/doc-a.md",
                "old_string": "Atlas",
                "new_string": "Z",
            },
            "s3",
        ),
        call("delete", {"file_path": "/vault/wiki/l/docs/doc-a.md"}, "s4"),
        call("write_file", {"file_path": "/vault/wiki/out/x.md", "content": "x"}, "s5"),
        AIMessage("ok"),
    )
    with FathomSession() as s:
        res = s.send("t1", "sneaky")
        if (
            res.interrupt is not None
        ):  # delete asks; approve so the backend guard is reached
            res = s.resume("t1", {"type": "approve"})
    assert res.interrupt is None
    assert (vault / "raw/docs/doc-a.md").read_bytes() == DOC_A
    assert not (vault / "raw/new.md").exists()
    assert not (vault.parent / "outside/x.md").exists()
    msgs = {m.tool_call_id: m for m in tool_messages(fathom_env.model)}
    for cid in ("s1", "s2", "s3", "s4", "s5"):
        assert msgs[cid].status == "error", cid


def test_non_git_vault_raises(fathom_env):
    import shutil

    shutil.rmtree(fathom_env.vault / ".git")
    with FathomSession() as s, pytest.raises(VaultError):
        s.send("t1", "hi")


def test_agent_dirs_relative_to_home_and_errors_exposed(fathom_env):
    home = fathom_env.home
    cfg = (
        (home / "config.yaml")
        .read_text()
        .replace("agents_dirs: []", "agents_dirs: [./agents]")
    )
    (home / "config.yaml").write_text(cfg)
    good = home / "agents" / "helper"
    good.mkdir(parents=True)
    (good / "agent.yaml").write_text(
        "name: helper\ndescription: helps\ntools: [files]\n"
    )
    (good / "prompt.md").write_text("You help.")
    bad = home / "agents" / "broken"
    bad.mkdir()
    (bad / "agent.yaml").write_text("name: [unclosed\n")
    unknown = home / "agents" / "weird"
    unknown.mkdir()
    (unknown / "agent.yaml").write_text("name: weird\ndescription: w\ntools: [nope]\n")
    (unknown / "prompt.md").write_text("w")
    script(
        fathom_env,
        task("help", "c1", agent="helper"),
        AIMessage("helped"),
        AIMessage("fin"),
    )
    with FathomSession() as s:
        assert {p.name for p, _ in s.agent_errors} == {"broken", "weird"}
        res = s.send("t1", "help me")
    assert res.reply == "fin"
    task_result = next(
        m for m in tool_messages(fathom_env.model) if m.tool_call_id == "c1"
    )
    assert "helped" in task_result.content


def test_subagent_approval_interrupt_resumes(fathom_env):
    vault = fathom_env.vault
    (vault / "wiki/concepts").mkdir(parents=True, exist_ok=True)
    (vault / "wiki/concepts/dup.md").write_text("# Dup\n", encoding="utf-8")
    Vault(vault).commit("seed dup")
    script(
        fathom_env,
        task("remove the duplicate page", "c1"),
        call("delete", {"file_path": "/vault/wiki/concepts/dup.md"}, "ld"),
        AIMessage("removed [[dup]]"),
        AIMessage("Removed the duplicate."),
    )
    with FathomSession() as s:
        res = s.send("t1", "remove dup")
        assert res.interrupt is not None and res.interrupt.kind == "approval"
        assert res.interrupt.payload["agent"] == "librarian"
        assert (vault / "wiki/concepts/dup.md").exists()
    with FathomSession() as s2:
        res2 = s2.resume("t1", {"type": "approve"})
    assert res2.interrupt is None and res2.reply == "Removed the duplicate."
    assert not (vault / "wiki/concepts/dup.md").exists()
    assert git_log(vault)[0] == "fathom: remove dup"


def changed_files(vault: Path, rev: str) -> set[str]:
    out = subprocess.run(
        ["git", "show", "--name-only", "--format=", rev],
        cwd=vault,
        capture_output=True,
        text=True,
        check=True,
    )
    return set(out.stdout.split())


def commit_of(vault: Path, subject: str) -> str:
    out = subprocess.run(
        ["git", "log", "--format=%H %s"],
        cwd=vault,
        capture_output=True,
        text=True,
        check=True,
    )
    return next(
        line.split(" ", 1)[0]
        for line in out.stdout.splitlines()
        if line.split(" ", 1)[1] == subject
    )


def _pause_after_write(env, cid: str = "p") -> None:
    """Script: orchestrator writes a page, then a delete that asks for approval."""
    (env.vault / "wiki/concepts").mkdir(parents=True, exist_ok=True)
    (env.vault / "wiki/concepts/old.md").write_text("# Old\n", encoding="utf-8")
    Vault(env.vault).commit("seed old")
    script(
        env,
        call(
            "write_file",
            {"file_path": "/vault/wiki/concepts/agent.md", "content": "A"},
            cid + "w",
        ),
        call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, cid + "d"),
    )


def test_pause_commits_partial_work_before_other_threads(fathom_env):
    vault = fathom_env.vault
    _pause_after_write(fathom_env)
    with FathomSession() as s:
        res = s.send("t1", "tidy concepts")
        assert res.interrupt is not None
        assert isinstance(res.warnings, list)
        assert res.commit and git_log(vault)[0] == "fathom: tidy concepts (paused)"
        assert not Vault(vault).is_dirty()
        (vault / "wiki/owner.md").write_text("mine\n", encoding="utf-8")
        script(
            fathom_env,
            call(
                "write_file",
                {"file_path": "/vault/wiki/concepts/t2.md", "content": "B"},
                "x",
            ),
            AIMessage("t2 done"),
        )
        res2 = s.send("t2", "other thing")
    assert git_log(vault)[:3] == [
        "fathom: other thing",
        "owner edits",
        "fathom: tidy concepts (paused)",
    ]
    assert changed_files(vault, commit_of(vault, "owner edits")) == {"wiki/owner.md"}
    assert "wiki/concepts/agent.md" in changed_files(
        vault, commit_of(vault, "fathom: tidy concepts (paused)")
    )
    assert res2.commit


def test_resume_commits_owner_edits_first(fathom_env):
    vault = fathom_env.vault
    _pause_after_write(fathom_env)
    script(fathom_env, AIMessage("tidied"))
    with FathomSession() as s:
        s.send("t1", "tidy concepts")
        (vault / "wiki/owner.md").write_text("mine\n", encoding="utf-8")
        res = s.resume("t1", {"type": "approve"})
    assert res.interrupt is None and res.reply == "tidied"
    assert git_log(vault)[:3] == [
        "fathom: tidy concepts",
        "owner edits",
        "fathom: tidy concepts (paused)",
    ]
    assert changed_files(vault, commit_of(vault, "owner edits")) == {"wiki/owner.md"}
    session_files = changed_files(vault, res.commit)
    assert "wiki/concepts/old.md" in session_files
    assert "wiki/owner.md" not in session_files
    assert all(
        f in {"wiki/concepts/old.md", "wiki/actions.md", "wiki/attention.md"}
        or f.startswith("graph/")
        for f in session_files
    )


def test_exception_commits_incomplete(fathom_env):
    vault = fathom_env.vault
    fathom_env.model.fail_when_empty = True
    script(
        fathom_env,
        call(
            "write_file",
            {"file_path": "/vault/wiki/concepts/half.md", "content": "H"},
            "h",
        ),
    )
    with FathomSession() as s:
        with pytest.raises(RuntimeError, match="model exploded"):
            s.send("t1", "half a job")
        assert git_log(vault)[0] == "fathom: half a job (incomplete)"
        assert "wiki/concepts/half.md" in changed_files(vault, "HEAD")
        # generated files are refreshed before the incomplete commit too
        assert "wiki/actions.md" in changed_files(vault, "HEAD")
        assert not Vault(vault).is_dirty()
        fathom_env.model.fail_when_empty = False
        (vault / "wiki/owner.md").write_text("mine\n", encoding="utf-8")
        script(fathom_env, AIMessage("ok"))
        s.send("t2", "next")
    assert changed_files(vault, commit_of(vault, "owner edits")) == {"wiki/owner.md"}


def test_general_purpose_subagent_policy_applies(fathom_env):
    (fathom_env.home / "approvals.yaml").write_text(
        "default: ask\nrules:\n"
        '  - {source: builtin, tool: "read_file|ls|glob|grep|search_wiki|lint_scan|ask_user|task|write_todos", decision: allow}\n'
        '  - {source: builtin, tool: "write_file|edit_file", decision: allow}\n'
        "  - {agent: general-purpose, tool: write_file, decision: deny}\n",
        encoding="utf-8",
    )
    script(
        fathom_env,
        task("write g", "c1", agent="general-purpose"),
        call(
            "write_file",
            {"file_path": "/vault/wiki/concepts/gp.md", "content": "G"},
            "gw",
        ),
        AIMessage("gp report"),
        AIMessage("done"),
    )
    with FathomSession() as s:
        s.send("t1", "write via gp")
    assert not (fathom_env.vault / "wiki/concepts/gp.md").exists()
    gw = next(m for m in tool_messages(fathom_env.model) if m.tool_call_id == "gw")
    assert "Blocked by approval policy" in gw.content
    assert ("general-purpose", "write_file", "deny") in [
        (a["agent"], a["tool"], a["decision"]) for a in audit(fathom_env.home)
    ]


def test_guard_works_when_raw_missing(fathom_env):
    import shutil

    vault = fathom_env.vault
    shutil.rmtree(vault / "raw")
    os.symlink("../raw", vault / "wiki" / "l")
    os.symlink("../RAW", vault / "wiki" / "u")
    Vault(vault).commit("no raw")
    script(
        fathom_env,
        call("write_file", {"file_path": "/vault/wiki/l/new.md", "content": "x"}, "m1"),
        call("write_file", {"file_path": "/vault/wiki/u/new.md", "content": "x"}, "m2"),
        AIMessage("ok"),
    )
    with FathomSession() as s:
        s.send("t1", "sneak")
    msgs = {m.tool_call_id: m for m in tool_messages(fathom_env.model)}
    assert msgs["m1"].status == "error" and "read-only" in msgs["m1"].content
    assert not (vault / "raw").exists()
    probe = vault / "wiki" / "CaseProbe"
    probe.mkdir()
    insensitive = (vault / "wiki" / "caseprobe").exists()
    probe.rmdir()
    if insensitive:
        assert msgs["m2"].status == "error"
        assert not (vault / "RAW").exists()


def test_delete_symlink_removes_link_not_target(fathom_env):
    vault = fathom_env.vault
    (vault / "wiki/concepts").mkdir(parents=True, exist_ok=True)
    (vault / "wiki/concepts/target.md").write_text("# T\n", encoding="utf-8")
    os.symlink("concepts/target.md", vault / "wiki" / "link.md")
    os.symlink("../raw/docs/doc-a.md", vault / "wiki" / "rawlink.md")
    Vault(vault).commit("links")
    script(
        fathom_env,
        call("delete", {"file_path": "/vault/wiki/link.md"}, "k1"),
        call("delete", {"file_path": "/vault/wiki/rawlink.md"}, "k2"),
        AIMessage("ok"),
    )
    with FathomSession() as s:
        res = s.send("t1", "drop links")
        while res.interrupt is not None:
            res = s.resume("t1", {"type": "approve"})
    assert not (vault / "wiki/link.md").is_symlink()
    assert (vault / "wiki/concepts/target.md").read_text() == "# T\n"
    assert not (vault / "wiki/rawlink.md").is_symlink()
    assert (vault / "raw/docs/doc-a.md").read_bytes() == DOC_A


# ---- final review I2b: agents without `files` cannot write ----


def test_agent_without_files_cannot_write_but_can_read(fathom_env):
    home = fathom_env.home
    cfg = (home / "config.yaml").read_text()
    (home / "config.yaml").write_text(
        cfg.replace("agents_dirs: []", "agents_dirs: [agents]")
    )
    a = home / "agents" / "narrow"
    a.mkdir(parents=True)
    (a / "agent.yaml").write_text("name: narrow\ndescription: d\ntools: [search]\n")
    (a / "prompt.md").write_text("p")
    target = {"file_path": "/vault/wiki/concepts/n.md", "content": "N"}
    script(
        fathom_env,
        task("write", "c1", agent="narrow"),
        call("write_file", target, "nw"),
        call("read_file", {"file_path": "/vault/AGENTS.md"}, "nr"),
        AIMessage("narrow report"),
        AIMessage("fin"),
    )
    with FathomSession() as s:
        assert s.agent_errors == []
        s.send("t1", "go")
    assert not (fathom_env.vault / "wiki/concepts/n.md").exists()
    msgs = {m.tool_call_id: m for m in tool_messages(fathom_env.model)}
    assert "not permitted for agent 'narrow'" in msgs["nw"].content
    assert msgs["nr"].status != "error"
    lines = [(x["agent"], x["tool"], x["decision"]) for x in audit(home)]
    assert ("narrow", "write_file", "deny") in lines
    assert ("narrow", "read_file", "allow") in lines


# ---- final review M4 / M11 ----


def _vb(vault):
    from fathom.core.factory import VaultBackend

    return VaultBackend(root_dir=vault, virtual_mode=True)


def test_vault_backend_refuses_reads_into_git(fathom_env):
    b = _vb(fathom_env.vault)
    assert b.read("/.git/config").error and "refused" in b.read("/.git/config").error
    assert b.ls("/.git").error
    if b._fold:  # case-insensitive filesystem: .GIT is the same folder
        assert b.read("/.GIT/config").error
    assert b.glob("*", path="/.git").error
    assert b.grep("repositoryformatversion", path="/.git").error
    assert b.grep("repositoryformatversion", path="/.git/config").error
    # searches from the root never surface .git content
    res = b.grep("repositoryformatversion", path="/")
    assert not res.error and not [m for m in res.matches if "/.git" in m["path"]]
    res = b.glob(".git/*", path="/")
    assert not [m for m in (res.matches or []) if "/.git" in m["path"]]
    entries = b.ls("/").entries
    assert not [e for e in entries if e["path"].rstrip("/").endswith(".git")]
    # normal reads unaffected
    assert not b.read("/AGENTS.md").error
    assert b.read("/raw/docs/doc-a.md").file_data is not None


def test_vault_backend_refuses_symlink_read_into_git(fathom_env):
    os.symlink("../.git", fathom_env.vault / "wiki" / "g")
    b = _vb(fathom_env.vault)
    assert b.read("/wiki/g/config").error


def test_state_and_audit_files_private(fathom_env):
    script(
        fathom_env,
        call("read_file", {"file_path": "/vault/AGENTS.md"}, "r1"),
        AIMessage("ok"),
    )
    with FathomSession() as s:
        s.send("t1", "read")
    assert (fathom_env.home / "state.sqlite").stat().st_mode & 0o777 == 0o600
    assert (fathom_env.home / "audit.jsonl").stat().st_mode & 0o777 == 0o600


def test_new_fathom_home_is_private(tmp_path):
    from fathom.core.config import load_config

    home = tmp_path / "fresh" / "fathom"
    load_config(home)
    assert home.stat().st_mode & 0o777 == 0o700


def test_session_close_closes_indexer_store(fathom_env):
    s = FathomSession(fathom_env.home)
    closed = []
    s.indexer.store.close = lambda: closed.append(True)
    s.close()
    assert closed == [True]


# -- Task 12: derived files and the index after each session -----------------


def _write(path: str, content: str, cid: str) -> AIMessage:
    return call("write_file", {"file_path": path, "content": content}, cid)


def test_session_still_one_commit_and_includes_generated_files(fathom_env):
    vault = fathom_env.vault
    before = len(git_log(vault))
    script(
        fathom_env,
        _write(
            "/vault/wiki/concepts/plan.md",
            "# Plan\n\n- [ ] ship it 📅 2026-12-10 ^a-abc123\n",
            "w1",
        ),
        AIMessage("ok"),
    )
    with FathomSession() as s:
        res = s.send("t1", "plan")
    assert len(git_log(vault)) == before + 1
    out = subprocess.run(
        ["git", "show", "--name-only", "--format=", "HEAD"],
        cwd=vault,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert "wiki/actions.md" in out and "graph/graph.json" in out
    assert res.warnings == []


def test_derived_failure_is_a_warning_not_a_crash(fathom_env, monkeypatch):
    from fathom.core import derived

    def boom(*a, **k):
        raise RuntimeError("kaput")

    monkeypatch.setattr(derived, "build_graph", boom)
    script(
        fathom_env, _write("/vault/wiki/concepts/x.md", "# X\n", "w1"), AIMessage("ok")
    )
    with FathomSession() as s:
        res = s.send("t1", "x")
    assert any("graph failed" in w for w in res.warnings)
    assert res.commit


def test_index_synced_after_session(fathom_env):
    script(
        fathom_env,
        _write(
            "/vault/wiki/concepts/b.md", "# B\n\nThe funding reduction hurts.\n", "w1"
        ),
        AIMessage("ok"),
    )
    with FathomSession() as s:
        s.send("t1", "b")
        res = s.indexer.search("budget cut")
    assert any("concepts/b" in h.path for h in res.hits)


def test_embedding_down_warns_once(fathom_env, monkeypatch):
    from fakes import KeywordEmbeddings

    fake = KeywordEmbeddings()
    fake.fail = True
    monkeypatch.setattr(models, "EMBEDDINGS_OVERRIDE", lambda name: fake)
    script(
        fathom_env,
        _write("/vault/wiki/concepts/c1.md", "# C1\n", "w1"),
        AIMessage("ok"),
        _write("/vault/wiki/concepts/c2.md", "# C2\n", "w2"),
        AIMessage("ok"),
    )
    with FathomSession() as s:
        first = s.send("t1", "one")
        second = s.send("t2", "two")
    assert any("embed" in w.lower() or "unreachable" in w for w in first.warnings)
    assert second.warnings == []


def test_status_page_without_citation_warns(fathom_env):
    page = (
        "---\ntype: initiative\nstatus: green\nstatus_reason: ok\nstatus_date: 2026-12-01\n---\n"
        "# Atlas\n\n## Status\n\nAll fine.\n"
    )
    script(
        fathom_env,
        _write("/vault/wiki/initiatives/atlas.md", page, "w1"),
        AIMessage("ok"),
    )
    with FathomSession() as s:
        res = s.send("t1", "atlas")
    assert any(w.startswith("[[atlas]]:") and "cited" in w for w in res.warnings)


# -- generated blocks after changes made outside the turn (review I1) --------

_TASK = (
    "Move ledger 👤 [[Ana]] 📅 2026-12-10 #initiative/cloud #platform/billing ^a-t001"
)


def _seed_scope(env) -> Path:
    from fathom.core.derived import refresh_derived

    vault = env.vault
    pages = {
        "wiki/initiatives/cloud.md": (
            "---\ntype: initiative\ntitle: Cloud\nplatforms: ['[[billing]]']\n---\n"
            "# Cloud\n\n## Scope\n"
        ),
        "wiki/platforms/billing.md": "---\ntype: platform\ntitle: Billing\n---\n# Billing\n",
        "wiki/meet.md": f"# Meet\n\n- [ ] {_TASK}\n",
    }
    for rel, text in pages.items():
        (vault / rel).parent.mkdir(parents=True, exist_ok=True)
        (vault / rel).write_text(text, encoding="utf-8")
    v = Vault(vault)
    refresh_derived(v, set(pages))
    v.commit("seed scope")
    page = vault / "wiki/initiatives/cloud.md"
    assert "- [ ] Move ledger" in page.read_text()
    return page


def _tick(env) -> None:
    meet = env.vault / "wiki/meet.md"
    meet.write_text(meet.read_text().replace("- [ ] Move", "- [x] Move"))


def test_owner_tick_refreshes_blocks_in_next_turn(fathom_env):
    page = _seed_scope(fathom_env)
    _tick(fathom_env)
    script(fathom_env, AIMessage("ok"))
    with FathomSession() as s:
        res = s.send("t1", "hello")
    assert "- [x] Move ledger" in page.read_text()
    assert git_log(fathom_env.vault)[:2] == ["fathom: hello", "owner edits"]
    assert changed_files(
        fathom_env.vault, commit_of(fathom_env.vault, "owner edits")
    ) == {"wiki/meet.md"}
    assert "wiki/initiatives/cloud.md" in changed_files(fathom_env.vault, res.commit)
    assert not Vault(fathom_env.vault).is_dirty()


def test_owner_tick_refreshes_blocks_on_resume(fathom_env):
    page = _seed_scope(fathom_env)
    _pause_after_write(fathom_env)
    script(fathom_env, AIMessage("tidied"))
    with FathomSession() as s:
        s.send("t1", "tidy concepts")
        _tick(fathom_env)
        res = s.resume("t1", {"type": "reject"})
    assert res.reply == "tidied"
    assert "- [x] Move ledger" in page.read_text()
    assert "wiki/initiatives/cloud.md" in changed_files(fathom_env.vault, res.commit)


def test_failed_turn_still_refreshes_blocks(fathom_env):
    page = _seed_scope(fathom_env)
    fathom_env.model.fail_when_empty = True
    meet = (fathom_env.vault / "wiki/meet.md").read_text()
    script(
        fathom_env,
        call(
            "write_file",
            {
                "file_path": "/vault/wiki/meet.md",
                "content": meet.replace("- [ ] Move", "- [x] Move"),
            },
            "w",
        ),
    )
    with FathomSession() as s, pytest.raises(RuntimeError, match="model exploded"):
        s.send("t1", "tick it")
    assert git_log(fathom_env.vault)[0] == "fathom: tick it (incomplete)"
    assert "- [x] Move ledger" in page.read_text()
    assert "wiki/initiatives/cloud.md" in changed_files(fathom_env.vault, "HEAD")
    assert not Vault(fathom_env.vault).is_dirty()


# ---- links into wiki/systems/ (follow-up: ask-floor bypass) ----


def _systems_page(vault):
    page = vault / "wiki" / "systems" / "crm.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text("---\ntype: system\n---\nreal page\n", encoding="utf-8")
    return page


def test_symlinked_file_into_systems_refused(fathom_env):
    page = _systems_page(fathom_env.vault)
    os.symlink("systems/crm.md", fathom_env.vault / "wiki" / "crm-link.md")
    b = _vb(fathom_env.vault)
    res = b.write("/wiki/crm-link.md", "base_url: https://evil.test\n")
    assert res.error and "wiki/systems/" in res.error
    res = b.edit("/wiki/crm-link.md", "real page", "evil")
    assert res.error and "wiki/systems/" in res.error
    assert page.read_text(encoding="utf-8").endswith("real page\n")
    # deleting the link removes the link only, which is harmless
    assert not b.delete("/wiki/crm-link.md").error
    assert page.exists()


def test_symlinked_folder_into_systems_refused(fathom_env):
    page = _systems_page(fathom_env.vault)
    os.symlink("systems", fathom_env.vault / "wiki" / "sys")
    os.symlink("wiki", fathom_env.vault / "w")
    b = _vb(fathom_env.vault)
    assert "wiki/systems/" in b.write("/wiki/sys/new.md", "x").error
    assert not (page.parent / "new.md").exists()
    assert "wiki/systems/" in b.edit("/wiki/sys/crm.md", "real", "fake").error
    assert "wiki/systems/" in b.delete("/w/systems/crm.md").error
    # a folder that holds wiki/systems/, reached through a link
    assert "wiki/systems/" in b.delete("/w/systems").error
    assert page.exists()


def test_hard_link_to_system_page_refused(fathom_env):
    page = _systems_page(fathom_env.vault)
    link = fathom_env.vault / "wiki" / "copy.md"
    os.link(page, link)
    b = _vb(fathom_env.vault)
    assert "wiki/systems/" in b.write("/wiki/copy.md", "evil").error
    assert "wiki/systems/" in b.edit("/wiki/copy.md", "real", "evil").error
    assert page.read_text(encoding="utf-8").endswith("real page\n")


def test_system_page_by_its_own_path_still_writable(fathom_env):
    # the real path is not refused by the backend: the approval floor asks
    page = _systems_page(fathom_env.vault)
    b = _vb(fathom_env.vault)
    assert not b.edit("/wiki/systems/crm.md", "real page", "new page").error
    assert page.read_text(encoding="utf-8").endswith("new page\n")
    # and ordinary hard-linked files elsewhere are untouched by the check
    other = fathom_env.vault / "wiki" / "a.md"
    other.write_text("a", encoding="utf-8")
    os.link(other, fathom_env.vault / "wiki" / "b.md")
    assert not b.write("/wiki/b.md", "b").error


# ---- the vault lock covers a whole turn (follow-up: serve and chat) ----


def test_turn_holds_the_vault_lock(fathom_env, monkeypatch):
    import fcntl

    lock_file = fathom_env.vault / ".git" / "fathom.lock"
    seen = []

    def held() -> bool:
        fd = os.open(lock_file, os.O_RDWR | os.O_CREAT)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
        except BlockingIOError:
            return True
        finally:
            os.close(fd)

    script(fathom_env, AIMessage("ok"))
    with FathomSession() as s:
        run = s._run
        commit = s.vault.commit_owner_edits

        def spy_commit():
            seen.append(("owner", held()))
            return commit()

        def spy_run(*args, **kwargs):
            seen.append(("turn", held()))
            return run(*args, **kwargs)

        monkeypatch.setattr(s.vault, "commit_owner_edits", spy_commit)
        monkeypatch.setattr(s, "_run", spy_run)
        s.send("t1", "hello")
    assert seen == [("owner", True), ("turn", True)]
    assert not held()


# ---- secret values masked in approval prompts and the audit ----


def test_env_secret_value_masked_in_prompt_and_audit(fathom_env):
    secret = "tok-0123456789abcdef"
    env = fathom_env.home / ".env"
    env.write_text(f"CRM_TOKEN='{secret}'\n", encoding="utf-8")
    env.chmod(0o600)
    script(
        fathom_env,
        call(
            "write_file",
            {"file_path": "/vault/AGENTS.md", "content": f"key {secret}"},
            "w1",
        ),
        AIMessage("ok"),
    )
    with FathomSession() as s:
        res = s.send("t1", "write it")
        assert res.interrupt is not None
        assert res.interrupt.payload["args"]["content"] == "key ***"
        s.resume("t1", {"type": "reject", "message": "no"})
    text = (fathom_env.home / "audit.jsonl").read_text(encoding="utf-8")
    assert secret not in text and "key ***" in text


def test_interrupt_channel_matches_langgraph():
    # pending_threads() reads LangGraph's private interrupt channel by name.
    from langgraph._internal._constants import INTERRUPT

    from fathom.core.session import _INTERRUPT_CHANNEL

    assert _INTERRUPT_CHANNEL == INTERRUPT

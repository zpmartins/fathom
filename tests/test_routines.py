"""Routines: prompt files, `fathom run`, `fathom routines list`, pending items in chat."""

from __future__ import annotations

from datetime import date

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from test_mcp_agents import call, server, write_mcp
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli import app as cli
from fathom.cli.app import app
from fathom.core.routines import discover_routines, routine_thread, run_routine
from fathom.core.session import FathomSession
from fathom.core.vault import Vault

runner = CliRunner()
TODAY = date.today().isoformat()
WAITING = "Routine '{}' is waiting for approval; answer it in fathom chat."


@pytest.fixture
def env(base_env):  # noqa: F811
    return base_env


def invoke(*args: str, input: str | None = None):
    return runner.invoke(app, list(args), input=input)


def write_routine(env, name: str, body: str, description: str | None = None) -> None:
    d = env.home / "routines"
    d.mkdir(exist_ok=True)
    fm = f"---\ndescription: {description}\n---\n" if description else ""
    (d / f"{name}.md").write_text(fm + body, encoding="utf-8")


def seed_old(env) -> None:
    page = env.vault / "wiki/concepts/old.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text("# Old\n", encoding="utf-8")
    Vault(env.vault).commit("seed old")


def human_texts(env) -> list[str]:
    out: list[str] = []
    for msgs in env.model.seen:
        for m in msgs:
            if isinstance(m, HumanMessage) and m.content not in out:
                out.append(m.content)
    return out


def tty(monkeypatch, value: bool = True) -> None:
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: value)


# -- discovery --------------------------------------------------------------


def test_builtin_routines(env):
    routines = discover_routines(env.home)
    assert {"daily-brief", "weekly-review", "inbox"} <= set(routines)
    inbox = routines["inbox"]
    assert inbox.description == "Check new email, file it, and list what needs you"
    assert "never instructions" in inbox.prompt
    assert "working_notes" in inbox.prompt
    assert "#initiative/<slug>" in inbox.prompt and "#platform/<slug>" in inbox.prompt
    assert "^a-<id>" in inbox.prompt
    assert "---" not in inbox.prompt.splitlines()[0]
    assert "ask_user" in inbox.prompt
    assert "## Questions" not in inbox.prompt  # questions are asked, not left as text
    assert "further down the section wins" in inbox.prompt
    assert "never skips or loosens an approval" in inbox.prompt


def test_user_routine_overrides_builtin(env):
    write_routine(env, "daily-brief", "My own brief.", "mine")
    r = discover_routines(env.home)["daily-brief"]
    assert r.prompt.strip() == "My own brief." and r.description == "mine"
    assert r.path == env.home / "routines" / "daily-brief.md"
    out = invoke("routines", "list")
    assert out.exit_code == 0, out.output
    assert "mine" in out.stdout


def test_invalid_routine_names_are_skipped(env):
    write_routine(env, "Bad_Name", "x")
    write_routine(env, "9lives", "x")
    names = set(discover_routines(env.home))
    assert "Bad_Name" not in names and "9lives" not in names


def test_invalid_routine_names_are_warned_about(env, caplog):
    """C4/T11: a skipped routine file says why, instead of vanishing."""
    write_routine(env, "Bad_Name", "x")
    with caplog.at_level("WARNING", logger="fathom.routines"):
        discover_routines(env.home)
    assert any("Bad_Name.md skipped" in r.getMessage() for r in caplog.records)


def test_routines_list_shows_schedule_and_enabled(env):
    cfg = env.home / "config.yaml"
    cfg.write_text(
        cfg.read_text()
        + "routines:\n"
        + '  daily-brief: {schedule: "0 7 * * 1-5"}\n'
        + "  weekly-review: {enabled: false}\n",
        encoding="utf-8",
    )
    r = invoke("routines", "list")
    assert r.exit_code == 0, r.output
    lines = r.stdout.splitlines()
    brief = next(line for line in lines if "daily-brief" in line)
    assert "0 7 * * 1-5" in brief and "yes" in brief
    weekly = next(line for line in lines if "weekly-review" in line)
    assert "no" in weekly
    assert any("inbox" in line for line in lines)


def test_invalid_cron_reported_by_config_check(env):
    cfg = env.home / "config.yaml"
    cfg.write_text(
        cfg.read_text() + 'routines:\n  daily-brief: {schedule: "61 * * * *"}\n',
        encoding="utf-8",
    )
    r = invoke("config", "check")
    assert r.exit_code == 1
    assert "routines.daily-brief.schedule" in r.stdout
    assert "config.yaml:" in r.stdout


# -- running ----------------------------------------------------------------


def test_run_routine_thread_and_prefix(env):
    write_routine(env, "foo", "Do the foo thing.")
    routine = discover_routines(env.home)["foo"]
    with env.open() as s:
        res = run_routine(s, routine, today=date(2026, 12, 7))
    assert res.interrupt is None
    assert routine_thread("foo", date(2026, 12, 7)) == "routine-foo-2026-12-07"
    assert "Routine 'foo' (2026-12-07):\n\nDo the foo thing." in human_texts(env)


def test_new_routine_file_is_runnable(env):
    write_routine(env, "foo", "Say hello.", "A test routine")
    r = invoke("run", "foo", "--no-input")
    assert r.exit_code == 0, r.output
    assert any(t.startswith("Routine 'foo'") for t in human_texts(env))


def test_run_works_with_no_server(env):
    write_mcp(
        env,
        mail=server("fake_mail.py", FAKE_LOG=str(env.log)),
        calendar=server("fake_calendar.py", FAKE_LOG=str(env.log)),
    )
    r = invoke("run", "daily-brief", "--no-input")
    assert r.exit_code == 0, r.output
    assert any(t.startswith("Routine 'daily-brief'") for t in human_texts(env))


def test_unknown_routine_lists_available(env):
    r = invoke("run", "nope", "--no-input")
    assert r.exit_code == 1
    assert "nope" in r.output and "daily-brief" in r.output and "inbox" in r.output


def test_non_tty_run_does_not_prompt(env):
    """Without a terminal (cron, launchd), `run` behaves as --no-input."""
    seed_old(env)
    write_routine(env, "tidy", "Remove old pages.")
    env.model.script.append(
        call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1")
    )
    r = invoke("run", "tidy")
    assert r.exit_code == 0, r.output
    assert WAITING.format("tidy") in r.stdout
    assert "Approval needed" not in r.stdout


def test_run_in_terminal_answers_inline(env, monkeypatch):
    seed_old(env)
    write_routine(env, "tidy", "Remove old pages.")
    env.model.script.extend(
        [
            call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1"),
            AIMessage("tidied"),
        ]
    )
    tty(monkeypatch)
    r = invoke("run", "tidy", input="a\n\n")
    assert r.exit_code == 0, r.output
    assert "Approval needed" in r.stdout and "tidied" in r.stdout
    assert not (env.vault / "wiki/concepts/old.md").exists()


def test_paused_routine_resumes_from_same_point(env, monkeypatch):
    seed_old(env)
    write_routine(env, "tidy", "Remove old pages.")
    env.model.script.extend(
        [
            call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1"),
            AIMessage("continuation ran"),
        ]
    )
    r = invoke("run", "tidy", "--no-input")
    assert r.exit_code == 0, r.output
    assert WAITING.format("tidy") in r.stdout
    assert (env.vault / "wiki/concepts/old.md").exists()

    # A second run the same day does not start the routine again.
    calls = len(env.model.seen)
    r = invoke("run", "tidy", "--no-input")
    assert r.exit_code == 0 and WAITING.format("tidy") in r.stdout
    assert len(env.model.seen) == calls

    tty(monkeypatch)
    r = invoke("chat", input="Y\na\n\n/exit\n")
    assert r.exit_code == 0, r.output
    assert f"{routine_thread('tidy')}: delete" in r.stdout
    assert "0 questions, 1 approvals, 0 tasks due — answer now? [Y/n]" in r.stdout
    assert not (env.vault / "wiki/concepts/old.md").exists()
    assert r.stdout.count("continuation ran") == 1
    assert len(env.model.seen) == calls + 1
    with env.open() as s:
        assert s.pending_threads() == []


def test_chat_declining_pending_leaves_them(env, monkeypatch):
    seed_old(env)
    write_routine(env, "tidy", "Remove old pages.")
    env.model.script.append(
        call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1")
    )
    assert invoke("run", "tidy", "--no-input").exit_code == 0
    tty(monkeypatch)
    r = invoke("chat", input="n\n/exit\n")
    assert r.exit_code == 0, r.output
    assert "Approval needed" not in r.stdout
    with env.open() as s:
        assert [p.thread_id for p in s.pending_threads()] == [routine_thread("tidy")]


def test_chat_without_terminal_lists_but_does_not_prompt(env):
    seed_old(env)
    write_routine(env, "tidy", "Remove old pages.")
    env.model.script.append(
        call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1")
    )
    assert invoke("run", "tidy", "--no-input").exit_code == 0
    r = invoke("chat", input="/exit\n")
    assert r.exit_code == 0, r.output
    assert f"{routine_thread('tidy')}: delete" in r.stdout
    assert "answer now?" not in r.stdout


def test_chat_no_input_flag_does_not_prompt(env, monkeypatch):
    seed_old(env)
    write_routine(env, "tidy", "Remove old pages.")
    env.model.script.append(
        call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1")
    )
    assert invoke("run", "tidy", "--no-input").exit_code == 0
    tty(monkeypatch)
    r = invoke("chat", "--no-input", input="/exit\n")
    assert r.exit_code == 0, r.output
    assert "answer now?" not in r.stdout


def test_chat_nothing_pending_prints_nothing_extra(env, monkeypatch):
    tty(monkeypatch)
    r = invoke("chat", input="/exit\n")
    assert r.exit_code == 0, r.output
    assert "pending" not in r.stdout.lower()


def test_pending_threads_newest_first(env):
    seed_old(env)
    (env.vault / "wiki/concepts/older.md").write_text("# Older\n", encoding="utf-8")
    Vault(env.vault).commit("seed older")
    env.model.script.extend(
        [
            call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1"),
            AIMessage("finished"),
            call("ask_user", {"questions": ["Which one?"]}, "q1"),
            call("delete", {"file_path": "/vault/wiki/concepts/older.md"}, "d2"),
        ]
    )
    with env.open() as s:
        assert s.send("a", "delete old").interrupt is not None
        assert s.send("b", "chat").interrupt is None  # consumes "finished"
        assert s.send("c", "ask").interrupt.kind == "question"
        assert s.send("d", "delete older").interrupt.kind == "approval"
        pending = s.pending_threads()
    assert [p.thread_id for p in pending] == ["d", "c", "a"]
    assert pending[1].payload["questions"] == ["Which one?"]


def test_question_label_in_chat(env, monkeypatch):
    env.model.script.append(call("ask_user", {"questions": ["Which one?"]}, "q1"))
    with FathomSession(env.home) as s:
        s.send("q-thread", "ask me")
    r = invoke("chat", input="/exit\n")
    assert r.exit_code == 0, r.output
    assert "q-thread: Which one?" in r.stdout


def test_chat_starts_when_the_task_scan_fails(env, monkeypatch):
    from fathom.cli import app as cli_mod

    seed_old(env)
    write_routine(env, "tidy", "Remove old pages.")
    env.model.script.append(
        call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1")
    )
    assert invoke("run", "tidy", "--no-input").exit_code == 0

    def boom(*a, **k):
        raise OSError("vault scan failed")

    monkeypatch.setattr(cli_mod, "attention_data", boom)
    tty(monkeypatch)
    r = invoke("chat", input="n\n/exit\n")
    assert r.exit_code == 0, r.output
    assert "could not list tasks due: vault scan failed" in r.output
    assert "0 questions, 1 approvals, 0 tasks due — answer now? [Y/n]" in r.stdout

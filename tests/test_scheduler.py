"""The in-process scheduler: jobs from config, isolated runs, routines.log."""

# ruff: noqa: F811
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from langchain_core.messages import AIMessage
from test_inbox import fathom_env, handled, listing  # noqa: F401
from test_mcp_agents import call
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli import app as cli
from fathom.cli.app import app
from fathom.core.routines import discover_routines, routine_thread, run_routine
from fathom.core.scheduler import build_scheduler, scheduled_run

runner = CliRunner()


def set_routines(env, text: str) -> None:
    cfg = env.home / "config.yaml"
    cfg.write_text(cfg.read_text() + "routines:\n" + text, encoding="utf-8")


def write_routine(env, name: str, body: str) -> None:
    d = env.home / "routines"
    d.mkdir(exist_ok=True)
    (d / f"{name}.md").write_text(body, encoding="utf-8")


def log_lines(env) -> list[dict]:
    path = env.home / "routines.log"
    return [json.loads(x) for x in path.read_text().splitlines()]


def seed_old(env) -> None:
    page = env.vault / "wiki/concepts/old.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text("# Old\n", encoding="utf-8")


def test_jobs_built_from_config(fathom_env):
    env = fathom_env
    set_routines(
        env,
        "  a: {schedule: '30 6 * * *'}\n"
        "  b: {schedule: '0 * * * *', enabled: false}\n"
        "  c: {}\n",
    )
    sched = build_scheduler(env.home, lambda name: None)
    assert isinstance(sched, BackgroundScheduler)
    sched.start(paused=True)
    try:
        jobs = {j.id: j for j in sched.get_jobs()}
        # the gardener (F-029) and themes (F-030) are on by default
        assert set(jobs) == {"a", "fathom:gardener", "fathom:themes"}
        job = jobs["a"]
        assert (job.max_instances, job.coalesce, job.misfire_grace_time) == (
            1,
            True,
            3600,
        )
        nxt = job.next_run_time
        assert (nxt.hour, nxt.minute) == (6, 30)
        assert nxt > datetime.now(nxt.tzinfo)
        assert nxt - datetime.now(nxt.tzinfo) <= timedelta(days=1)
    finally:
        sched.shutdown(wait=False)


def test_weekday_schedule_is_standard_cron(fathom_env):
    env = fathom_env
    set_routines(env, "  a: {schedule: '0 7 * * 1-5'}\n  b: {schedule: '0 7 * * 7'}\n")
    sched = build_scheduler(env.home, lambda name: None)
    sched.start(paused=True)
    try:
        jobs = {j.id: j for j in sched.get_jobs()}
        a, b = jobs["a"].next_run_time, jobs["b"].next_run_time
        assert a.isoweekday() in range(1, 6)  # Monday..Friday
        assert b.isoweekday() == 7  # Sunday
        sat = datetime(2026, 12, 12, 8, tzinfo=a.tzinfo)  # a Saturday, after 7:00
        nxt = jobs["a"].trigger.get_next_fire_time(None, sat)
        assert (nxt.isoweekday(), nxt.day, nxt.hour) == (1, 14, 7)
    finally:
        sched.shutdown(wait=False)


def test_one_at_a_time_and_error_isolated(fathom_env):
    env = fathom_env
    set_routines(env, "  a: {schedule: '* * * * *'}\n  b: {schedule: '* * * * *'}\n")
    sched = build_scheduler(env.home, lambda name: None)
    sched.start(paused=True)
    try:  # every job shares one single-thread executor
        assert sched._executors["default"]._pool._max_workers == 1
        assert {j.executor for j in sched.get_jobs()} == {"default"}
    finally:
        sched.shutdown(wait=False)
    write_routine(env, "a", "Do a.")
    write_routine(env, "b", "Do b.")
    env.model.script.extend([RuntimeError("model fell over"), AIMessage("b done")])
    scheduled_run(env.home, "a")  # a fails ...
    scheduled_run(env.home, "b")  # ... b still runs
    lines = log_lines(env)
    assert [(x["routine"], x["outcome"]) for x in lines[-2:]] == [
        ("a", "error"),
        ("b", "done"),
    ]
    assert lines[-2]["thread"] == routine_thread("a")
    assert lines[-1]["thread"] == routine_thread("b")
    assert lines[-1]["commit"] is None or len(lines[-1]["commit"]) == 40
    assert set(lines[-1]) == {"at", "routine", "outcome", "thread", "commit"}


def test_a_run_that_commits_then_fails_logs_its_commit(fathom_env, monkeypatch):
    """C4/T13: the error line still points at what the run committed."""
    from fathom.core import scheduler
    from fathom.core.vault import Vault

    env = fathom_env
    seen_days = []

    def commits_then_fails(home, name, day):
        seen_days.append(day)
        (env.vault / "wiki/concepts/half.md").write_text("half done\n", encoding="utf-8")
        Vault(env.vault).commit("half a run")
        raise RuntimeError("model fell over")

    monkeypatch.setattr(scheduler, "_execute", commits_then_fails)
    scheduled_run(env.home, "tidy")
    line = log_lines(env)[-1]
    assert line["outcome"] == "error"
    assert line["commit"] == Vault(env.vault).head()
    # the thread is named for the day the run started (computed once)
    assert line["thread"] == routine_thread("tidy", seen_days[0])


def test_a_failed_run_with_no_commit_logs_none(fathom_env, monkeypatch):
    from fathom.core import scheduler

    def fails(home, name, day):
        raise RuntimeError("model fell over")

    monkeypatch.setattr(scheduler, "_execute", fails)
    scheduled_run(fathom_env.home, "tidy")
    assert log_lines(fathom_env)[-1]["commit"] is None


def test_scheduled_run_never_raises_for_unknown_routine(fathom_env):
    scheduled_run(fathom_env.home, "ghost")
    assert log_lines(fathom_env)[-1]["outcome"] == "error"


def test_ordinary_routine_waiting_logs_waiting(fathom_env):
    env = fathom_env
    seed_old(env)
    write_routine(env, "tidy", "Remove old pages.")
    env.model.script.append(
        call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1")
    )
    scheduled_run(env.home, "tidy")
    line = log_lines(env)[-1]
    assert (line["outcome"], line["thread"]) == ("waiting", routine_thread("tidy"))
    assert line["commit"]  # the paused turn's partial work is committed


def test_pending_routine_not_started_again(fathom_env):
    env = fathom_env
    seed_old(env)
    write_routine(env, "tidy", "Remove old pages.")
    yesterday = date.today() - timedelta(days=1)
    env.model.script.append(
        call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1")
    )
    with env.open() as s:  # paused yesterday
        res = run_routine(s, discover_routines(env.home)["tidy"], today=yesterday)
        assert res.interrupt is not None
    calls = len(env.model.seen)
    scheduled_run(env.home, "tidy")  # today's run must not start it again
    assert len(env.model.seen) == calls
    line = log_lines(env)[-1]
    assert (line["outcome"], line["thread"]) == (
        "waiting",
        routine_thread("tidy", yesterday),
    )
    # Same-day pause is skipped too.
    scheduled_run(env.home, "tidy")
    assert len(env.model.seen) == calls


def test_inbox_runs_while_an_email_thread_waits(fathom_env):
    env = fathom_env
    today = date.today()
    env.model.script.extend(
        [
            *listing("m1", "m2"),
            *handled("m1"),
            call("ask_user", {"questions": ["Which platform?"]}, "q2"),
        ]
    )
    scheduled_run(env.home, "inbox")
    first = log_lines(env)[-1]
    assert first["outcome"] == "waiting"
    assert first["thread"] == f"inbox-{today.isoformat()}-list"

    # m2 is still waiting; the next run is not skipped and handles the new m3.
    env.model.script.extend([*listing("m2", "m3"), *handled("m3")])
    scheduled_run(env.home, "inbox")
    again = log_lines(env)[-1]
    assert again["outcome"] == "done"
    with env.open() as s:
        assert len(s.pending_threads()) == 1


def test_inbox_list_failure_is_an_error(fathom_env):
    env = fathom_env
    env.model.script.append(AIMessage("not json"))
    scheduled_run(env.home, "inbox")
    assert log_lines(env)[-1]["outcome"] == "error"


def test_serve_prints_jobs_and_blocks_until_interrupted(fathom_env, monkeypatch):
    env = fathom_env
    set_routines(env, "  a: {schedule: '30 6 * * *'}\n")
    seen = []
    monkeypatch.setattr(
        cli, "_serve_until_interrupted", lambda s, web=None: seen.append(s)
    )
    r = runner.invoke(app, ["serve", "--no-web"])
    assert r.exit_code == 0, r.output
    assert "a  next run" in r.stdout and "Ctrl-C to stop" in r.stdout
    assert len(seen) == 1
    seen[0].shutdown(wait=False)


def test_stop_waits_for_the_running_job_and_restores_sigterm():
    import signal
    import threading
    import time

    from apscheduler.triggers.date import DateTrigger

    finished = threading.Event()
    started = threading.Event()

    def job() -> None:
        started.set()
        time.sleep(0.3)
        finished.set()

    sched = BackgroundScheduler()
    sched.add_job(job, DateTrigger(datetime.now() + timedelta(seconds=0.1)))
    sched.start(paused=True)
    stop = threading.Event()
    before = signal.getsignal(signal.SIGTERM)

    def stopper() -> None:
        started.wait(5)
        handler = signal.getsignal(signal.SIGTERM)
        handler(signal.SIGTERM, None)  # what SIGTERM does, no real signal sent

    t = threading.Thread(target=stopper)
    t.start()
    cli._serve_until_interrupted(sched, stop)
    t.join()
    assert finished.is_set()  # shutdown(wait=True) let the running job end
    assert not sched.running
    assert signal.getsignal(signal.SIGTERM) is before


def test_daily_brief_refreshes_todays_agenda_first(fathom_env):
    from fathom.core.agenda import load_agenda

    env = fathom_env
    env.model.script.append(
        AIMessage('{"events": [{"id": "e1", "title": "Standup", "start": "09:00"}]}')
    )
    env.model.script.append(AIMessage("## Calendar\n- 09:00 Standup"))
    scheduled_run(env.home, "daily-brief")
    assert log_lines(env)[-1]["outcome"] == "done"
    assert [e.title for e in load_agenda(env.home, date.today()).events] == ["Standup"]


def test_daily_brief_runs_when_the_agenda_cannot_be_read(fathom_env):
    from fathom.core.agenda import load_agenda

    env = fathom_env
    env.model.script.append(AIMessage("no calendar"))
    env.model.script.append(AIMessage("## Calendar\nCould not read it."))
    scheduled_run(env.home, "daily-brief")
    assert log_lines(env)[-1]["outcome"] == "done"
    assert load_agenda(env.home, date.today()) is None

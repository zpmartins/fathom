"""Workflows (F-043): versions, schedules and building one by chat."""

# ruff: noqa: F811
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from test_workflows import FakeSession
from typer.testing import CliRunner

from fathom.cli.app import app as cli_app
from fathom.core import notify, workflow_assist, workflow_schedules, workflow_versions
from fathom.core import workflows as wfm
from fathom.core.config import load_config
from fathom.core.scheduler import build_scheduler, sync_jobs
from fathom.core.workflows import WorkflowError
from fathom.web.app import create_app

TOKEN = "test-token-123456"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def data(*prompts: str, description: str = "") -> dict:
    steps = [{"id": f"s{i}", "prompt": p} for i, p in enumerate(prompts, 1)]
    return {"description": description, "steps": steps}


def write(home: Path, name: str, definition: dict) -> None:
    (home / "workflows").mkdir(exist_ok=True)
    (home / "workflows" / f"{name}.yaml").write_text(yaml.safe_dump(definition))


def log_lines(home: Path) -> list[dict]:
    path = home / "routines.log"
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


# -- versions ------------------------------------------------------------------------


def test_every_save_that_changes_something_is_a_version(base_env):
    home = base_env.home
    wfm.save(home, "flow", data("one"), new=True)
    wfm.save(home, "flow", data("one"))  # nothing changed
    wfm.save(home, "flow", data("uno", "two"), source="chat")
    found = workflow_versions.listing(home, "flow")
    assert [(v["n"], v["source"]) for v in found] == [(2, "chat"), (1, "screen")]
    assert found[0]["changes"] == ["added s2 (agent step)", "changed s1: prompt"]
    shown = workflow_versions.detail(home, "flow", 2)
    assert "-  prompt: one" in shown["diff"] and "+  prompt: uno" in shown["diff"]
    assert shown["diagram"].startswith("flowchart TD")
    assert workflow_versions.detail(home, "flow", 1)["diff"] == ""
    with pytest.raises(WorkflowError, match="no version 9"):
        workflow_versions.detail(home, "flow", 9)


def test_a_file_edited_by_hand_is_kept_before_it_is_saved_over(base_env):
    home = base_env.home
    write(home, "flow", data("from before versions"))
    wfm.save(home, "flow", data("new"))
    write(home, "flow", data("by hand"))
    wfm.save(home, "flow", data("newer"))
    found = workflow_versions.listing(home, "flow")[::-1]
    assert [v["source"] for v in found] == ["file", "screen", "file", "screen"]
    texts = [workflow_versions.text_of(home, "flow", v["n"]) for v in found]
    assert ["from before versions" in texts[0], "by hand" in texts[2]] == [True, True]


def test_restore_adds_a_version_and_brings_back_a_deleted_workflow(base_env):
    home = base_env.home
    wfm.save(home, "flow", data("one"), new=True)
    wfm.save(home, "flow", data("two"))
    workflow_versions.restore(home, "flow", 1)
    assert wfm.load(home, "flow").steps[0].prompt == "one"
    newest = workflow_versions.listing(home, "flow")[0]
    assert (newest["n"], newest["source"], newest["note"]) == (3, "restore", "version 1")
    wfm.delete(home, "flow")
    workflow_versions.restore(home, "flow", 2)
    assert wfm.load(home, "flow").steps[0].prompt == "two"


def test_changes_in_words():
    def wf(*steps: dict, **more) -> wfm.Workflow:
        return wfm.parse({"steps": list(steps), **more}, "w")

    a, b = {"id": "a", "prompt": "x"}, {"id": "b", "prompt": "y"}
    check = {"id": "c", "approval": "ok?"}
    say = workflow_versions.changes
    assert say(wf(a, b), wf(a, b)) == []
    assert say(wf(a, b), wf(b, a)) == ["reordered the steps"]
    assert say(wf(a, check), wf(a)) == ["removed c (approval stop)"]
    assert say(wf(a), wf({**a, "agent": "writer"}, input="Which?")) == [
        "changed what the input asks for",
        "changed a: agent is now writer",
    ]
    assert say(wf(a, b), wf({**a, "next": "end"}, b)) == ["changed a: where it goes next"]
    assert say(wf(a, b), wf(a, {"id": "b", "approval": "ok?"})) == [
        "changed b: now approval stop"
    ]


def test_a_runs_database_from_before_is_taken_over(base_env):
    home = base_env.home
    with sqlite3.connect(home / wfm.RUNS_DB) as conn:
        conn.execute(wfm._SCHEMA)
        conn.execute(
            "INSERT INTO runs VALUES ('workflow-old-1', 'old', ?, '', '2026-12-01T10:00:00',"
            " '2026-12-01T10:00:00', 'done', NULL)",
            (json.dumps(data("x")),),
        )
    conn.close()
    assert wfm.runs(home)[0]["version"] is None
    wfm.save(home, "flow", data("one"), new=True)
    run = wfm.start(home, FakeSession(home), "flow")
    assert (run.version, run.schedule) == (1, None)
    assert wfm.view(home, None, "workflow-old-1").status == "done"


# -- schedules -----------------------------------------------------------------------


def test_schedules_live_in_config_and_follow_the_workflow(base_env):
    home = base_env.home
    wfm.save(home, "flow", data("Report on {{input}}"), new=True)
    a = workflow_schedules.add(home, "flow", "0 16 * * 5", "Kelp")
    b = workflow_schedules.add(home, "flow", "0 9 * * 1")
    cfg = load_config(home)
    assert cfg.workflow_schedules[a].input == "Kelp"
    workflow_schedules.update(home, a, {"enabled": False, "input": ""})
    listed = {s["id"]: s for s in workflow_schedules.listing(home)}
    assert (listed[a]["enabled"], listed[a]["next_run"], listed[a]["input"]) == (False, None, "")
    assert listed[a]["schedule"] == "0 16 * * 5" and listed[b]["next_run"]
    workflow_schedules.update(home, a, {"enabled": True})
    assert "enabled" not in (home / "config.yaml").read_text()
    for bad in ("nope", "99 * * * *", ""):
        with pytest.raises(WorkflowError, match="schedule"):
            workflow_schedules.add(home, "flow", bad)
    with pytest.raises(WorkflowError, match="no workflow named"):
        workflow_schedules.add(home, "ghost", "0 9 * * 1")
    with pytest.raises(WorkflowError, match="no workflow schedule"):
        workflow_schedules.remove(home, "ghost")
    workflow_schedules.remove(home, b)
    wfm.delete(home, "flow")
    assert load_config(home).workflow_schedules == {}
    assert "workflow_schedules" not in (home / "config.yaml").read_text()


def test_the_scheduler_takes_schedules_up(base_env):
    home = base_env.home
    wfm.save(home, "flow", data("one"), new=True)
    key = workflow_schedules.add(home, "flow", "0 16 * * 5")
    sched = build_scheduler(home, lambda name: None)
    sched.start(paused=True)
    try:
        job = sched.get_job(f"workflow:{key}")
        assert (job.name, job.executor) == ("workflow flow", "default")
        workflow_schedules.update(home, key, {"enabled": False})
        sync_jobs(sched, home, lambda name: None)
        assert sched.get_job(f"workflow:{key}") is None
    finally:
        sched.shutdown(wait=False)


def test_a_scheduled_run_stops_at_a_check_and_starts_no_second_one(base_env, monkeypatch):
    home = base_env.home
    told = []
    monkeypatch.setattr(
        notify, "announce", lambda h, r, o, t, key=None: told.append((r, o, t, key))
    )
    steps = [{"id": "draft", "prompt": "Draft"}, {"id": "check", "approval": "Read it"}]
    wfm.save(home, "flow", {"steps": steps}, new=True)
    key = workflow_schedules.add(home, "flow", "0 16 * * 5", "Kelp")
    base_env.model.script.append(AIMessage("the draft"))
    workflow_schedules.scheduled_run(home, key)
    [run] = wfm.runs(home)
    assert (run["status"], run["schedule"], run["input"]) == ("waiting", key, "Kelp")
    assert wfm.waiting_count(home) == 1
    workflow_schedules.scheduled_run(home, key)  # it still waits
    assert len(wfm.runs(home)) == 1
    assert [(x["routine"], x["outcome"]) for x in log_lines(home)] == [
        ("workflow:flow", "waiting")
    ] * 2
    # the same key and run each time, so the notice goes out once
    assert set(told) == {("workflow:flow", "waiting", run["run_id"], f"workflow:{key}")}
    assert workflow_schedules.listing(home)[0]["last_run"]["status"] == "waiting"


def test_a_scheduled_run_that_fails_never_raises(base_env):
    home = base_env.home
    wfm.save(home, "flow", data("one"), new=True)
    key = workflow_schedules.add(home, "flow", "0 16 * * 5")
    base_env.model.script.append(RuntimeError("model fell over"))
    workflow_schedules.scheduled_run(home, key)
    assert wfm.runs(home)[0]["status"] == "failed"
    (home / "workflows" / "flow.yaml").unlink()  # by hand: the schedule is left
    workflow_schedules.scheduled_run(home, key)
    assert [x["outcome"] for x in log_lines(home)] == ["error", "error"]
    assert "no workflow named" in workflow_schedules.listing(home)[0]["problem"]
    workflow_schedules.scheduled_run(home, "removed-meanwhile")
    assert len(log_lines(home)) == 2


def test_notice_words():
    assert notify.message("workflow:flow", "waiting").startswith("the workflow flow is waiting")
    assert "Settings → Workflows" in notify.message("workflow:flow", "error")


# -- building one by chat --------------------------------------------------------------

ASK = [{"role": "user", "text": "Draft, let me check, file it. Every Friday at 4pm."}]
PROPOSED = {
    "reply": "It drafts, waits for you and files it.",
    "name": "draft-and-file",
    "workflow": {
        "description": "Draft and file",
        "input": "",
        "steps": [
            {"id": "draft", "prompt": "Draft it"},
            {"id": "check", "approval": "Good?"},
            {"id": "file", "prompt": "File {{draft}}"},
        ],
    },
    "schedule": {"schedule": "0 16 * * 5", "input": ""},
}


def answers(env, *replies) -> None:
    env.model.script.extend(
        AIMessage(r if isinstance(r, str) else json.dumps(r)) for r in replies
    )


def test_the_chat_proposes_a_checked_workflow_and_saves_nothing(base_env):
    home = base_env.home
    answers(base_env, "```json\n" + json.dumps(PROPOSED) + "\n```")
    current = {"description": "", "steps": [{"id": "draft", "kind": "agent", "prompt": "x"}]}
    out = workflow_assist.propose(home, ASK, current)
    assert [s["kind"] for s in out["workflow"]["steps"]] == ["agent", "approval", "agent"]
    assert out["name"] == "draft-and-file" and out["problem"] is None
    assert out["schedule"] == {"schedule": "0 16 * * 5", "input": ""}
    assert "added check (approval stop)" in out["changes"]
    assert out["diagram"].startswith("flowchart TD")
    assert wfm.list_all(home) == ([], [])
    asked = base_env.model.seen[0]
    assert "librarian" in asked[0].content  # the agents it may use
    assert "Every Friday" in asked[-1].content and '"prompt": "x"' in asked[-1].content


def test_a_definition_that_fails_goes_back_once(base_env):
    bad = {**PROPOSED, "workflow": {"steps": [{"id": "a", "agent": "ghost", "prompt": "x"}]}}
    answers(base_env, bad, PROPOSED)
    out = workflow_assist.propose(base_env.home, ASK, {"steps": []})
    assert out["workflow"] and out["problem"] is None
    assert "ghost" in base_env.model.seen[1][-1].content
    answers(base_env, bad, bad)
    out = workflow_assist.propose(base_env.home, ASK, {"steps": []})
    assert out["workflow"] is None and "ghost" in out["problem"]


def test_a_question_in_plain_words_or_json_is_an_answer(base_env):
    answers(base_env, "Which meeting?", {"reply": "Which team?", "workflow": None}, "{oops", "{oops")
    ask = lambda: workflow_assist.propose(base_env.home, ASK, {"steps": []})
    assert (out := ask())["reply"] == "Which meeting?" and out["workflow"] is None
    assert ask()["reply"] == "Which team?"
    out = ask()
    assert out["reply"] == workflow_assist.NOTHING and "JSON" in out["problem"]


def test_a_follow_up_sees_the_earlier_proposal(base_env):
    answers(base_env, {**PROPOSED, "schedule": {"schedule": "whenever"}})
    shown = wfm.parse(PROPOSED["workflow"], "x").to_json()  # as the page sends it
    said = [
        *ASK,
        {"role": "assistant", "text": "Here.", "workflow": shown},
        {"role": "user", "text": "Without the check"},
    ]
    wfm.save(base_env.home, "flow", data("one"), new=True)
    out = workflow_assist.propose(base_env.home, said, data("one"), "flow")
    assert out["name"] is None  # it has one
    assert out["schedule"] is None  # not a schedule
    _system, _first, earlier, last = base_env.model.seen[0]
    assert '"kind"' not in earlier.content  # in the shape the model is told about
    assert "File {{draft}}" in earlier.content and "saved as 'flow'" in last.content


def test_dummy_mode_answers_with_the_example(base_env, monkeypatch):
    monkeypatch.setattr("fathom.core.dummy.enabled", lambda: True)
    wfm.save(base_env.home, "status-update", data("one"), new=True)
    out = workflow_assist.propose(base_env.home, ASK, {"steps": []})
    assert "Dummy mode" in out["reply"] and len(out["workflow"]["steps"]) == 6
    assert out["name"] == "status-update-2"


# -- the web API and the command line ------------------------------------------------


def test_web_builds_schedules_and_restores(base_env):
    told = []
    app = create_app(base_env.home, TOKEN, on_routines_changed=lambda: told.append(1))
    answers(base_env, PROPOSED)
    with TestClient(app, headers=AUTH) as c:
        body = {"messages": ASK, "current": {"steps": []}, "name": None}
        got = c.post("/api/workflows/assist", json=body).json()
        put = {"data": got["workflow"], "new": True, "source": "chat"}
        refused = c.put("/api/workflows/flow", json={**put, "schedule": {"schedule": "bad"}})
        assert refused.status_code == 422
        assert c.get("/api/workflows").json()["workflows"] == []  # nothing was saved
        saved = c.put("/api/workflows/flow", json={**put, "schedule": got["schedule"]})
        assert saved.json()["version"] == 1 and saved.json()["rescheduled"] is True and told
        listed = c.get("/api/workflows").json()
        [timer] = listed["schedules"]
        assert timer["workflow"] == "flow" and timer["next_run"]
        new = c.post("/api/workflows/flow/schedules", json={"schedule": "0 9 * * 1"}).json()
        assert c.put(f"/api/workflow-schedules/{new['id']}", json={"enabled": False}).is_success
        assert c.delete(f"/api/workflow-schedules/{new['id']}").is_success
        assert c.delete(f"/api/workflow-schedules/{new['id']}").status_code == 404
        assert len(c.get("/api/workflow-schedules").json()["schedules"]) == 1
        c.put("/api/workflows/flow", json={"data": data("x")})
        versions = c.get("/api/workflows/flow/versions").json()["versions"]
        assert [v["source"] for v in versions] == ["screen", "chat"]
        assert "+" in c.get("/api/workflows/flow/versions/2").json()["diff"]
        assert c.get("/api/workflows/flow/versions/7").status_code == 404
        back = c.post("/api/workflows/flow/versions/1/restore").json()
        assert back["version"] == 3 and len(back["steps"]) == 3
        assert c.get("/api/workflows/ghost/versions").status_code == 404
        base_env.model.script.append(RuntimeError("no connection"))
        failed = c.post("/api/workflows/assist", json=body)
        assert failed.status_code == 502
        assert failed.json()["detail"].startswith("The model could not answer")
        assert c.delete("/api/workflows/flow").is_success
        assert c.get("/api/workflow-schedules").json()["schedules"] == []


def test_cli_versions_and_schedules(base_env):
    def run(*args: str) -> str:
        r = CliRunner().invoke(cli_app, ["workflow", *args])
        assert r.exit_code == 0, r.output
        return r.stdout

    wfm.save(base_env.home, "flow", data("one"), new=True)
    wfm.save(base_env.home, "flow", data("two"))
    assert "changed s1: prompt" in run("versions", "flow")
    assert "+  prompt: two" in run("versions", "flow", "2")
    assert "version 1 again" in run("restore", "flow", "1")
    assert "No workflow is on a timer" in run("schedules")
    run("schedule", "flow", "0 16 * * 5", "--input", "Kelp")
    assert "input: Kelp" in run("schedules")
    [key] = load_config(base_env.home).workflow_schedules
    run("unschedule", key)
    assert load_config(base_env.home).workflow_schedules == {}

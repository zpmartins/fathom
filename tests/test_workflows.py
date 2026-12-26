"""Agent workflows as a graph (F-043): checking, drawing and running."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import yaml
from langchain_core.messages import AIMessage, HumanMessage
from test_mcp_agents import fathom_env as base_env  # noqa: F401

from fathom.core import workflows as wfm
from fathom.core.outside_content import OutsideContentGuard
from fathom.core.workflows import WorkflowError


@dataclass
class _Result:
    reply: str | None
    interrupt: Any = None


class FakeSession:
    """Answers each step from ``replies`` (by words in the prompt); a step
    whose prompt names ``ask`` waits on a tool until ``answer`` is called."""

    def __init__(self, home: Path, replies: dict[str, str] | None = None) -> None:
        self.home = home
        self.replies = replies or {}
        self.sent: list[tuple[str, str]] = []
        self._msgs: dict[str, list] = {}
        self._pending: dict[str, bool] = {}

    def messages(self, thread: str) -> list:
        return list(self._msgs.get(thread, []))

    def pending(self, thread: str):
        return object() if self._pending.get(thread) else None

    def send(self, thread: str, text: str) -> _Result:
        self.sent.append((thread, text))
        self._msgs[thread] = [HumanMessage(text)]
        if "ask" in text:
            self._pending[thread] = True
            return _Result(reply=None, interrupt=object())
        reply = next((v for k, v in self.replies.items() if k in text), "ok")
        self._msgs[thread].append(AIMessage(reply))
        return _Result(reply=reply)

    def answer(self, thread: str, reply: str) -> None:
        self._pending[thread] = False
        self._msgs[thread].append(AIMessage(reply))


def _write(home: Path, name: str, text: str) -> None:
    folder = home / "workflows"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.yaml").write_text(text, encoding="utf-8")


@pytest.fixture
def home(tmp_path: Path, monkeypatch) -> Path:
    h = tmp_path / ".fathom"
    h.mkdir()
    monkeypatch.setattr(
        "fathom.core.dry_run.enabled_agents", lambda _home: {"writer", "researcher"}
    )
    return h


def test_example_parses_and_draws() -> None:
    wf = wfm.parse(yaml.safe_load(wfm.EXAMPLE), "status-update")
    assert [s.kind for s in wf.steps] == [
        "agent", "branch", "agent", "agent", "approval", "agent",
    ]
    assert wf.targets(wf.step("route")) == ["escalate", "draft"]
    assert wf.after(wf.step("escalate")) == "end"
    chart = wf.mermaid()
    assert chart.startswith("flowchart TD")
    assert '-- "blocked" --> escalate' in chart
    assert 'check -. "stop" .-> end_' in chart
    # The file round-trips.
    again = wfm.parse(yaml.safe_load(wf.to_yaml()), "status-update")
    assert again.to_json() == wf.to_json()


@pytest.mark.parametrize(
    ("steps", "why"),
    [
        ([], "at least one step"),
        ([{"id": "a", "prompt": "x"}, {"id": "a", "prompt": "y"}], "two steps"),
        ([{"id": "a", "prompt": "x", "next": "a"}], "goes back"),
        ([{"id": "a", "prompt": "x"}, {"id": "b", "prompt": "y", "next": "a"}], "goes back"),
        ([{"id": "a", "prompt": "x", "next": "zz"}], "isn't a step"),
        ([{"id": "a", "prompt": "{{b}}"}, {"id": "b", "prompt": "y"}], "runs after it"),
        ([{"id": "a", "prompt": "{{nope}}"}], "no such step"),
        ([{"id": "a", "branch": [{"contains": "x", "go": "end"}]}], "start with a branch"),
        ([{"id": "a", "prompt": "x", "approval": "y"}], "must be one of"),
        ([{"id": "input", "prompt": "x"}], "needs a name"),
        ([{"id": "a", "prompt": ""}], "is empty"),
    ],
)
def test_bad_workflows_say_why(steps: list, why: str) -> None:
    with pytest.raises(WorkflowError, match=why):
        wfm.parse({"steps": steps}, "w")


def test_bad_name() -> None:
    with pytest.raises(WorkflowError, match="small letters"):
        wfm.parse({"steps": [{"id": "a", "prompt": "x"}]}, "Bad Name")


def test_save_from_screen_json_and_list(home: Path) -> None:
    data = {
        "description": "d",
        "input_label": "What?",
        "steps": [
            {"id": "a", "kind": "agent", "agent": "writer", "prompt": "Say {{input}}"},
            {"id": "b", "kind": "approval", "text": "Check it"},
            {"id": "c", "kind": "branch", "rules": [{"contains": "yes", "go": "end"}]},
            {"id": "d", "kind": "agent", "agent": None, "prompt": "Finish"},
        ],
    }
    wf = wfm.save(home, "my-flow", data, new=True)
    assert wf.input_label == "What?"
    assert (home / "workflows" / "my-flow.yaml").is_file()
    with pytest.raises(WorkflowError, match="already exists"):
        wfm.save(home, "my-flow", data, new=True)
    _write(home, "broken", "steps: [")
    found, errors = wfm.list_all(home)
    assert [w.name for w in found] == ["my-flow"]
    assert errors[0]["name"] == "broken"
    wfm.delete(home, "my-flow")
    assert wfm.list_all(home)[0] == []


def test_render_feeds_the_step_before() -> None:
    step = wfm.Step(id="b", kind="agent", prompt="Summarise")
    assert wfm.render(step, {"input": "x", "last": "notes"}).endswith(
        "The previous step's result:\nnotes"
    )
    first = wfm.Step(id="a", kind="agent", prompt="Read")
    assert wfm.render(first, {"input": "the Kelp sync"}) == "Read\n\nthe Kelp sync"
    named = wfm.Step(id="c", kind="agent", prompt="Use {{a}} for {{input}}")
    assert wfm.render(named, {"input": "Kelp", "outputs": {"a": "A"}, "last": "B"}) == (
        "Use A for Kelp"
    )
    long = wfm.render(step, {"last": "x" * (wfm.MAX_FED + 10)})
    assert "[cut:" in long


def test_run_branches_and_ends(home: Path) -> None:
    _write(home, "flow", wfm.EXAMPLE.replace("  - id: check\n    approval: Read the draft before it is filed.\n", ""))
    s = FakeSession(home, {"Read the notes": "Kelp is BLOCKED on vendor"})
    run = wfm.start(home, s, "flow", "the Kelp sync")
    assert run.status == "done"
    assert [r["step"] for r in run.results] == ["gather", "route", "escalate"]
    assert run.results[1]["output"] == "went to escalate"
    # The first prompt carries the input; the next the reply before it.
    assert "the Kelp sync" in s.sent[0][1]
    assert "Kelp is BLOCKED" in s.sent[1][1]
    assert s.sent[0][0] == f"{run.run_id}-gather"
    assert wfm.runs(home)[0]["status"] == "done"


def test_approval_stop_waits_then_goes_on_or_stops(home: Path) -> None:
    flow = (
        "steps:\n"
        "  - id: draft\n    agent: writer\n    prompt: Draft it\n"
        "  - id: check\n    approval: Read the draft\n"
        "  - id: file\n    prompt: File it\n"
    )
    _write(home, "flow", flow)
    s = FakeSession(home, {"Draft it": "the draft"})
    run = wfm.start(home, s, "flow")
    assert run.status == "waiting"
    assert run.waiting["kind"] == "approval"
    assert run.waiting["last"] == "the draft"
    assert wfm.waiting_count(home) == 1
    # The run keeps the workflow as it started, even if the file changes.
    _write(home, "flow", "steps:\n  - id: other\n    prompt: x\n")
    done = wfm.resume(home, s, run.run_id, "continue")
    assert done.status == "done"
    assert [r["step"] for r in done.results] == ["draft", "check", "file"]
    assert "Use the writer agent" in s.sent[0][1]
    assert len(s.sent) == 2  # the draft was not sent again

    _write(home, "flow", flow)
    run2 = wfm.start(home, s, "flow")
    stopped = wfm.resume(home, s, run2.run_id, "stop")
    assert stopped.status == "stopped"
    assert [r["step"] for r in stopped.results] == ["draft", "check"]
    with pytest.raises(WorkflowError, match="nothing to go on with"):
        wfm.resume(home, s, run2.run_id, "continue")


def test_a_tool_question_pauses_the_run(home: Path) -> None:
    _write(
        home,
        "flow",
        "steps:\n  - id: send\n    prompt: ask before sending\n  - id: after\n    prompt: wrap up\n",
    )
    s = FakeSession(home)
    run = wfm.start(home, s, "flow")
    assert run.status == "waiting"
    assert run.waiting == {"kind": "tool", "step": "send", "thread": f"{run.run_id}-send", "text": ""}
    with pytest.raises(WorkflowError, match="Approvals"):
        wfm.resume(home, s, run.run_id)
    s.answer(f"{run.run_id}-send", "sent it")
    done = wfm.resume(home, s, run.run_id)
    assert done.status == "done"
    assert done.results[0]["output"] == "sent it"
    assert len(s.sent) == 2


def test_outside_content_carries_to_later_steps(home: Path) -> None:
    _write(home, "flow", "steps:\n  - id: read\n    prompt: read mail\n  - id: act\n    prompt: act\n")
    guard = OutsideContentGuard(home / "state.sqlite")

    class Marking(FakeSession):
        def send(self, thread, text):
            if thread.endswith("-read"):
                guard.mark(thread, "the inbox", "mcp:mail")
            return super().send(thread, text)

    s = Marking(home)
    run = wfm.start(home, s, "flow")
    assert run.status == "done"
    assert guard.sources(f"{run.run_id}-act") == ("the inbox",)


def test_missing_agent_and_failed_step(home: Path) -> None:
    _write(home, "flow", "steps:\n  - id: a\n    agent: ghost\n    prompt: x\n")
    with pytest.raises(WorkflowError, match="ghost"):
        wfm.start(home, FakeSession(home), "flow")

    _write(home, "flow", "steps:\n  - id: a\n    prompt: x\n")

    class Broken(FakeSession):
        fail = True

        def send(self, thread, text):
            if self.fail:
                raise RuntimeError("model down")
            return super().send(thread, text)

    s = Broken(home)
    run = wfm.start(home, s, "flow")
    assert run.status == "failed"
    assert "model down" in run.error
    s.fail = False
    again = wfm.resume(home, s, run.run_id)
    assert again.status == "done"


def test_dry_run_goes_through_without_waiting(home: Path, monkeypatch) -> None:
    _write(
        home,
        "flow",
        "steps:\n  - id: a\n    prompt: x\n  - id: check\n    approval: look\n  - id: b\n    prompt: y\n",
    )
    calls = []

    class Report:
        def __init__(self, msg):
            self.reply = f"dry {msg[:1]}"
            self.msg = msg

        def to_json(self):
            return {"reply": self.reply, "steps": []}

    def fake_run(session, message, agent=None, **kw):
        calls.append((message, agent))
        return Report(message)

    monkeypatch.setattr("fathom.core.dry_run.run", fake_run)
    run = wfm.start(home, object(), "flow", dry=True)
    assert run.status == "done" and run.dry
    assert [r["step"] for r in run.results] == ["a", "check", "b"]
    assert "dry run" in run.results[1]["output"]
    assert run.results[0]["report"] == {"reply": "dry x", "steps": []}
    assert wfm.runs(home) == []  # a dry run keeps no record


# -- end to end: the real session with the scripted fake chat model -----------------

FLOW = (
    "description: draft then check\n"
    "steps:\n"
    "  - id: draft\n    prompt: Draft a note about {{input}}\n"
    "  - id: check\n    approval: Read the draft\n"
    "  - id: file\n    prompt: File it\n"
)


@pytest.fixture
def real(base_env):  # noqa: F811
    _write(base_env.home, "flow", FLOW)
    return base_env


def test_web_runs_a_workflow_end_to_end(real):
    from fastapi.testclient import TestClient

    from fathom.web.app import create_app

    real.model.script.extend([AIMessage("the draft"), AIMessage("filed")])
    token = "test-token-123456"
    auth = {"Authorization": f"Bearer {token}"}
    with TestClient(create_app(real.home, token)) as c:
        listed = c.get("/api/workflows", headers=auth).json()
        assert [w["name"] for w in listed["workflows"]] == ["flow"]
        assert listed["workflows"][0]["diagram"].startswith("flowchart TD")
        bad = c.post(
            "/api/workflows/preview", headers=auth, json={"data": {"steps": []}}
        ).json()
        assert bad["ok"] is False and "at least one step" in bad["error"]
        r = c.post("/api/workflows/flow/run", headers=auth, json={"input": "Kelp"})
        assert r.status_code == 200, r.text
        run = r.json()
        assert run["status"] == "waiting" and run["waiting"]["kind"] == "approval"
        assert run["results"][0]["output"] == "the draft"
        assert c.get("/api/workflows", headers=auth).json()["waiting"] == 1
        waits = c.get("/api/workflow-runs/waiting", headers=auth).json()["runs"]
        assert [w["run_id"] for w in waits] == [run["run_id"]]
        shown = c.get(f"/api/workflow-runs/{run['run_id']}", headers=auth).json()
        assert shown["status"] == "waiting"
        done = c.post(
            f"/api/workflow-runs/{run['run_id']}", headers=auth, json={"decision": "continue"}
        ).json()
        assert done["status"] == "done"
        assert c.get("/api/workflow-runs/waiting", headers=auth).json()["runs"] == []
        assert [x["output"] for x in done["results"]] == ["the draft", "you said go on", "filed"]
        again = c.post(f"/api/workflow-runs/{run['run_id']}", headers=auth, json={})
        assert again.status_code == 422
        saved = c.put(
            "/api/workflows/second",
            headers=auth,
            json={"new": True, "data": {"steps": [{"id": "a", "kind": "agent", "prompt": "x"}]}},
        )
        assert saved.status_code == 200, saved.text
        assert c.put(
            "/api/workflows/second", headers=auth, json={"new": True, "data": {"steps": []}}
        ).status_code == 422
        assert c.delete("/api/workflows/second", headers=auth).status_code == 200
        assert c.delete("/api/workflows/second", headers=auth).status_code == 404


def test_cli_runs_and_continues(real):
    from typer.testing import CliRunner

    from fathom.cli.app import app as cli_app

    real.model.script.extend([AIMessage("the draft"), AIMessage("filed")])
    r = CliRunner().invoke(cli_app, ["workflow", "run", "flow", "Kelp"])
    assert r.exit_code == 0, r.output
    assert "Waiting for you at 'check'" in r.stdout
    run_id = wfm.runs(real.home)[0]["run_id"]
    r = CliRunner().invoke(cli_app, ["workflow", "continue", run_id])
    assert r.exit_code == 0, r.output
    assert "done" in r.stdout and "filed" in r.stdout
    r = CliRunner().invoke(cli_app, ["workflow", "list"])
    assert "flow  (3 steps)  draft then check" in r.stdout
    r = CliRunner().invoke(cli_app, ["workflow", "runs"])
    assert run_id in r.stdout
    r = CliRunner().invoke(cli_app, ["workflow", "new", "flow"])
    assert r.exit_code != 0 and "already exists" in r.output
    r = CliRunner().invoke(cli_app, ["workflow", "new", "example"])
    assert r.exit_code == 0
    r = CliRunner().invoke(cli_app, ["workflow", "show", "example"])
    assert "flowchart TD" in r.stdout


def test_a_run_is_not_continued_twice(home: Path) -> None:
    _write(home, "flow", "steps:\n  - id: a\n    prompt: x\n  - id: check\n    approval: look\n")
    s = FakeSession(home)
    run = wfm.start(home, s, "flow")
    wfm._claim(home, run.run_id, "waiting")  # another window pressed Go on
    with pytest.raises(WorkflowError, match="going on now"):
        wfm.resume(home, s, run.run_id)
    # Its process went away: after a while, it can be continued.
    import sqlite3

    with sqlite3.connect(home / wfm.RUNS_DB) as conn:
        conn.execute("UPDATE runs SET updated = '2000-01-01T00:00:00'")
    assert wfm.resume(home, s, run.run_id).status == "done"


def test_a_tool_still_waiting_leaves_the_run_waiting(home: Path) -> None:
    _write(home, "flow", "steps:\n  - id: send\n    prompt: ask first\n")
    s = FakeSession(home)
    run = wfm.start(home, s, "flow")
    with pytest.raises(WorkflowError, match="Approvals"):
        wfm.resume(home, s, run.run_id)
    assert wfm.runs(home)[0]["status"] == "waiting"
    assert wfm.resume(home, s, run.run_id, "stop").status == "stopped"

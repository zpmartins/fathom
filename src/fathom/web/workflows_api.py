"""Workflows screen API (F-043): draw, check, run and continue agent workflows.

Workflows are settings (``<home>/workflows``): only the owner, through these
routes or the CLI, changes them. Runs are model turns, so starting or
continuing one holds the turn lock like a chat turn does. The chat that builds
one is a single model call with no tools, so it needs no lock and saves nothing.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fathom.core import workflow_assist, workflow_schedules, workflow_versions
from fathom.core import workflows as wfm
from fathom.core.models import ModelNotSetUp
from fathom.core.redaction import secret_values
from fathom.core.usage import BudgetExceeded
from fathom.web.redact import redactor_for

log = logging.getLogger("fathom.web")


class ScheduleIn(BaseModel):
    schedule: str = Field(max_length=100)
    input: str = Field(default="", max_length=wfm.MAX_INPUT)
    enabled: bool = True


class ScheduleChangeIn(BaseModel):
    schedule: str | None = Field(default=None, max_length=100)
    input: str | None = Field(default=None, max_length=wfm.MAX_INPUT)
    enabled: bool | None = None


class WorkflowIn(BaseModel):
    data: dict[str, Any]
    new: bool = False
    source: Literal["screen", "chat"] = "screen"
    schedule: ScheduleIn | None = None  # one the chat suggested


class SaidIn(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(max_length=workflow_assist.MAX_MESSAGE)
    workflow: dict[str, Any] | None = None  # what the assistant proposed


class AssistIn(BaseModel):
    messages: list[SaidIn] = Field(min_length=1, max_length=200)
    current: dict[str, Any]
    name: str | None = None  # the saved workflow being edited


class PreviewIn(BaseModel):
    data: dict[str, Any]


class RunIn(BaseModel):
    input: str = Field(default="", max_length=wfm.MAX_INPUT)
    dry: bool = False


class ContinueIn(BaseModel):
    decision: Literal["continue", "stop"] = "continue"


def workflows_router(
    state: Any, on_routines_changed: Callable[[], bool | None] | None = None
) -> APIRouter:
    r = APIRouter()
    home = state.home

    def redact(run: wfm.RunView) -> dict[str, Any]:
        mask = redactor_for(secret_values(home))
        return mask(run.to_json())

    def described(name: str) -> dict[str, Any]:
        wf, version = workflow_versions.load(home, name)
        return {**wf.to_json(), "diagram": wf.mermaid(), "version": version}

    def rescheduled() -> bool:
        """Tell the scheduler; True when it took the change up."""
        return on_routines_changed is not None and on_routines_changed() is not False

    @contextlib.contextmanager
    def in_words(status: int = 422):
        try:
            yield
        except wfm.WorkflowError as e:
            raise HTTPException(status, str(e)) from None

    @r.get("/workflows")
    def workflows() -> dict[str, Any]:
        from fathom.core import remote_agents
        from fathom.core.dry_run import enabled_agents

        found, errors = wfm.list_all(home)
        mask = redactor_for(secret_values(home))
        return {
            "workflows": [described(w.name) for w in found],
            "errors": errors,
            "agents": sorted(enabled_agents(home)),
            "remotes": remote_agents.listed_names(home),
            "runs": mask(wfm.runs(home)),
            "waiting": wfm.waiting_count(home),
            "schedules": mask(workflow_schedules.listing(home)),
        }

    @r.post("/workflows/assist")
    def assist(body: AssistIn) -> dict[str, Any]:
        """One answer of the chat that builds a workflow; saves nothing."""
        said = [m.model_dump() for m in body.messages]
        try:
            return workflow_assist.propose(home, said, body.current, body.name)
        except wfm.WorkflowError as e:
            raise HTTPException(422, str(e)) from None
        except BudgetExceeded as e:
            raise HTTPException(429, str(e)) from None
        except ModelNotSetUp as e:
            raise HTTPException(409, str(e)) from None
        except Exception as e:  # noqa: BLE001 - the provider's own errors
            log.warning("the workflow chat failed (%s)", type(e).__name__)
            why = redactor_for(secret_values(home))(" ".join(str(e).split())[:300])
            raise HTTPException(502, f"The model could not answer: {why}") from None

    @r.post("/workflows/preview")
    def preview(body: PreviewIn) -> dict[str, Any]:
        """Check a workflow being drawn and return its diagram, unsaved."""
        try:
            wf = wfm.parse(wfm.from_screen(body.data), "preview")
        except wfm.WorkflowError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "error": None, "diagram": wf.mermaid()}

    @r.put("/workflows/{name}")
    def save(name: str, body: WorkflowIn) -> dict[str, Any]:
        with in_words():
            if body.schedule:  # nothing is saved when it is not valid
                workflow_schedules.check(body.schedule.schedule, body.schedule.input)
            wfm.save(home, name, body.data, new=body.new, source=body.source)
            taken = None
            if body.schedule:
                workflow_schedules.add(
                    home, name, body.schedule.schedule, body.schedule.input,
                    enabled=body.schedule.enabled,
                )
                taken = rescheduled()
        return {**described(name), "rescheduled": taken}

    @r.delete("/workflows/{name}")
    def remove(name: str) -> dict[str, Any]:
        with in_words(404):
            wfm.delete(home, name)
        rescheduled()  # its schedules went too
        return {"deleted": name}

    # -- versions ------------------------------------------------------------------
    @r.get("/workflows/{name}/versions")
    def versions(name: str) -> dict[str, Any]:
        mask = redactor_for(secret_values(home))
        with in_words(404):
            return {"versions": mask(workflow_versions.listing(home, name))}

    @r.get("/workflows/{name}/versions/{n}")
    def version(name: str, n: int) -> dict[str, Any]:
        mask = redactor_for(secret_values(home))
        with in_words(404):
            return mask(workflow_versions.detail(home, name, n))

    @r.post("/workflows/{name}/versions/{n}/restore")
    def restore(name: str, n: int) -> dict[str, Any]:
        with in_words():
            workflow_versions.restore(home, name, n)
            return described(name)

    # -- schedules -----------------------------------------------------------------
    @r.get("/workflow-schedules")
    def schedules() -> dict[str, Any]:
        mask = redactor_for(secret_values(home))
        return {"schedules": mask(workflow_schedules.listing(home))}

    @r.post("/workflows/{name}/schedules")
    def add_schedule(name: str, body: ScheduleIn) -> dict[str, Any]:
        with in_words():
            key = workflow_schedules.add(
                home, name, body.schedule, body.input, enabled=body.enabled
            )
        return {"id": key, "rescheduled": rescheduled()}

    @r.put("/workflow-schedules/{key}")
    def change_schedule(key: str, body: ScheduleChangeIn) -> dict[str, Any]:
        changes = {k: v for k, v in body.model_dump().items() if v is not None}
        with in_words():
            workflow_schedules.update(home, key, changes)
        return {"id": key, "rescheduled": rescheduled()}

    @r.delete("/workflow-schedules/{key}")
    def remove_schedule(key: str) -> dict[str, Any]:
        with in_words(404):
            workflow_schedules.remove(home, key)
        return {"removed": key, "rescheduled": rescheduled()}

    def turn(fn: Any) -> dict[str, Any]:
        with state.turn_lock.turn("a workflow run"):
            try:
                run = fn(state.session())
            except wfm.WorkflowError as e:
                raise HTTPException(422, str(e)) from None
            except BudgetExceeded as e:
                raise HTTPException(429, str(e)) from None
            except ModelNotSetUp as e:
                raise HTTPException(409, str(e)) from None
        return redact(run)

    @r.post("/workflows/{name}/run")
    def run(name: str, body: RunIn) -> dict[str, Any]:
        return turn(lambda s: wfm.start(home, s, name, body.input, dry=body.dry))

    @r.get("/workflow-runs/waiting")
    def waiting_runs() -> dict[str, Any]:
        """Runs stopped at an approval stop, for Waiting for you. (A run
        waiting on a tool's question shows there as that question.)"""
        out = []
        for row in wfm.runs(home):
            if row["status"] != "waiting":
                continue
            with contextlib.suppress(wfm.WorkflowError):
                run = wfm.view(home, None, row["run_id"])
                if run.waiting and run.waiting.get("kind") in ("approval", "remote"):
                    out.append(redact(run))
        return {"runs": out}

    @r.get("/workflow-runs/{run_id}")
    def show_run(run_id: str) -> dict[str, Any]:
        try:
            return redact(wfm.view(home, None, run_id))
        except wfm.WorkflowError as e:
            raise HTTPException(404, str(e)) from None

    @r.post("/workflow-runs/{run_id}")
    def go_on(run_id: str, body: ContinueIn) -> dict[str, Any]:
        return turn(lambda s: wfm.resume(home, s, run_id, body.decision))

    return r

"""Workflows screen API (F-043): draw, check, run and continue agent workflows.

Workflows are settings (``<home>/workflows``): only the owner, through these
routes or the CLI, changes them. Runs are model turns, so starting or
continuing one holds the turn lock like a chat turn does.
"""

from __future__ import annotations

import contextlib
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fathom.core import workflows as wfm
from fathom.core.models import ModelNotSetUp
from fathom.core.redaction import secret_values
from fathom.core.usage import BudgetExceeded
from fathom.web.redact import redactor_for


class WorkflowIn(BaseModel):
    data: dict[str, Any]
    new: bool = False


class PreviewIn(BaseModel):
    data: dict[str, Any]


class RunIn(BaseModel):
    input: str = Field(default="", max_length=wfm.MAX_INPUT)
    dry: bool = False


class ContinueIn(BaseModel):
    decision: Literal["continue", "stop"] = "continue"


def workflows_router(state: Any) -> APIRouter:
    r = APIRouter()
    home = state.home

    def redact(run: wfm.RunView) -> dict[str, Any]:
        mask = redactor_for(secret_values(home))
        return mask(run.to_json())

    def described(wf: wfm.Workflow) -> dict[str, Any]:
        return {**wf.to_json(), "diagram": wf.mermaid()}

    @r.get("/workflows")
    def workflows() -> dict[str, Any]:
        from fathom.core import remote_agents
        from fathom.core.dry_run import enabled_agents

        found, errors = wfm.list_all(home)
        mask = redactor_for(secret_values(home))
        return {
            "workflows": [described(w) for w in found],
            "errors": errors,
            "agents": sorted(enabled_agents(home)),
            "remotes": remote_agents.listed_names(home),
            "runs": mask(wfm.runs(home)),
            "waiting": wfm.waiting_count(home),
        }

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
        try:
            wf = wfm.save(home, name, body.data, new=body.new)
        except wfm.WorkflowError as e:
            raise HTTPException(422, str(e)) from None
        return described(wf)

    @r.delete("/workflows/{name}")
    def remove(name: str) -> dict[str, Any]:
        try:
            wfm.delete(home, name)
        except wfm.WorkflowError as e:
            raise HTTPException(404, str(e)) from None
        return {"deleted": name}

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

"""Settings → Agents, the easy way (F-022): draft, review, create, share.

``/api/settings/agent-kit/...``:

- ``GET templates``; ``POST draft`` ({text, ai} or {template, about, name})
  returns a draft to review (``core/agent_kit.py``); ``POST create`` writes
  the reviewed draft (agent, routine, rules).
- ``GET drafts`` / ``DELETE drafts/{id}``: drafts the orchestrator saved
  from chat with ``draft_agent``.
- ``POST import`` (the ``.zip`` or ``.agent.yaml`` as the request body;
  ``dry_run`` only checks), ``GET export/{name}`` (a download) and
  ``POST copy``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from fathom.core import agent_files, agent_kit
from fathom.core.config import ConfigError
from fathom.core.settings import SettingsError

_NAME = r"^[a-z][a-z0-9-]{0,63}$"


class DraftIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field("", max_length=agent_kit.MAX_REQUEST)
    ai: bool = False
    template: str | None = Field(None, max_length=40)
    about: str = Field("", max_length=500)
    name: str = Field("", max_length=64)


class RuleIn(BaseModel):
    tool: str = Field(max_length=500)
    source: str | None = Field(None, max_length=200)
    when: str | None = Field(None, max_length=1000)
    decision: str = Field("ask", pattern=r"^(allow|ask|deny)$")
    why: str | None = Field(None, max_length=300)
    agent: str | None = Field(None, max_length=100)  # always set to the agent


class AgentDraftIn(BaseModel):
    name: str = Field(pattern=_NAME)
    description: str = Field(max_length=4000)
    tools: list[str] = Field(default_factory=list, max_length=60)
    model: str | None = Field(None, max_length=200)
    prompt: str = Field("", max_length=agent_kit.MAX_PROMPT)
    schedule: str | None = Field(None, max_length=100)
    task: str = Field("", max_length=agent_kit.MAX_REQUEST)
    approvals: list[RuleIn] = Field(
        default_factory=list, max_length=agent_kit.MAX_RULES
    )
    template: str = Field("", max_length=40)
    origin: str = Field("words", max_length=20)
    request: str = Field("", max_length=agent_kit.MAX_REQUEST)


class CreateIn(BaseModel):
    draft: AgentDraftIn
    draft_id: str | None = Field(None, max_length=20)  # a chat draft to remove


class CopyIn(BaseModel):
    source: str = Field(pattern=_NAME)
    name: str = Field(pattern=_NAME)


def agent_kit_router(
    home: Path,
    redactor: Callable[[Any], Any],
    reset_session: Callable[[], None],
    secret_values: Callable[[], list[str]],
    on_routines_changed: Callable[[], bool | None] | None = None,
) -> APIRouter:
    home = Path(home)
    r = APIRouter(prefix="/settings/agent-kit")

    def guarded(fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except (SettingsError, ConfigError, FileExistsError, ValueError) as e:
            raise HTTPException(422, redactor(str(e))) from None

    @r.get("/templates")
    def get_templates() -> dict[str, Any]:
        return {"templates": agent_kit.templates()}

    @r.post("/draft")
    def draft(body: DraftIn) -> dict[str, Any]:
        if body.template is not None:
            return guarded(
                lambda: agent_kit.clean_draft(
                    home,
                    agent_kit.from_template(
                        body.template or "", body.name, body.about, home
                    ),
                )
            )
        if not body.text.strip():
            raise HTTPException(422, "describe what the agent should do")
        make = agent_kit.draft_with_model if body.ai else agent_kit.draft_from_words
        return guarded(lambda: make(home, body.text))

    @r.post("/create")
    def create(body: CreateIn) -> dict[str, Any]:
        d = body.draft.model_dump()
        d["approvals"] = [x.model_dump(exclude_none=True) for x in body.draft.approvals]
        out = guarded(lambda: agent_kit.create_from_draft(home, d))
        if body.draft_id:
            agent_kit.discard_draft(home, body.draft_id)
        reset_session()
        if out["routine"] and on_routines_changed is not None:
            on_routines_changed()
        return out

    @r.get("/drafts")
    def drafts() -> dict[str, Any]:
        return {"drafts": agent_kit.list_drafts(home)}

    @r.delete("/drafts/{draft_id}")
    def discard(draft_id: str) -> dict[str, Any]:
        if not agent_kit.discard_draft(home, draft_id):
            raise HTTPException(404, "no such draft")
        return {"id": draft_id, "removed": True}

    @r.post("/import")
    async def import_agent(
        request: Request,
        filename: Annotated[str, Query(max_length=255)] = "",
        name: Annotated[str | None, Query(pattern=_NAME)] = None,
        replace: bool = False,
        allow_code: bool = False,
        with_approvals: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        chunks: list[bytes] = []
        size = 0
        limit = agent_files.MAX_TOTAL_BYTES * 2
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                raise HTTPException(
                    413, f"the file is larger than {limit // 1024 // 1024} MB"
                )
            chunks.append(chunk)
        data = b"".join(chunks)
        bundles = guarded(lambda: agent_files.read_any(data, filename))
        if name and len(bundles) > 1:
            raise HTTPException(422, "a new name works for one agent at a time")
        if dry_run:
            return {
                "agents": [
                    guarded(lambda b=b: agent_files.check(home, b, name))
                    for b in bundles
                ]
            }
        # check them all before adding any, so a bad one adds nothing
        for b in bundles:
            info = guarded(lambda b=b: agent_files.check(home, b, name))
            if b.has_code and not allow_code:
                raise HTTPException(
                    422,
                    f"{info['name']} includes Python code (tools.py) that runs inside "
                    "Fathom; tick that you trust it to import it",
                )
        out = []
        for b in bundles:
            out.append(
                guarded(
                    lambda b=b: agent_files.install(
                        home,
                        b,
                        name=name,
                        replace=replace,
                        allow_code=allow_code,
                        with_approvals=with_approvals,
                    )
                )
            )
        reset_session()
        return {"agents": out}

    @r.get("/export/{name}")
    def export(name: str, zip: bool = False) -> Response:
        filename, data = guarded(
            lambda: agent_files.export_agent(
                home, name, as_zip=True if zip else None, secrets=secret_values()
            )
        )
        return Response(
            data,
            media_type="application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @r.post("/copy")
    def copy(body: CopyIn) -> dict[str, Any]:
        out = guarded(lambda: agent_files.copy_agent(home, body.source, body.name))
        reset_session()
        return out

    return r

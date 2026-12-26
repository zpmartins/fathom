"""Settings → Agents → Remote agents (F-042): list, check and set A2A agents.

Only the owner changes this list (it lives in the Fathom home). Adding or
removing an agent rebuilds the session so the main agent's tool sees it; a
Run / Ask me / Block change is read at the next call.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fathom.core import dummy
from fathom.core import remote_agents as ra
from fathom.core.secrets import Secrets


class RemoteAgentIn(BaseModel):
    url: str = Field(max_length=500)
    description: str = Field(default="", max_length=400)
    token: str | None = Field(default=None, max_length=64)
    permission: Literal["run", "ask", "block"] | None = None
    new: bool = False


class PermissionIn(BaseModel):
    permission: Literal["run", "ask", "block"] | None = None


def remote_agents_router(state: Any) -> APIRouter:
    r = APIRouter()
    home = state.home

    def described(a: ra.RemoteAgent) -> dict[str, Any]:
        out = a.to_json()
        out["token_set"] = bool(a.token) and Secrets(home).is_set(a.token)
        return out

    @r.get("/settings/remote-agents")
    def listing() -> dict[str, Any]:
        try:
            agents = ra.load(home)
            error = None
        except ra.RemoteAgentError as e:
            agents, error = {}, str(e)
        return {
            "agents": [described(a) for a in agents.values()],
            "error": error,
            "dummy": dummy.enabled(),
        }

    @r.put("/settings/remote-agents/{name}")
    def save(name: str, body: RemoteAgentIn) -> dict[str, Any]:
        try:
            agent = ra.add(
                home,
                name,
                body.url,
                description=body.description,
                token=body.token,
                permission=body.permission,
                replace=not body.new,
            )
        except ra.RemoteAgentError as e:
            raise HTTPException(422, str(e)) from None
        state.reset()  # the main agent's tool lists the agents
        return described(agent)

    @r.delete("/settings/remote-agents/{name}")
    def remove(name: str) -> dict[str, Any]:
        try:
            ra.remove(home, name)
        except ra.RemoteAgentError as e:
            raise HTTPException(404, str(e)) from None
        state.reset()
        return {"deleted": name}

    @r.put("/settings/remote-agents/{name}/permission")
    def permission(name: str, body: PermissionIn) -> dict[str, Any]:
        try:
            return described(ra.set_permission(home, name, body.permission))
        except ra.RemoteAgentError as e:
            raise HTTPException(404, str(e)) from None

    @r.post("/settings/remote-agents/{name}/check")
    def check(name: str) -> dict[str, Any]:
        """Read the agent's Agent Card (its name, skills and address)."""
        try:
            return described(ra.check(home, name))
        except ra.RemoteAgentError as e:
            raise HTTPException(422, str(e)) from None
        except Exception as e:  # noqa: BLE001 - a network failure, in words
            raise HTTPException(502, f"could not reach it ({type(e).__name__})") from None

    return r

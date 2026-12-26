"""Routes for naming styles (F-050): list, add, change, import, export and
delete the owner's own. Styles are settings: only the owner, through these
routes or an editor, changes them. No model is called."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fathom.core import names


class StyleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str
    hint: str = ""
    base: str = "plain"
    picture: str | None = None
    words: dict[str, str | dict[str, str]] = Field(default_factory=dict, max_length=200)

    def data(self) -> dict[str, Any]:
        # words first: a "title" among them never replaces the style's own
        return {**self.words, **self.model_dump(exclude={"words"})}


class ImportIn(BaseModel):
    text: str = Field(max_length=names.MAX_BYTES)


def _failed(e: names.NamesError) -> HTTPException:
    return HTTPException(404 if isinstance(e, names.NoSuchStyle) else 422, str(e))


def names_router(state: Any) -> APIRouter:
    r = APIRouter()
    home = state.home

    @r.get("/names")
    def listed() -> dict[str, Any]:
        styles, errors = names.list_own(home)
        return {
            "styles": [s.to_json() for s in styles],
            "errors": errors,
            "folder": str(names.names_dir(home)),
        }

    @r.post("/names")
    def create(body: StyleIn) -> dict[str, Any]:
        try:
            return names.create(home, body.data()).to_json()
        except names.NamesError as e:
            raise _failed(e) from None

    @r.post("/names/import")
    def add_file(body: ImportIn) -> dict[str, Any]:
        try:
            return names.import_text(home, body.text).to_json()
        except names.NamesError as e:
            raise _failed(e) from None

    @r.put("/names/{style_id}")
    def save(style_id: str, body: StyleIn) -> dict[str, Any]:
        try:
            return names.save(home, style_id, body.data()).to_json()
        except names.NamesError as e:
            raise _failed(e) from None

    @r.get("/names/{style_id}/file")
    def export(style_id: str) -> dict[str, str]:
        """The style's file, in JSON so it passes the secret masking."""
        try:
            return {
                "name": f"{style_id}.yaml",
                "text": names.export_text(home, style_id),
            }
        except names.NamesError as e:
            raise _failed(e) from None

    @r.delete("/names/{style_id}")
    def remove(style_id: str) -> dict[str, str]:
        try:
            names.delete(home, style_id)
        except names.NamesError as e:
            raise _failed(e) from None
        return {"deleted": style_id}

    return r

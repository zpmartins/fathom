"""The web UI's JSON API (F-011) and the built React app.

Every ``/api`` route needs ``Authorization: Bearer <token>`` (see ``auth``);
the static app itself holds no data, so it is served without one. Every JSON
response passes through ``RedactedJSONResponse``: each string in it has every
known secret value (``.env``, model keys, MCP and system secrets) masked, so no
endpoint can return a secret, whatever a page or a message contains.

The server keeps one ``FathomSession``, opened on first use. Its SQLite
connection must not be used by two threads at once, so every use holds
``turn_lock``: turns (``send``, ``resume``) run one at a time, and a read that
arrives during a turn answers with its last result (marked ``busy``) instead of
waiting minutes for the turn. The vault lock still keeps turns apart from the
scheduler's routines and from ``fathom chat``.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import hashlib
import json
import logging
import re
import subprocess
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from typing import Any, Literal, Self

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from fathom.core.agenda import agenda_day, save_reply
from fathom.core.config import ConfigError, load_config
from fathom.core.digest import build_digest, save_digest
from fathom.core.models import ModelNotSetUp, search_setting
from fathom.core.redaction import mask_snippet, secret_values
from fathom.core.scheduler import LOG_FILE
from fathom.core.search.indexer import SYNC_WAIT_S
from fathom.core.secrets import Secrets, set_secret
from fathom.core.session import FathomSession, PendingInterrupt, SessionResult
from fathom.core.text import fold, split_page
from fathom.core.usage import BudgetExceeded
from fathom.core.vault import Vault, VaultError
from fathom.web.agent_kit_api import agent_kit_router
from fathom.web.auth import token_matches
from fathom.web.drafts_api import drafts_router
from fathom.web.files_api import files_router
from fathom.web.import_api import import_router
from fathom.web.local_only import LocalOnly
from fathom.web.names_api import names_router
from fathom.web.network_api import network_router
from fathom.web.redact import redactor_for, shorten
from fathom.web.remote_agents_api import remote_agents_router
from fathom.web.settings_api import settings_router
from fathom.web.stream import CHAT, TurnStops, stream_turn
from fathom.web.today_api import today_router
from fathom.web.work_api import work_router
from fathom.web.workflows_api import workflows_router
from fathom.web.worklog_api import worklog_router

STATIC_DIR = Path(__file__).parent / "static"
_THREAD_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,199}$")
_ROOTS = ("wiki", "raw")
_GENERATED_PAGES = frozenset(
    f"wiki/{n}.md" for n in ("actions", "attention", "overview", "index", "log")
)
_TITLE_LEN = 80
_TAIL = 100
_CACHE_MAX = 500
log = logging.getLogger("fathom.web")
READ_WAIT_S = 0.5
OWNER_WAIT_S = 30.0  # the longest an owner change waits for reads
PATCH_LEN = 20_000  # characters of one file's diff sent to the UI

# Sent on every response. Pages render text from emails and the web, so the
# browser may load nothing from other origins (a remote image in a reply would
# carry data out in its URL), and no other site may frame the app (it is
# signed in through localStorage, so a framed page could be clicked through).
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
    "frame-ancestors 'none'"
)
# Files at the app's root (web/public/): the install manifest and its icons.
PUBLIC_FILES = {
    "manifest.webmanifest": "application/manifest+json",
    "icon-192.png": "image/png",
    "icon-512.png": "image/png",
    "apple-touch-icon.png": "image/png",
    # A service worker that removes the one 0.1.0 installed (ADR-0017).
    "sw.js": "text/javascript",
}
SECURITY_HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


# -- redaction ------------------------------------------------------------------


def make_redactor(home: Path) -> Callable[[Any], Any]:
    """A function that masks every known secret value in a JSON-like value.

    It reads the secrets afresh on every call; for many calls in a row (a
    streamed turn, a long thread) take ``redactor_for(secret_values(home))``."""

    def redact(data: Any) -> Any:
        return redactor_for(secret_values(home))(data)

    return redact


class RedactedJSONResponse(JSONResponse):
    """JSON with every secret value masked (the redactor is set per app)."""

    redactor: Callable[[Any], Any] = staticmethod(lambda d: d)

    def render(self, content: Any) -> bytes:
        return json.dumps(
            type(self).redactor(content), ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")


# -- request bodies ---------------------------------------------------------------


class DigestIn(BaseModel):
    end: date | None = None
    days: int = Field(default=7, ge=1, le=31)


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=100_000)


class HintIn(BaseModel):
    key: str = Field(min_length=1, max_length=500)
    action: Literal["accept", "dismiss"]


class AnswerIn(BaseModel):
    interrupt_id: str | None = None
    value: dict[str, Any]


class McpAnswerIn(BaseModel):
    decision: Literal["approve", "reject"]


class DryRunIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    agent: str | None = Field(None, max_length=80)


class GardenIn(BaseModel):
    decision: Literal["accept", "reject"]
    skip: list[str] = Field(default_factory=list, max_length=500)


class ClipIn(BaseModel):
    url: str = Field(min_length=8, max_length=2000)


class ClipFileIn(BaseModel):
    path: str = Field(min_length=9, max_length=300)


class PageIn(BaseModel):
    path: str
    text: str = Field(max_length=2_000_000)
    etag: str | None = None


class SecretIn(BaseModel):
    name: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=200)
    value: str = Field(min_length=1, max_length=10_000)


# -- helpers ----------------------------------------------------------------------


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            b.get("text", "") if isinstance(b, dict) else str(b) for b in content
        )
    return str(content)


def message_json(
    msg: Any, redact: Callable[[Any], Any] = lambda x: x
) -> dict[str, Any] | None:
    """One chat message for the UI, or None for messages it does not show.

    A long tool result is masked before it is shortened: cut first, a
    secret across the cut would no longer match and half of it would show."""
    kind = getattr(msg, "type", None)
    if kind == "human":
        return {"role": "user", "text": _text(msg.content)}
    if kind == "ai":
        calls = [
            {"id": c.get("id"), "name": c.get("name"), "args": c.get("args")}
            for c in getattr(msg, "tool_calls", None) or []
        ]
        return {"role": "assistant", "text": _text(msg.content), "tool_calls": calls}
    if kind == "tool":
        text = shorten(str(redact(_text(msg.content))))
        return {
            "role": "tool",
            "name": getattr(msg, "name", None),
            "tool_call_id": getattr(msg, "tool_call_id", None),
            "text": text,
        }
    return None


def interrupt_json(p: PendingInterrupt | None) -> dict[str, Any] | None:
    if p is None:
        return None
    return {"thread_id": p.thread_id, "id": p.id, "kind": p.kind, "payload": p.payload}


def result_json(thread_id: str, r: SessionResult) -> dict[str, Any]:
    return {
        "thread_id": thread_id,
        "reply": r.reply,
        "interrupt": interrupt_json(r.interrupt),
        "commit": r.commit,
        "warnings": r.warnings,
        "stopped": r.stopped,
    }


def validate_answer(p: PendingInterrupt, value: dict[str, Any]) -> dict[str, Any]:
    """The resume value for ``p``, checked like the terminal prompts check it."""
    if p.kind == "question":
        answers = value.get("answers")
        n = len(p.payload.get("questions", []))
        if not isinstance(answers, list) or not all(
            isinstance(a, str) for a in answers
        ):
            raise HTTPException(422, "answers must be a list of strings")
        answers = (answers + [""] * n)[:n] if n else answers
        return {"answers": answers}
    kind = value.get("type")
    if p.kind == "note":
        if kind in ("save", "decline"):
            return {"type": kind}
        note = value.get("note")
        if (
            kind == "edit"
            and p.payload.get("action") != "remove"
            and isinstance(note, str)
            and note.strip()
        ):
            return {"type": "edit", "note": note.strip()}
        raise HTTPException(422, "a note answer is save, decline or edit (with note)")
    if p.kind == "limit":
        choices = {"go_on", "stop"} | ({"handover"} if p.payload.get("handover") else set())
        if kind not in choices:
            raise HTTPException(422, f"type must be one of {sorted(choices)}")
        return {"type": kind}
    allowed = {"approve", "reject", "edit"}
    if p.payload.get("always", True) is not False:
        allowed |= {"always_allow", "always_deny"}
    if kind not in allowed:
        raise HTTPException(422, f"type must be one of {sorted(allowed)}")
    out: dict[str, Any] = {"type": kind}
    if kind == "edit":
        if not isinstance(value.get("args"), dict):
            raise HTTPException(422, "an edit needs args (a JSON object)")
        out["args"] = value["args"]
    comment = value.get("comment")
    if isinstance(comment, str) and comment.strip():
        out["comment"] = comment.strip()
        if kind in ("reject", "always_deny"):
            out["message"] = comment.strip()
    return out


def etag(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def vault_file(vault: Vault, rel: str, roots: tuple[str, ...] = _ROOTS) -> Path:
    """``rel`` inside the vault: a ``.md`` file under one of ``roots``, reached
    without a symlink or ``..``; raises 400 otherwise."""
    parts = Path(rel).parts
    if (
        not rel
        or Path(rel).is_absolute()
        or "\\" in rel
        or not parts
        or parts[0] not in roots
        or any(p in ("..", ".", "") or p.startswith(".") for p in parts)
        or not rel.endswith(".md")
    ):
        raise HTTPException(400, f"not a page path: {rel!r}")
    root = vault.root.resolve()
    path = root
    for p in parts:
        path = path / p
        if path.is_symlink():
            raise HTTPException(400, f"not a page path: {rel!r}")
    if not path.resolve().is_relative_to(root):
        raise HTTPException(400, f"not a page path: {rel!r}")
    return path


def _tail_jsonl(path: Path, n: int = _TAIL) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            out.append(item)
    return list(reversed(out))


# -- the app ------------------------------------------------------------------------


BUSY = "Fathom is working on a turn; try again when it ends"


class TurnLock:
    """A lock (as ``threading.Lock``) that runs ``before_release`` each time
    it is released, while still held: a reset asked for during a turn closes
    the session as soon as that turn ends. ``before_turn`` runs as a model
    turn starts, when nothing else uses the session."""

    def __init__(
        self,
        before_release: Callable[[], None],
        before_turn: Callable[[], None] = lambda: None,
    ) -> None:
        self._lock = threading.Lock()
        self._before_release = before_release
        self._before_turn = before_turn
        self.in_turn = False
        self.what = ""  # the running turn, in words

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        return self._lock.acquire(blocking, timeout)

    def release(self) -> None:
        try:
            self._before_release()
        finally:
            self._lock.release()

    def locked(self) -> bool:
        return self._lock.locked()

    @contextlib.contextmanager
    def turn(self, what: str = "an agent run") -> Iterator[None]:
        """Hold the lock for a model turn (``in_turn`` says so meanwhile, and
        ``what`` names it for whoever waits)."""
        with self:
            self.what = what
            self.in_turn = True
            try:
                self._before_turn()
                yield
            finally:
                self.in_turn = False

    def __enter__(self) -> Self:
        self.acquire()
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()


class WebState:
    """The server's one session (opened on first use) and its turn lock."""

    def __init__(self, home: Path, factory: Callable[[Path], FathomSession]):
        self.home = Path(home)
        self.factory = factory
        self.turn_lock = TurnLock(self._close_if_stale, self._take_up_model)
        self.stops = TurnStops()
        self._open_lock = threading.Lock()
        self._session: FathomSession | None = None
        self._stale = False
        self._no_model = False  # the open session has no model that can answer
        self._search_model: Any = None  # what the open session searches with
        self._cache: dict[str, dict[str, Any]] = {}

    def read(
        self, key: str, fn: Callable[[FathomSession], dict[str, Any]]
    ) -> dict[str, Any]:
        """``fn(session)`` under the turn lock; during a turn, the last result."""
        if self.turn_lock.acquire(timeout=READ_WAIT_S):
            try:
                result = fn(self.session())
            finally:
                self.turn_lock.release()
            if len(self._cache) > _CACHE_MAX:
                self._cache.clear()
            self._cache[key] = result
            return {**result, "busy": False}
        if key in self._cache:
            return {**self._cache[key], "busy": True}
        raise HTTPException(503, "Fathom is busy with a turn; try again shortly")

    @property
    def vault(self) -> Vault:
        return Vault(load_config(self.home).vault)

    def session(self) -> FathomSession:
        with self._open_lock:
            if self._session is None:
                self._no_model = not self.model_ready()
                self._search_model = search_setting(self.home)
                self._session = self.factory(self.home)
            return self._session

    def unfinished(self) -> list[str]:
        """The turns running or waiting to run, in words (for a shutdown)."""
        chats = self.stops.unfinished()
        out = [chats] if chats else []
        lock = self.turn_lock
        if lock.in_turn and not (chats and lock.what == CHAT):
            out.append(lock.what)
        return out

    def model_ready(self) -> bool:
        """Can the default model be tried (``fathom.core.model_setup``)?"""
        from fathom.core import dummy
        from fathom.core.model_setup import default_problem

        if dummy.enabled():
            return True
        try:
            return default_problem(load_config(self.home), Secrets(self.home)) is None
        except Exception:  # noqa: BLE001 - a broken config is shown elsewhere
            log.warning("could not tell whether a model is set up")
            return True

    def _take_up_model(self) -> None:
        """A model set up in a terminal (``fathom setup``) while the server
        runs: a session opened without one, or with another search model, is
        replaced before the turn."""
        if self._session is None:
            return
        if (self._no_model and self.model_ready()) or self._search_model_changed():
            self._stale = True
            self._close_if_stale()

    def _search_model_changed(self) -> bool:
        """The open session would build the index for the old model again."""
        if self._session is None or self._search_model is None:
            return False
        now = search_setting(self.home)
        return now is not None and now != self._search_model

    @contextlib.contextmanager
    def owner_change(self) -> Iterator[None]:
        """Hold the turn lock for a change the owner makes from the UI (a page
        save, an undo, an import), and sync the search index after it.

        A turn can hold the vault for minutes, so a change asked for during
        one is refused (409) rather than left waiting."""
        # Reads hold the lock briefly (opening the session can take seconds):
        # wait those out, but not a model turn.
        deadline = time.monotonic() + OWNER_WAIT_S
        while not self.turn_lock.acquire(timeout=READ_WAIT_S):
            if self.turn_lock.in_turn or time.monotonic() > deadline:
                raise HTTPException(409, BUSY)
        try:
            yield
            if self._search_model_changed():
                self._stale = True  # replaced on release
            s = None if self._stale else self._session
            if s is not None:  # inside the lock: a turn shares this index
                with contextlib.suppress(Exception):  # the next turn syncs again
                    s.indexer.sync(wait_s=SYNC_WAIT_S)
        finally:
            self.turn_lock.release()

    def reset(self) -> None:
        """Close the session so the next request opens a fresh one (new
        config, new secrets). During a turn it is closed when the turn ends;
        the request that asked does not wait for it."""
        self._stale = True
        if self.turn_lock.acquire(timeout=READ_WAIT_S):
            self.turn_lock.release()  # closes it

    def _close_if_stale(self) -> None:
        if not self._stale:
            return
        self._stale = False
        with self._open_lock:
            if self._session is not None:
                try:
                    self._session.close()
                except Exception:
                    log.warning("closing the session failed", exc_info=True)
                finally:
                    self._session = None

    def close(self) -> None:
        """Close the session, waiting for a running turn (shutdown)."""
        self._stale = True
        with self.turn_lock:
            pass


class _BearerGate:
    """An ASGI app that passes only requests carrying ``Bearer <token>``.

    ``ending`` is set when the server stops. An MCP client that is connected
    keeps one request open to hear of changes, which never ends by itself;
    it is told the connection is gone, while tool calls run to their end."""

    def __init__(self, inner: Any, token: str) -> None:
        self.inner = inner
        self.token = token
        self.ending = asyncio.Event()

    @staticmethod
    def _listens(scope: Any) -> bool:
        """A request that only waits for news: GET, or since protocol
        2026-07-28 the method the ``Mcp-Method`` header names."""
        return scope.get("method") == "GET" or any(
            k == b"mcp-method" and v == b"subscriptions/listen"
            for k, v in scope.get("headers", [])
        )

    async def _until_ending(self, receive: Any) -> Any:
        """The next message, or a disconnect as soon as the server stops."""
        message = asyncio.ensure_future(receive())
        ending = asyncio.ensure_future(self.ending.wait())
        try:
            await asyncio.wait(
                (message, ending), return_when=asyncio.FIRST_COMPLETED
            )
            if message.done():
                return message.result()
            return {"type": "http.disconnect"}
        finally:
            message.cancel()
            ending.cancel()

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        header = None
        for k, v in scope.get("headers", []):
            if k == b"authorization":
                header = v.decode("latin-1")
                break
        if scope.get("type") == "http" and not token_matches(header, self.token):
            response = JSONResponse(
                {"detail": "missing or wrong token (fathom mcp token)"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return
        if self._listens(scope):
            receive = functools.partial(self._until_ending, receive)
        await self.inner(scope, receive, send)


def _mcp_turner(state: WebState) -> Callable[[Callable[[FathomSession], Any]], Any]:
    """Runs an MCP agent call's turn on the server's session (F-012): it takes
    the turn lock if it is free soon, else the client hears "busy"."""
    from fathom.core.mcp_agents import Busy

    def turner(fn: Callable[[FathomSession], Any]) -> Any:
        lock = state.turn_lock
        # Wait out short reads (opening the session takes seconds), not a turn.
        deadline = time.monotonic() + OWNER_WAIT_S
        while not lock.acquire(timeout=READ_WAIT_S):
            if lock.in_turn or time.monotonic() > deadline:
                raise Busy()
        try:
            lock.what = "an agent run asked for by an MCP client"
            lock.in_turn = True
            try:
                state._take_up_model()
                return fn(state.session())
            finally:
                lock.in_turn = False
        finally:
            lock.release()

    return turner


def _mcp_route(home: Path, token: str, state: WebState) -> tuple[Any, Any, _BearerGate]:
    """Fathom's MCP server and its ``/mcp`` route behind the MCP token."""
    from mcp.server.transport_security import TransportSecuritySettings
    from starlette.routing import Route

    from fathom.core.mcp_server import build_server

    server = build_server(home, turner=_mcp_turner(state))
    web = server.streamable_http_app(
        streamable_http_path="/mcp",
        # Every HTTP request carries the bearer token, which a rebinding page
        # cannot read; the host check would refuse Docker's published port.
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        ),
    )
    inner = next(r for r in web.routes if getattr(r, "path", "") == "/mcp")
    gate = _BearerGate(inner.app, token)  # pyright: ignore[reportAttributeAccessIssue] (mounted sub-app routes)
    return server, Route("/mcp", endpoint=gate), gate


def create_app(
    home: Path,
    token: str,
    factory: Callable[[Path], FathomSession] = FathomSession,
    on_routines_changed: Callable[[], bool | None] | None = None,
    mcp_token: str | None = None,
) -> FastAPI:
    """The FastAPI app for the Fathom home ``home``.

    ``on_routines_changed`` is called after the Settings screen changes a
    routine, so ``fathom serve`` can reschedule without a restart. With
    ``mcp_token``, Fathom's MCP server (F-012) is served at ``/mcp`` over
    streamable HTTP, for clients sending ``Authorization: Bearer <mcp_token>``
    (its own token: the UI's token does not open it, nor it the UI).
    """
    home = Path(home)
    redactor = make_redactor(home)
    response_class = type(
        "AppRedactedJSONResponse",
        (RedactedJSONResponse,),
        {"redactor": staticmethod(redactor)},
    )
    state = WebState(home, factory)
    mcp = _mcp_route(home, mcp_token, state) if mcp_token else None

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if mcp is not None:
            loop, ending = asyncio.get_running_loop(), mcp[2].ending

            def end_listening() -> None:  # called from another thread
                with contextlib.suppress(RuntimeError):  # the loop has closed
                    loop.call_soon_threadsafe(ending.set)

            _app.state.end_listening = end_listening
        try:
            if mcp is None:
                yield
            else:
                async with mcp[0].session_manager.run():
                    yield
        finally:
            if mcp is not None:
                mcp[0].reader.close()
            state.close()

    app = FastAPI(
        lifespan=lifespan,
        title="Fathom",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        default_response_class=response_class,
    )
    app.state.web = state
    app.state.end_listening = lambda: None  # see lifespan
    if mcp is not None:
        app.router.routes.insert(0, mcp[1])  # before the UI's catch-all

    @app.exception_handler(StarletteHTTPException)
    async def masked_error(request: Request, exc: StarletteHTTPException) -> Any:
        """An error's detail can quote a file or a config value: mask it as
        every other response is masked."""
        detail = exc.detail
        if exc.status_code >= 400 and detail is not None:
            detail = await run_in_threadpool(redactor, detail)
        return await http_exception_handler(
            request, StarletteHTTPException(exc.status_code, detail, exc.headers)
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError) -> Any:
        """422 without the request's own values: a rejected body may hold a
        secret (a new API key) that no redaction knows yet."""
        errors = [
            {k: e[k] for k in ("type", "loc", "msg") if k in e} for e in exc.errors()
        ]
        return JSONResponse({"detail": jsonable_encoder(errors)}, status_code=422)

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Any) -> Any:
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    # Outermost: a request from anywhere but the computer Fathom runs on is
    # refused before any route, the MCP endpoint included (ADR-0017).
    app.add_middleware(LocalOnly)

    def require_token(request: Request) -> None:
        if not token_matches(request.headers.get("authorization"), token):
            raise HTTPException(401, "missing or wrong token")

    api = APIRouter(prefix="/api", dependencies=[Depends(require_token)])

    def check_thread(thread_id: str) -> str:
        if not _THREAD_RE.match(thread_id):
            raise HTTPException(400, "bad thread id")
        return thread_id

    def run_turn(thread_id: str, fn: Callable[[], SessionResult]) -> dict[str, Any]:
        with state.turn_lock.turn():
            try:
                result = fn()
            except HTTPException:
                raise
            except BudgetExceeded as e:
                raise HTTPException(429, redactor(str(e))) from None
            except ModelNotSetUp as e:
                raise HTTPException(409, redactor(str(e))) from None
            except Exception as e:  # noqa: BLE001 - the UI shows the message
                detail = redactor(f"{type(e).__name__}: {e}")
                raise HTTPException(500, detail) from None
        return result_json(thread_id, result)

    # -- health -----------------------------------------------------------------
    @api.get("/health")
    def health() -> dict[str, Any]:
        from fathom.core import dummy

        return {
            "ok": True,
            "dummy": dummy.enabled(),
            "model_ready": state.model_ready(),
        }

    # -- chat ---------------------------------------------------------------------
    @api.get("/threads")
    def threads(limit: int = 50) -> dict[str, Any]:
        return state.read(f"threads:{limit}", lambda s: _threads(s, limit))

    def _threads(s: FathomSession, limit: int) -> dict[str, Any]:
        pending = {p.thread_id for p in s.pending_threads()}
        out = []
        for tid in s.thread_ids(max(1, min(limit, 200))):
            title = ""
            for m in s.messages(tid):
                if getattr(m, "type", None) == "human":
                    title = " ".join(_text(m.content).split())[:_TITLE_LEN]
                    break
            out.append({"id": tid, "title": title or tid, "pending": tid in pending})
        return {"threads": out}

    @api.post("/threads")
    def new_thread() -> dict[str, Any]:
        return {"id": str(uuid.uuid4())}

    @api.get("/threads/{thread_id}")
    def thread(thread_id: str) -> dict[str, Any]:
        check_thread(thread_id)

        def read(s: FathomSession) -> dict[str, Any]:
            mask = redactor_for(secret_values(home))
            msgs = [j for m in s.messages(thread_id) if (j := message_json(m, mask))]
            return {
                "id": thread_id,
                "messages": msgs,
                "pending": interrupt_json(s.pending(thread_id)),
            }

        running = thread_id in state.stops.running()
        try:
            out = state.read(f"thread:{thread_id}", read)
        except HTTPException as e:
            if e.status_code != 503 or not running:
                raise
            # A turn holds the session and this thread was never read: say
            # it is running, so the UI can wait for it and offer Stop.
            return {
                "id": thread_id,
                "messages": [],
                "pending": None,
                "busy": True,
                "running": True,
            }
        out["running"] = running
        return out

    def streamed(thread_id: str, fn: Any) -> StreamingResponse:
        return stream_turn(
            thread_id=thread_id,
            fn=fn,
            turn_lock=state.turn_lock,
            stops=state.stops,
            secrets=lambda: secret_values(home),
            redactor=redactor,
            result_json=result_json,
        )

    @api.post("/threads/{thread_id}/messages", response_model=None)
    def send(
        thread_id: str, body: MessageIn, stream: bool = False
    ) -> dict[str, Any] | StreamingResponse:
        """One turn; with ``?stream=true``, its steps and reply as events."""
        check_thread(thread_id)

        def turn(on_event: Any = None, should_stop: Any = None) -> SessionResult:
            s = state.session()
            if s.pending(thread_id) is not None:
                raise HTTPException(409, "this thread is waiting for an answer")
            return s.send(thread_id, body.text, on_event, should_stop)

        if stream:
            return streamed(thread_id, turn)
        return run_turn(thread_id, turn)

    @api.post("/threads/{thread_id}/stop")
    def stop(thread_id: str) -> dict[str, Any]:
        """Stop the thread's running turn after its current step."""
        check_thread(thread_id)
        if not state.stops.stop(thread_id):
            raise HTTPException(404, "no turn is running on this thread")
        return {"stopping": True}

    # -- approvals and questions --------------------------------------------------
    @api.get("/approvals")
    def approvals() -> dict[str, Any]:
        return state.read(
            "approvals",
            lambda s: {"pending": [interrupt_json(p) for p in s.pending_threads()]},
        )

    @api.post("/approvals/{thread_id}", response_model=None)
    def answer(
        thread_id: str, body: AnswerIn, stream: bool = False
    ) -> dict[str, Any] | StreamingResponse:
        check_thread(thread_id)

        def turn(on_event: Any = None, should_stop: Any = None) -> SessionResult:
            s = state.session()
            current = s.pending(thread_id)
            if current is None:
                raise HTTPException(404, "nothing is waiting on this thread")
            if body.interrupt_id is not None and body.interrupt_id != current.id:
                raise HTTPException(409, "already answered; reload")
            value = validate_answer(current, body.value)
            result = s.resume(thread_id, value, on_event, should_stop)
            day = agenda_day(thread_id)
            if day is not None:  # a calendar read that waited: keep its events
                with contextlib.suppress(Exception):
                    save_reply(home, day, result)
            return result

        if stream:
            return streamed(thread_id, turn)
        return run_turn(thread_id, turn)

    # -- agent dry run: what it would read, call and write ---------
    @api.post("/dry-run")
    def dry_run_turn(body: DryRunIn) -> dict[str, Any]:
        from fathom.core import dry_run

        with state.turn_lock.turn("a dry run"):
            try:
                report = dry_run.run(
                    state.session(),
                    body.message,
                    body.agent,
                    known_agents=lambda: dry_run.enabled_agents(home),
                )
            except dry_run.DryRunError as e:
                raise HTTPException(422, str(e)) from None
            except BudgetExceeded as e:
                raise HTTPException(429, redactor(str(e))) from None
            except ModelNotSetUp as e:
                raise HTTPException(409, redactor(str(e))) from None
            except Exception as e:  # noqa: BLE001 - the UI shows the message
                raise HTTPException(500, redactor(f"{type(e).__name__}: {e}")) from None
        out = report.to_json()
        out["reply"] = redactor(out["reply"]) if out["reply"] else out["reply"]
        return out

    # -- write calls from MCP clients waiting for the owner (F-028) -----------------
    @api.get("/mcp/pending")
    def mcp_pending() -> dict[str, Any]:
        from fathom.core import mcp_write

        redact = redactor_for(secret_values(home))
        return {
            "pending": [
                mcp_write.describe(i, redact) for i in mcp_write.items(home, "pending")
            ]
        }

    @api.post("/mcp/pending/{approval_id}")
    def mcp_answer(approval_id: str, body: McpAnswerIn) -> dict[str, Any]:
        from fathom.core import mcp_write

        try:
            item = mcp_write.answer(home, approval_id, body.decision == "approve")
        except KeyError:
            raise HTTPException(404, "nothing is waiting with that id") from None
        except ValueError as e:
            raise HTTPException(409, str(e)) from None
        except RuntimeError as e:  # the vault is busy with a turn: still waiting
            raise HTTPException(409, f"{e}; it still waits") from None
        redact = redactor_for(secret_values(home))
        return mcp_write.describe(item, redact)

    # -- themes from the graph (F-030) --------------------------------------------
    @api.get("/themes")
    def themes_list() -> dict[str, Any]:
        from fathom.core import themes as th

        return th.find_themes(state.vault).as_json()

    # -- the gardener's change set (F-029) ----------------------------------------
    def _garden_json(data: dict[str, Any] | None) -> dict[str, Any] | None:
        if data is None:
            return None
        redact = redactor_for(secret_values(home))
        out = dict(data)
        out["changes"] = [
            {**c, "reason": redact(c["reason"]), "diff": redact(c["diff"])}
            for c in data.get("changes", [])
        ]
        out["notes"] = [redact(n) for n in data.get("notes", [])]
        return out

    @api.get("/gardener")
    def gardener_state() -> dict[str, Any]:
        from fathom.core import gardener

        st = gardener.state(home)
        return {**st, "current": _garden_json(st["current"])}

    @api.post("/gardener/run")
    def gardener_run() -> dict[str, Any]:
        from fathom.core import gardener

        days = gardener.archive_days(load_config(home))
        s = gardener.run(home, state.vault, archive_after_days=days)
        return {"current": _garden_json(s.as_json() if s.changes else None)}

    @api.post("/gardener/{set_id}")
    def gardener_answer(set_id: str, body: GardenIn) -> dict[str, Any]:
        from fathom.core import gardener

        try:
            s = gardener.answer(
                home, state.vault, set_id, body.decision == "accept", body.skip
            )
        except gardener.GardenerError as e:
            raise HTTPException(409, str(e)) from None
        except RuntimeError as e:  # the vault is busy with a turn: still waiting
            raise HTTPException(409, f"{e}; it still waits") from None
        return {
            "id": s.id,
            "status": s.status,
            "applied": len(s.applied),
            "skipped": len(s.skipped),
            "commit": s.commit,
        }

    # -- "always allow" suggestions from the owner's own approvals ----------------
    # -- wider intake (F-032) ------------------------------------------------------
    @api.post("/clip")
    def clip_page(body: ClipIn) -> dict[str, Any]:
        """Save a web page in raw/web/ (no model)."""
        from fathom.core.clipper import ClipError, clip
        from fathom.core.worklog import VaultBusy

        def busy() -> None:
            raise VaultBusy("Fathom is busy with a turn; try again in a minute")

        try:
            got = clip(
                state.vault,
                body.url,
                allow_private=load_config(home).clip.allow_private,
                secret_values=secret_values(home),
                on_wait=busy,
            )
        except ClipError as e:
            raise HTTPException(400, str(e)) from None
        except VaultBusy as e:
            raise HTTPException(409, str(e)) from None
        return got.as_json()

    @api.post("/clip/file")
    def clip_file(body: ClipFileIn) -> dict[str, Any]:
        """One agent turn that files a clipped page into the wiki."""
        from fathom.core.clipper import FOLDER, ingest_request

        rel = body.path
        parts = PurePosixPath(rel).parts
        if (
            not rel.startswith(FOLDER + "/")
            or ".." in parts
            or len(parts) != 3
            or not rel.endswith(".md")
        ):
            raise HTTPException(400, "not a clipped page")
        file = state.vault.root / rel
        if file.is_symlink() or not file.is_file():
            raise HTTPException(404, "no such clipped page")
        thread_id = f"clip-{datetime.now():%Y-%m-%d-%H%M%S}"

        def turn() -> SessionResult:
            return state.session().send(thread_id, ingest_request(rel))

        return run_turn(thread_id, turn)

    @api.get("/slides")
    def slides(path: str) -> dict[str, Any]:
        """A wiki page as a Marp slide deck (no model)."""
        from fathom.core.slides import page_slides

        if not path.startswith("wiki/") or not path.endswith(".md"):
            raise HTTPException(400, "slides are made from wiki pages")
        file = vault_file(state.vault, path)
        if not file.is_file():
            raise HTTPException(404, "no such page")
        deck = page_slides(file.read_text(encoding="utf-8", errors="replace"), path)
        return {"deck": deck, "name": f"{file.stem}-slides.md"}

    @api.get("/approval-hints")
    def approval_hints() -> dict[str, Any]:
        from fathom.core.approval_hints import suggestions

        return {"hints": [h.to_json() for h in suggestions(home)]}

    @api.post("/approval-hints")
    def answer_hint(body: HintIn) -> dict[str, Any]:
        from fathom.core.approval_hints import accept, dismiss

        if body.action == "dismiss":
            dismiss(home, body.key)
            return {"key": body.key, "saved": False}
        try:
            hint = accept(home, body.key)
        except KeyError:
            raise HTTPException(404, "no such suggestion; reload") from None
        except (ValueError, ConfigError) as e:
            raise HTTPException(422, str(e)) from None
        return {"key": hint.key, "saved": True, "rule": hint.to_json()}

    # -- knowledge ------------------------------------------------------------------
    @api.get("/wiki/tree")
    def wiki_tree() -> dict[str, Any]:
        vault = state.vault
        root = vault.root
        files: list[dict[str, Any]] = []
        for top in _ROOTS:
            base = root / top
            if not base.is_dir() or base.is_symlink():
                continue
            for p in sorted(base.rglob("*.md")):
                rel = p.relative_to(root)
                if p.is_symlink() or any(part.startswith(".") for part in rel.parts):
                    continue
                files.append({"path": rel.as_posix(), "editable": top == "wiki"})
        return {"files": files}

    @api.get("/wiki/page")
    def wiki_page(path: str) -> dict[str, Any]:
        from fathom.core.graph import build_graph

        vault = state.vault
        file = vault_file(vault, path)
        if not file.is_file():
            raise HTTPException(404, "no such page")
        text = file.read_text(encoding="utf-8", errors="replace")
        fm, _ = split_page(text)
        backlinks: list[dict[str, Any]] = []
        links: list[dict[str, Any]] = []
        with contextlib.suppress(Exception):  # the page shows without links
            g = build_graph(vault)
            key = fold(file.stem)
            if key in g and g.nodes[key].get("path") == path:

                def node(n: str, kind: str) -> dict[str, Any]:
                    d = g.nodes[n]
                    return {
                        "id": n,
                        "title": d.get("title", n),
                        "path": d.get("path"),
                        "type": d.get("type", "page"),
                        "kind": kind,
                    }

                seen: set[str] = set()
                for u, _, d in g.in_edges(key, data=True):
                    if u not in seen:
                        seen.add(u)
                        backlinks.append(node(u, d.get("kind", "")))
                seen = set()
                for _, v, d in g.out_edges(key, data=True):
                    if v not in seen:
                        seen.add(v)
                        links.append(node(v, d.get("kind", "")))
        # The response masks secret values; saving the masked text back would
        # overwrite them, so a page that holds one is read-only here.
        redacted = redactor(text) != text
        return {
            "path": path,
            "text": text,
            "frontmatter": json.loads(json.dumps(fm, default=str)),
            "etag": etag(text),
            "editable": path.startswith("wiki/") and not redacted,
            "redacted": redacted,
            "backlinks": backlinks,
            "links": links,
        }

    @api.put("/wiki/page")
    def save_page(body: PageIn) -> dict[str, Any]:
        vault = state.vault
        file = vault_file(vault, body.path, roots=("wiki",))
        with state.owner_change(), vault.lock():
            if file.exists():
                current = file.read_text(encoding="utf-8", errors="replace")
                if body.etag != etag(current):
                    raise HTTPException(409, "the page changed since you opened it")
                if redactor(current) != current:
                    raise HTTPException(
                        409,
                        "this page holds a secret value, which the web UI masks; "
                        "edit it in the vault instead",
                    )
            elif body.etag is not None:
                raise HTTPException(409, "the page was removed since you opened it")
            vault.commit_owner_edits()  # other edits keep their own commit
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(body.text, encoding="utf-8")
            sha = vault.commit(f"owner edit: {body.path}")
        return {"path": body.path, "commit": sha, "etag": etag(body.text)}

    # -- search (F-010) -----------------------------------------------------------------
    @api.get("/search")
    def search(
        q: str,
        type: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Hybrid search over the wiki, as ``fathom search`` (keyword fallback).

        It opens its own index connection, so it answers during a turn; it
        does not sync the index (each turn and owner edit does that)."""
        from fathom.core.search.indexer import open_indexer

        query = " ".join(q.split())
        if not query:
            raise HTTPException(400, "type something to search for")
        if len(query) > 500:
            raise HTTPException(400, "the search is too long")
        cfg = load_config(home)
        indexer = open_indexer(cfg, Vault(cfg.vault), Secrets(home))
        try:
            result = indexer.search(
                query, max(1, min(limit, 50)), type=type or None, layer="wiki"
            )
        finally:
            indexer.close()
        # Generated lists repeat what the real pages say: show them last.
        hits = sorted(result.hits, key=lambda h: h.path in _GENERATED_PAGES)
        # A snippet can cut a secret in half, which the response's full-value
        # masking cannot see.
        values = secret_values(home) if hits else []
        return {
            "query": query,
            "mode": result.mode,
            "note": result.note,
            "hits": [
                {
                    "path": h.path,
                    "stem": h.stem,
                    "type": h.type,
                    "title": h.title,
                    "snippet": mask_snippet(h.snippet, values),
                }
                for h in hits
            ],
        }

    # -- activity ---------------------------------------------------------------------
    @api.get("/activity")
    def activity() -> dict[str, Any]:
        vault = state.vault
        commits: list[dict[str, Any]] = []
        try:
            out = subprocess.run(
                ["git", "log", f"-n{_TAIL}", "--format=%H%x1f%aI%x1f%an%x1f%s"],
                cwd=vault.root,
                capture_output=True,
                text=True,
                check=True,
            ).stdout
            for line in out.splitlines():
                sha, at, author, subject = (line.split("\x1f") + ["", "", ""])[:4]
                commits.append(
                    {"sha": sha, "at": at, "author": author, "subject": subject}
                )
        except (OSError, subprocess.CalledProcessError):
            pass
        return {
            "routine_runs": _tail_jsonl(home / LOG_FILE),
            "approvals": _tail_jsonl(home / "audit.jsonl"),
            "commits": commits,
        }

    # -- wiki health (F-024) -------------------------------------------------------------
    @api.get("/wiki-health")
    def wiki_health_report(weeks: int = Query(8, ge=0, le=52)) -> dict[str, Any]:
        from fathom.core.evals import latest_run
        from fathom.core.health import wiki_health

        report = wiki_health(state.vault, weeks=weeks).as_json()
        return {**report, "eval": latest_run(home)}

    # -- the weekly "what changed" digest ---------------------------------------------
    @api.get("/digest")
    def digest(end: str | None = None, days: int = 7) -> dict[str, Any]:
        try:
            end_day = date.fromisoformat(end) if end else None
        except ValueError:
            raise HTTPException(422, "end must be a date (YYYY-MM-DD)") from None
        return build_digest(state.vault, end_day, days)

    @api.post("/digest")
    def save_digest_page(body: DigestIn) -> dict[str, Any]:
        """Save the period's digest as a wiki page, in its own commit."""
        with state.owner_change():
            try:
                d = build_digest(state.vault, body.end, body.days)
                path, sha = save_digest(state.vault, d)
            except VaultError as e:
                raise HTTPException(500, str(e)) from None
        return {"path": path, "commit": sha}

    # -- what a commit changed, and undoing it -------------------------------------------
    @api.get("/commits/{sha}")
    def commit(sha: str) -> dict[str, Any]:
        from fathom.core.history import HistoryError, commit_details

        try:
            details = commit_details(state.vault, sha).as_json()
        except HistoryError as e:
            raise HTTPException(404, str(e)) from None
        values = secret_values(home)
        mask = redactor_for(values)
        for f in details["files"]:
            # Mask first, then cut: a secret cut in half would not match.
            f["patch"] = shorten(mask(f["patch"]), PATCH_LEN)
        return details

    @api.post("/commits/{sha}/undo")
    def undo(sha: str) -> dict[str, Any]:
        from fathom.core.history import HistoryError, undo_commit

        vault = state.vault
        with state.owner_change():
            try:
                new, warnings = undo_commit(vault, sha)
            except HistoryError as e:
                raise HTTPException(409, str(e)) from None
            except Exception as e:  # noqa: BLE001 - undo_commit put the files back
                detail = redactor(f"{type(e).__name__}: {e}")
                raise HTTPException(500, detail) from None
        return {"commit": new, "warnings": warnings}

    # -- progress dashboards (F-006) ----------------------------------------------------
    @api.get("/dashboard")
    def dashboard(days: int = 90) -> dict[str, Any]:
        from datetime import date

        from fathom.core.progress import MAX_DAYS, progress_history
        from fathom.core.status_pages import dashboard_data

        if not 7 <= days <= MAX_DAYS:
            raise HTTPException(400, f"days must be between 7 and {MAX_DAYS}")
        vault = state.vault
        today = date.today()
        data = dashboard_data(vault, today, include_closed=True)
        return {
            "today": today.isoformat(),
            "initiatives": data["initiatives"],
            "platforms": data["platforms"],
            "communities": data["communities"],
            "history": progress_history(vault, today, days),
        }

    # -- code analysis (F-027) ---------------------------------------------------------
    @api.get("/code/analysis")
    def code_analysis(platform: str | None = None) -> dict[str, Any]:
        """The analysis of each bound repository (of one platform), worked out
        now from the last sync and the wiki. Read-only: nothing is written."""
        from fathom.core import code as code_mod
        from fathom.core import code_analysis as ca

        repos = load_config(home).code.repos
        root = state.vault.root
        pages = ca.wiki_pages(root)
        out: list[dict[str, Any]] = []
        for name, rc in sorted(repos.items()):
            if platform and (rc.platform or "") != platform:
                continue
            row: dict[str, Any] = {"repository": name, "platform": rc.platform}
            try:
                row["report"] = ca.report(home, root, name, rc, repos, pages=pages)
            except code_mod.CodeError as e:
                row["error"] = str(e)
            row["path"] = code_mod.page_path(name, ca.analysis_stem(name))
            row["synced"] = code_mod.load_state(home, name).get("synced")
            out.append(row)
        return {"repos": out}

    # -- settings: secrets (write-only) -------------------------------------------------
    @api.post("/secrets")
    def put_secret(body: SecretIn) -> dict[str, Any]:
        set_secret(home, body.name, body.value)
        state.reset()  # the MCP servers and models pick the new value up
        return {"name": body.name, "set": True}

    # -- actions and meetings (F-004, F-003) --------------------------------------------
    api.include_router(work_router(state, run_turn))
    api.include_router(today_router(state, run_turn))
    api.include_router(drafts_router(state, run_turn))
    api.include_router(network_router(state))
    api.include_router(workflows_router(state, on_routines_changed))
    api.include_router(names_router(state))
    api.include_router(remote_agents_router(state))
    api.include_router(import_router(state, run_turn, lambda: secret_values(home)))
    api.include_router(files_router(state, run_turn, lambda: secret_values(home)))
    api.include_router(worklog_router(state))

    # -- settings: agents, models, routines, MCP servers, secret status ------------------
    api.include_router(
        settings_router(home, redactor, state.reset, on_routines_changed)
    )
    api.include_router(
        agent_kit_router(
            home,
            redactor,
            state.reset,
            lambda: secret_values(home),
            on_routines_changed,
        )
    )

    app.include_router(api)

    # -- the React app ------------------------------------------------------------------
    if (STATIC_DIR / "index.html").is_file():
        if (STATIC_DIR / "assets").is_dir():
            app.mount(
                "/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets"
            )

        @app.get("/{rest:path}", include_in_schema=False)
        def spa(rest: str) -> FileResponse:
            if rest.startswith("api/"):
                raise HTTPException(404)
            if rest in PUBLIC_FILES and (STATIC_DIR / rest).is_file():
                # The browser checks the worker for updates on every load.
                fresh = {"Cache-Control": "no-cache"} if rest == "sw.js" else None
                return FileResponse(
                    STATIC_DIR / rest, media_type=PUBLIC_FILES[rest], headers=fresh
                )
            return FileResponse(STATIC_DIR / "index.html")

    else:

        @app.get("/", include_in_schema=False)
        def no_build() -> HTMLResponse:
            return HTMLResponse(
                "<h1>Fathom</h1><p>The web app is not built. Run "
                "<code>npm ci &amp;&amp; npm run build</code> in <code>web/</code>, "
                "then restart <code>fathom serve</code>. The API is up.</p>"
            )

    return app

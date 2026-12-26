"""Persistent MCP sessions on a background event loop, exposed as sync tools.

The session runner is synchronous and the MCP SDK's client is async-only,
so ``McpHub`` owns a daemon thread running an asyncio loop. Each server gets
one long-lived task that opens its session, loads its tools and then waits for
``close()``: the session is entered and exited in the same task, as anyio's
cancel scopes require. Tool calls are scheduled onto that loop and awaited
from the caller's thread with a timeout.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import threading
from collections.abc import AsyncIterator, Callable, Iterable
from contextlib import asynccontextmanager
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool
from mcp import Client, StdioServerParameters
from mcp.client.sse import sse_client
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client  # pyright: ignore[reportPrivateImportUsage] (SDK 2 helper, not re-exported)
from mcp.types import (
    CallToolResult,
    EmbeddedResource,
    ResourceLink,
    TextContent,
    TextResourceContents,
    Tool,
)

from fathom.core.mcp_config import (
    McpServerCfg,
    expand_secrets,
    redact_secrets,
    referenced_secret_names,
)
from fathom.core.secrets import Secrets

MAX_RESULT_CHARS = 20_000
TRUNCATED_SUFFIX = "… (truncated)"
_CLOSE_TIMEOUT_S = 10
_MAX_TOOL_PAGES = 1000
log = logging.getLogger("fathom.mcp_hub")


def _leaf(exc: BaseException) -> BaseException:
    """The first non-group exception inside (possibly nested) exception groups."""
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return exc


def _one_line(exc: BaseException) -> str:
    exc = _leaf(exc)
    text = str(exc).strip()
    if isinstance(exc, KeyError) and exc.args:
        text = str(exc.args[0])
    first = text.splitlines()[0].strip() if text else ""
    return first or type(exc).__name__


def _as_text(result: CallToolResult) -> str:
    """The text of a tool result; other content shows as ``[kind address]``."""
    parts = []
    for block in result.content:
        if isinstance(block, TextContent):
            parts.append(block.text)
        elif isinstance(block, ResourceLink):
            kind = "image" if (block.mime_type or "").startswith("image/") else "file"
            parts.append(f"[{kind} {block.uri}]")
        elif isinstance(block, EmbeddedResource):
            res = block.resource
            if isinstance(res, TextResourceContents):
                parts.append(res.text)
            else:
                image = (res.mime_type or "").startswith("image/")
                parts.append("[image]" if image else "[file]")
        else:  # image, audio
            parts.append(f"[{block.type}]")
    if result.is_error and not parts:
        return "MCP tool returned an error with empty content."
    return "\n".join(parts)


@asynccontextmanager
async def connect(conn: dict[str, Any]) -> AsyncIterator[Client]:
    """A connected client for the details ``mcp_config.expand_secrets`` gives.

    ``mode="legacy"`` opens with the ``initialize`` handshake every MCP server
    knows. The SDK's default first sends a request from the 2026-07-28
    protocol, which an older server or a proxy in front of it may not answer.
    """
    if conn["transport"] == "stdio":
        params = {k: v for k, v in conn.items() if k != "transport"}
        async with Client(
            stdio_client(StdioServerParameters(**params)), mode="legacy"
        ) as client:
            yield client
        return
    url, headers = conn["url"], conn.get("headers")
    if conn["transport"] == "sse":
        async with Client(sse_client(url, headers=headers), mode="legacy") as client:
            yield client
        return
    async with (
        create_mcp_http_client(headers=headers) as http,
        # one failed call must not end the session for the calls after it
        Client(
            streamable_http_client(
                url, http_client=http, keep_open_on_network_error=True
            ),
            mode="legacy",
        ) as client,
    ):
        yield client


async def _load_tools(client: Client) -> list[BaseTool]:
    """Every tool the server offers (all pages), as async LangChain tools."""
    tools: list[BaseTool] = []
    cursor: str | None = None
    for _ in range(_MAX_TOOL_PAGES):
        page = await client.list_tools(cursor=cursor)
        tools += [_async_tool(client, t) for t in page.tools]
        cursor = page.next_cursor
        if not cursor:
            return tools
    raise RuntimeError(f"more than {_MAX_TOOL_PAGES} pages of tools")


def _async_tool(client: Client, tool: Tool) -> BaseTool:
    async def call(**arguments: Any) -> str:
        return _as_text(await client.call_tool(tool.name, arguments))

    hints = tool.annotations
    return StructuredTool(
        name=tool.name,
        description=tool.description or "",
        args_schema=tool.input_schema,
        coroutine=call,
        # the protocol's own names (readOnlyHint ...), as _hints reads them
        metadata=hints.model_dump(by_alias=True) if hints else None,
    )


_HINTS = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")


def _hints(tool: BaseTool) -> dict[str, Any]:
    """The server's annotations for a tool (``readOnlyHint`` ...): the
    outside-content guard reads them (a hint can only make a tool count as
    changing things, see ``outside_content.reads_only``)."""
    meta = getattr(tool, "metadata", None) or {}
    return {k: meta[k] for k in _HINTS if isinstance(meta.get(k), bool)}


class McpHub:
    """One persistent session per configured MCP server, opened on first use."""

    def __init__(
        self,
        servers: dict[str, McpServerCfg],
        secrets: Secrets,
        timeout_s: int = 60,
        extra_secret_names: Iterable[str] = (),
        on_tools: Callable[[str, list[BaseTool]], None] | None = None,
    ) -> None:
        """``extra_secret_names``: more env vars whose values are masked in
        what the servers return, such as corporate systems' ``auth_env`` (a
        value only in the environment, not in ``.env``, is otherwise unknown).
        ``on_tools(server, tools)`` is called once a server has started, with
        the tools it offers (``mcp_tools.recorder`` records them); a failing
        callback is logged and never stops the server."""
        self._on_tools = on_tools
        self._servers = dict(servers)
        self._secrets = secrets
        self._secret_names = sorted(
            set(referenced_secret_names(self._servers)) | set(extra_secret_names)
        )
        self.timeout_s = timeout_s
        self.errors: dict[str, str] = {}
        self._tools: dict[str, list[BaseTool]] = {}
        self._raw: dict[str, dict[str, BaseTool]] = {}  # unwrapped, by name
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._lock = threading.Lock()  # guards _closed and _server_locks
        self._server_locks: dict[str, threading.Lock] = {}
        self._closed = False
        self._loop = asyncio.new_event_loop()
        self._stop = asyncio.Event()  # used only on the hub loop
        self._thread = threading.Thread(
            target=self._run_loop, name="fathom-mcp-hub", daemon=True
        )
        self._thread.start()

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    # ----------------------------------------------------------------- public

    def server_names(self) -> list[str]:
        return sorted(self._servers)

    def tools(self, server: str) -> list[BaseTool]:
        """The server's tools as sync wrappers; ``[]`` when it failed to start."""
        if server not in self._servers:
            raise KeyError(f"MCP server {server!r} is not configured")
        self._refuse_hub_thread()
        with self._lock:
            lock = self._server_locks.setdefault(server, threading.Lock())
        with lock:  # one start per server; other servers start concurrently
            if server in self._tools:
                return list(self._tools[server])
            if server in self.errors:
                return []
            if self._closed:
                return []
            try:
                raw = self._start(server)
            except Exception as exc:  # noqa: BLE001 - any start failure is isolated
                self.errors[server] = self._redact(_one_line(exc))
                return []
            self._raw[server] = {t.name: t for t in raw}
            self._tools[server] = [self._wrap(server, t) for t in raw]
            if self._on_tools is not None:
                try:
                    self._on_tools(server, list(raw))
                except Exception as exc:  # noqa: BLE001 - recording is best effort
                    log.warning("tools of MCP server %s not recorded: %s", server, exc)
            return list(self._tools[server])

    def start(self, servers: Iterable[str]) -> None:
        """Start the configured ``servers`` concurrently (about one ``timeout_s``
        at most in all); failures land in ``errors``. Unknown names are ignored."""
        self._refuse_hub_thread()
        names = [n for n in dict.fromkeys(servers) if n in self._servers]
        if not names:
            return
        if len(names) == 1:
            self.tools(names[0])
            return
        pool = concurrent.futures.ThreadPoolExecutor(
            max_workers=len(names), thread_name_prefix="fathom-mcp-start"
        )
        try:
            concurrent.futures.wait([pool.submit(self.tools, n) for n in names])
        finally:  # on Ctrl-C, don't wait for the starts (each is bounded anyway)
            pool.shutdown(wait=False, cancel_futures=True)

    def close(self) -> None:
        """Exit every session and stop the loop. Safe to call more than once."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
        if self._loop.is_running():
            fut = asyncio.run_coroutine_threadsafe(self._shutdown(), self._loop)
            try:
                fut.result(_CLOSE_TIMEOUT_S)
            except Exception:  # noqa: BLE001 - closing must not raise
                fut.cancel()
            self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(_CLOSE_TIMEOUT_S)
        if not self._thread.is_alive():
            self._loop.close()

    # ---------------------------------------------------------------- private

    def _refuse_hub_thread(self) -> None:
        """Waiting on the hub loop from its own thread would block it for timeout_s."""
        if threading.current_thread() is self._thread:
            raise RuntimeError(
                "McpHub tools are synchronous: call them from another thread, "
                "not from the hub's event loop"
            )

    def _redact(self, text: str) -> str:
        return redact_secrets(text, self._secrets, self._secret_names)

    def redact(self, text: str) -> str:
        """``text`` with ``.env`` values, the servers' ``${NAME}`` values and
        the extra secret names' values masked."""
        return self._redact(text)

    def _start(self, server: str) -> list[BaseTool]:
        """Open the server's session on the hub loop and return its tools (async)."""
        from fathom.core import dummy

        if dummy.enabled():
            raise RuntimeError("dummy mode: MCP servers are not started")
        conn = expand_secrets(self._servers[server], self._secrets)
        ready: concurrent.futures.Future[list[BaseTool]] = concurrent.futures.Future()

        async def hold_session() -> None:
            try:
                async with connect(conn) as client:
                    ready.set_result(await _load_tools(client))
                    await self._stop.wait()
            except BaseException as exc:
                if not ready.done():
                    ready.set_exception(exc)
                if not isinstance(exc, Exception):
                    raise

        def spawn() -> None:
            self._tasks[server] = self._loop.create_task(hold_session())

        self._loop.call_soon_threadsafe(spawn)
        try:
            return ready.result(self.timeout_s)
        except TimeoutError:
            self._loop.call_soon_threadsafe(lambda: self._tasks[server].cancel())
            raise TimeoutError(
                f"timed out after {self.timeout_s}s starting the server"
            ) from None
        except asyncio.CancelledError:
            raise RuntimeError("start cancelled") from None
        except Exception:
            raise
        except BaseException:  # Ctrl-C or exit while waiting: abandon the start
            self._loop.call_soon_threadsafe(lambda: self._tasks[server].cancel())
            raise

    async def _shutdown(self) -> None:
        self._stop.set()
        tasks = list(self._tasks.values())
        if tasks:
            _, pending = await asyncio.wait(tasks, timeout=_CLOSE_TIMEOUT_S - 2)
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.wait(pending, timeout=1)

    def _call(self, server: str, tool: BaseTool, args: dict[str, Any]) -> str:
        self._refuse_hub_thread()
        if self._closed:
            return f"Error: {server}: the MCP hub is closed"
        try:
            fut = asyncio.run_coroutine_threadsafe(tool.ainvoke(args), self._loop)
        except RuntimeError as exc:  # loop already closed
            return self._redact(f"Error: {server}: {_one_line(exc)}")
        try:
            result = fut.result(self.timeout_s)
        except TimeoutError:
            fut.cancel()
            return f"Error: {server}: timed out after {self.timeout_s}s"
        except Exception as exc:  # noqa: BLE001 - errors go back to the agent
            return self._redact(f"Error: {server}: {_one_line(exc)}")
        except BaseException:  # Ctrl-C or exit: stop the remote call and let it through
            fut.cancel()
            raise
        text = self._redact(result)
        if len(text) > MAX_RESULT_CHARS:
            text = text[:MAX_RESULT_CHARS] + TRUNCATED_SUFFIX
        return text

    def call_full(
        self, server: str, tool_name: str, args: dict[str, Any], max_chars: int
    ) -> str:
        """Call one tool from Fathom's own code and return its whole text
        result (up to ``max_chars``), not cut to ``MAX_RESULT_CHARS``: a file's
        bytes come back as base64. Errors are returned as ``Error: ...``.

        The text is not masked: it is data for code, never shown as is."""
        if server not in self._servers:
            return f"Error: MCP server {server!r} is not configured"
        self.tools(server)  # starts it
        tool = self._raw.get(server, {}).get(tool_name)
        if tool is None:
            why = self.errors.get(server)
            return f"Error: {server}: " + (why or f"no tool named {tool_name!r}")
        if self._closed:
            return f"Error: {server}: the MCP hub is closed"
        try:
            fut = asyncio.run_coroutine_threadsafe(tool.ainvoke(args), self._loop)
            result = fut.result(self.timeout_s)
        except TimeoutError:
            fut.cancel()
            return f"Error: {server}: timed out after {self.timeout_s}s"
        except Exception as exc:  # noqa: BLE001 - errors go back to the caller
            return self._redact(f"Error: {server}: {_one_line(exc)}")
        text = result
        if len(text) > max_chars:
            return f"Error: {server}: the result is larger than {max_chars} characters"
        return text

    def _wrap(self, server: str, tool: BaseTool) -> BaseTool:
        def run(**kwargs: Any) -> str:
            return self._call(server, tool, kwargs)

        return StructuredTool(
            name=tool.name,
            description=tool.description,
            args_schema=tool.args_schema,  # pyright: ignore[reportArgumentType] (MCP tools always carry a schema)
            func=run,
            metadata=_hints(tool),
        )

"""Run the web app on a background thread, beside the routine scheduler."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path

import uvicorn

from fathom.web.app import create_app

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class WebServer:
    """uvicorn on its own thread; ``stop`` lets running requests finish.

    ``begin_stop`` asks for that without waiting; ``running`` and
    ``unfinished`` then say whether, and for what, the server is waiting."""

    def __init__(
        self,
        home: Path,
        token: str,
        host: str,
        port: int,
        on_routines_changed: Callable[[], bool | None] | None = None,
        mcp_token: str | None = None,
    ) -> None:
        self.app = create_app(
            home, token, on_routines_changed=on_routines_changed, mcp_token=mcp_token
        )
        self.server = uvicorn.Server(
            uvicorn.Config(self.app, host=host, port=port, log_level="warning")
        )
        self.thread = threading.Thread(
            target=self.server.run, name="fathom-web", daemon=True
        )

    def start(self, timeout_s: float = 15.0) -> None:
        """Start serving; raise ``RuntimeError`` if the port cannot be bound."""
        self.thread.start()
        deadline = time.monotonic() + timeout_s
        while not self.server.started:
            if not self.thread.is_alive() or time.monotonic() > deadline:
                self.stop()
                cfg = self.server.config
                raise RuntimeError(
                    f"could not start the web UI on {cfg.host}:{cfg.port}"
                )
            time.sleep(0.05)

    def begin_stop(self) -> None:
        self.server.should_exit = True
        # A connected MCP client keeps a request open for as long as it runs.
        self.app.state.end_listening()

    def running(self) -> bool:
        return self.thread.is_alive()

    def unfinished(self) -> list[str]:
        """What a stop waits for, in words; empty once the server ended."""
        if not self.running():
            return []
        if turns := self.app.state.web.unfinished():
            return turns
        busy = self.server.server_state
        if busy.connections or busy.tasks:
            return ["a request to the web app"]
        return ["the connections to your MCP servers"]

    def stop(self) -> None:
        self.begin_stop()
        if self.thread.is_alive():
            self.thread.join()


def browser_url(host: str, port: int, token: str) -> str:
    """The address to open; the token rides in the fragment (never sent)."""
    shown = host if host in LOOPBACK else "127.0.0.1"
    if ":" in shown:
        shown = f"[{shown}]"
    return f"http://{shown}:{port}/#token={token}"

"""Fake calendar MCP server for tests (stdio). Every call is logged to ``$FAKE_LOG``."""

from __future__ import annotations

import json
import os

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

EVENTS = {
    "e1": {"title": "Budget review", "start": "2026-12-07T10:00"},
    "e2": {"title": "1:1 with Ana", "start": "2026-12-07T15:00"},
}

mcp = MCPServer("fake-calendar", log_level="WARNING")


def log_call(tool: str, **args: object) -> None:
    """Append one JSON line per call to ``$FAKE_LOG`` (when set)."""
    path = os.environ.get("FAKE_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(
                json.dumps({"tool": tool, "args": args, "pid": os.getpid()}) + "\n"
            )


@mcp.tool()
def list_events(day: str) -> str:
    """List the events on a day (YYYY-MM-DD): one line per event."""
    log_call("list_events", day=day)
    hits = [
        f"{eid}\t{e['start']}\t{e['title']}"
        for eid, e in EVENTS.items()
        if e["start"].startswith(day)
    ]
    return "\n".join(hits) if hits else f"no events on {day}"


@mcp.tool()
def get_event(id: str) -> str:
    """Read one event by id."""
    log_call("get_event", id=id)
    e = EVENTS.get(id)
    if e is None:
        raise ToolError(f"no event {id}")
    return f"{e['title']} at {e['start']}"


@mcp.tool()
def create_event(title: str, start: str) -> str:
    """Create an event."""
    log_call("create_event", title=title, start=start)
    return f"created {title!r} at {start}"


if __name__ == "__main__":
    mcp.run()

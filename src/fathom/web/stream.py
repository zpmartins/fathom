"""Streamed turns for the web UI: Server-Sent Events, and Stop.

A streamed turn runs on a worker thread under the server's turn lock, like any
turn, and sends what happens as ``data: <json>`` lines:

- ``{"type": "reply", "id", "text"}``: the reply so far (the whole text, not a
  delta), for the agent message ``id``;
- ``{"type": "tool_call", ...}`` and ``{"type": "tool_result", ...}``: the
  agent's steps (see ``fathom.core.session``);
- ``{"type": "done", ...}``: the turn's result, as the non-streamed endpoints
  return it (``stopped`` is true when Stop ended it);
- ``{"type": "error", "status", "detail"}``: the turn failed or was refused.

Every event passes through the redactor, like every JSON response. Reply text
arrives a token at a time, and a secret value can be split across tokens, so
the reply is masked as a whole and its last ``longest secret - 1`` characters
are held back until more text (or the end of the turn) shows what they are.
"""

from __future__ import annotations

import json
import queue
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from fathom.core.models import ModelNotSetUp
from fathom.core.session import OnEvent, SessionResult, ShouldStop, TurnEvent
from fathom.core.usage import BudgetExceeded
from fathom.web.redact import redactor_for, shorten

CHAT = "a chat reply"  # what TurnLock.what says during a chat turn
TurnFn = Callable[[OnEvent, ShouldStop], SessionResult]


class ReplyBuffer:
    """Reply text per agent message, masked, with a possible secret held back.

    Each event carries the whole reply so far, so masking stays simple and
    safe; to keep that cheap, ``add`` reports at most every ``every`` seconds
    (``flush`` reports what is left before any other event)."""

    def __init__(
        self,
        redact: Callable[[str], str],
        hold: int,
        every: float = 0.08,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.redact = redact
        self.hold = max(0, hold)
        self.every = every
        self.clock = clock
        self.text: dict[str, str] = {}
        self._last = float("-inf")
        self._pending: str | None = None

    def add(self, msg_id: str, text: str) -> dict[str, Any] | None:
        self.text[msg_id] = self.text.get(msg_id, "") + text
        self._pending = msg_id
        if self.clock() - self._last < self.every:
            return None
        return self.flush()

    def flush(self) -> dict[str, Any] | None:
        msg_id, self._pending = self._pending, None
        if msg_id is None:
            return None
        self._last = self.clock()
        masked = self.redact(self.text[msg_id])
        shown = masked[: max(0, len(masked) - self.hold)]
        return {"type": "reply", "id": msg_id, "text": shown}


class TurnStops:
    """The Stop flags of the turns running now, by thread id."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._flags: dict[str, threading.Event] = {}
        self._tool: str | None = None  # turns run one at a time

    def start(self, thread_id: str) -> threading.Event | None:
        """A Stop flag for a new turn, or None if one runs on the thread."""
        flag = threading.Event()
        with self._lock:
            if thread_id in self._flags:
                return None
            self._flags[thread_id] = flag
        return flag

    def end(self, thread_id: str, flag: threading.Event) -> None:
        with self._lock:
            if self._flags.get(thread_id) is flag:
                del self._flags[thread_id]
                self._tool = None

    def stop(self, thread_id: str) -> bool:
        with self._lock:
            flag = self._flags.get(thread_id)
        if flag is None:
            return False
        flag.set()
        return True

    def running(self) -> list[str]:
        with self._lock:
            return sorted(self._flags)

    def note(self, event: TurnEvent) -> None:
        """Keep the tool the running turn is using, from its events."""
        kind = event.get("type")
        if kind == "tool_call":
            self._tool = str(event.get("name") or "") or None
        elif kind in ("tool_result", "token"):
            self._tool = None

    def unfinished(self) -> str | None:
        """The running and waiting chat turns in words, None without any."""
        n = len(self.running())
        if not n:
            return None
        what = CHAT if n == 1 else f"{n} chat replies"
        tool = self._tool
        return f"{what} (using {tool})" if tool else what


def _sse(data: Any) -> str:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


def stream_turn(
    *,
    thread_id: str,
    fn: TurnFn,
    turn_lock: Any,  # app.TurnLock
    stops: TurnStops,
    secrets: Callable[[], list[str]],
    redactor: Callable[[Any], Any],
    result_json: Callable[[str, SessionResult], dict[str, Any]],
) -> StreamingResponse:
    """Run ``fn(on_event, should_stop)`` as a streamed turn.

    The secret values are read once for the turn (``secrets``), not for every
    token; the final ``done`` event goes through the full ``redactor``."""
    events: queue.Queue[dict[str, Any] | None] = queue.Queue()
    values = secrets()
    mask = redactor_for(values)
    buffer = ReplyBuffer(
        lambda s: str(mask(s)), max((len(v) for v in values), default=1) - 1
    )

    def on_event(e: TurnEvent) -> None:
        kind = e.get("type")
        stops.note(e)
        if kind == "token":
            reply = buffer.add(str(e.get("id") or ""), str(e.get("text") or ""))
            if reply is not None:
                events.put(reply)
            return
        if (reply := buffer.flush()) is not None:
            events.put(reply)
        e = mask(e)
        if kind == "tool_result":
            e["text"] = shorten(str(e.get("text") or ""))
        events.put(e)

    # Registered before the lock: Stop works while the turn waits its turn.
    # One streamed turn per thread, so Stop always reaches the right one.
    started = stops.start(thread_id)
    if started is None:
        raise HTTPException(409, "a turn is already running on this thread")
    flag = started

    def work() -> None:
        try:
            with turn_lock.turn(CHAT):
                try:
                    if flag.is_set():
                        result = SessionResult(None, None, None, stopped=True)
                    else:
                        result = fn(on_event, flag.is_set)
                finally:
                    stops.end(thread_id, flag)
            if (reply := buffer.flush()) is not None:
                events.put(reply)
            out = result_json(thread_id, result)
            events.put(redactor({"type": "done", **out}))
        except HTTPException as e:
            stops.end(thread_id, flag)
            events.put({"type": "error", "status": e.status_code, "detail": e.detail})
        except BudgetExceeded as e:
            stops.end(thread_id, flag)
            events.put({"type": "error", "status": 429, "detail": redactor(str(e))})
        except ModelNotSetUp as e:
            stops.end(thread_id, flag)
            events.put({"type": "error", "status": 409, "detail": redactor(str(e))})
        except Exception as e:  # noqa: BLE001 - the UI shows the message
            stops.end(thread_id, flag)
            detail = redactor(f"{type(e).__name__}: {e}")
            events.put({"type": "error", "status": 500, "detail": detail})
        finally:
            events.put(None)

    threading.Thread(target=work, name=f"turn-{thread_id}", daemon=True).start()

    def body() -> Iterator[str]:
        while (item := events.get()) is not None:
            yield _sse(item)

    return StreamingResponse(
        body(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

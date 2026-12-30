"""Stopping ``fathom serve``: finish what is running, say what that is, and
quit at once when asked twice.

The first Ctrl-C (or SIGTERM) starts nothing new and lets running work end, so
a turn or routine commits its edits. That can take minutes with a slow model,
so the terminal says what is unfinished, again when it changes, and every so
often in between. A second Ctrl-C does not wait.
"""

from __future__ import annotations

import contextlib
import logging
import os
import signal
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

POLL_S = 0.2
QUIET_S = 0.7  # a stop shorter than this needs no explanation
FIRST_REMINDER_S = 10.0
REMINDER_S = 30.0
SETTLED_S = 1.0  # a change is told once it has lasted this long
# One key press can arrive twice: the terminal signals the whole process group,
# and a parent such as ``uv run`` may pass the signal on as well.
SAME_PRESS_S = 0.5
QUIT_NOW = (
    "\nQuit without waiting. The unfinished work is lost; pages it had already "
    "changed stay changed in your vault.\n"
)
log = logging.getLogger("fathom.stopping")


class CtrlC:
    """The SIGINT handler while serving: the first press raises
    ``KeyboardInterrupt``, one during the stop ends the process at once."""

    def __init__(self) -> None:
        self.stopping = False
        self._pressed = float("-inf")
        self._previous: Any = None

    def install(self) -> None:
        self._previous = signal.getsignal(signal.SIGINT)
        if self._previous is not signal.SIG_IGN:  # e.g. started with nohup
            signal.signal(signal.SIGINT, self._handle)

    def restore(self) -> None:
        if self._previous is not None:
            signal.signal(signal.SIGINT, self._previous)

    def _handle(self, _signum: int, _frame: Any) -> None:
        now = time.monotonic()
        last, self._pressed = self._pressed, now
        if not self.stopping:
            self.stopping = True
            raise KeyboardInterrupt
        if now - last >= SAME_PRESS_S:
            quit_now()


def quit_now() -> None:
    """End the process without waiting for any thread. Worker threads would
    otherwise hold the interpreter open until their model call returns."""
    # os.write: a handler can interrupt a print, which cannot be re-entered.
    try:
        os.write(sys.__stderr__.fileno() if sys.__stderr__ else 2, QUIT_NOW.encode())
    finally:
        os._exit(130)


def running_jobs(scheduler: Any, names: dict[str, str]) -> list[str]:
    """The scheduled jobs handed to a worker and not finished yet."""
    # APScheduler 3 has no public list of these; the events cannot be used, as
    # a short job's "finished" can come before its "submitted".
    out = []
    for executor in list(getattr(scheduler, "_executors", {}).values()):
        for job_id in list(getattr(executor, "_instances", {})):
            out.append(f'the scheduled job "{names.get(job_id, job_id)}"')
    return out


def _listed(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _seconds(s: float) -> str:
    whole = int(s)
    return f"{whole} s" if whole < 60 else f"{whole // 60} min {whole % 60} s"


def wait_and_tell(
    still_running: Callable[[], bool],
    unfinished: Callable[[], list[str]],
    say: Callable[[str], None],
    can_press: bool,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Block while ``still_running()``, telling what is ``unfinished()``."""
    start = clock()
    said: list[str] | None = None
    seen: list[str] = []
    seen_at = remind_at = 0.0
    while still_running():
        waited = clock() - start
        if waited >= QUIET_S:
            now = unfinished()
            if now != seen:
                seen, seen_at = now, waited
            changed = now != said and waited - seen_at >= SETTLED_S
            if said is None and now:
                say(
                    f"Waiting for {_listed(now)} to finish, so that nothing is "
                    "left half done."
                )
                if can_press:
                    say("Press Ctrl+C again to quit now and lose that work.")
                said, remind_at = now, waited + FIRST_REMINDER_S
            elif now and (changed or waited >= remind_at):
                hint = " Ctrl+C quits now." if can_press else ""
                say(f"Still waiting for {_listed(now)} ({_seconds(waited)}).{hint}")
                said, remind_at = now, waited + REMINDER_S
        sleep(POLL_S)
    say("Fathom has stopped.")


def stop_serving(
    scheduler: Any, web: Any, tell: Callable[[str], None], can_press: bool
) -> None:
    """Stop the web UI and the scheduler, waiting for running work to end."""

    def say(text: str) -> None:
        # In ``fathom serve | tee log`` the same Ctrl-C ends tee: a print then
        # fails (Rich exits the program), which must not cut the wait short.
        with contextlib.suppress(Exception, SystemExit):
            tell(text)

    say("Stopping Fathom...")
    for noisy in ("apscheduler", "mcp"):  # their own notes on stopping
        logging.getLogger(noisy).setLevel(logging.WARNING)
    names = {job.id: job.name for job in scheduler.get_jobs()}
    scheduler.pause()  # no routine starts while a chat reply finishes

    def shut_scheduler() -> None:
        try:
            scheduler.shutdown(wait=True)
        except Exception:
            log.warning("stopping the scheduler failed", exc_info=True)

    if web is not None:
        web.begin_stop()
    jobs = threading.Thread(target=shut_scheduler, name="fathom-stop", daemon=True)
    jobs.start()
    wait_and_tell(
        lambda: jobs.is_alive() or (web is not None and web.running()),
        lambda: (
            (web.unfinished() if web is not None else [])
            + running_jobs(scheduler, names)
        ),
        say,
        can_press,
    )

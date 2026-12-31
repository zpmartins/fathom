"""Workflows on a timer (F-043).

``config.yaml`` holds them, so only the owner changes them (ADR-0016)::

    workflow_schedules:
      status-update-3f2a:            # a name of the schedule's own
        workflow: status-update
        schedule: "0 16 * * 5"       # crontab, like a routine's
        input: the Kelp weekly sync  # what each run starts with
        enabled: false               # optional: keep it, but don't run it

A workflow can have several, for example one for each project. ``fathom
serve`` runs them on the routines' thread, one at a time. A scheduled run is
the same run as pressing Run: it stops at an approval stop or a tool that
asks and shows in Waiting for you. While a schedule's last run still waits,
the schedule starts no new one. Outcomes go to ``routines.log`` and to the
notices (``notify:``) under ``workflow:<name>``.
"""

from __future__ import annotations

import logging
import secrets
from datetime import date
from pathlib import Path
from typing import Any

from fathom.core import workflows as wfm
from fathom.core.config import FathomConfig, WorkflowScheduleCfg, load_config
from fathom.core.cron import cron_trigger

JOB_PREFIX = "workflow:"
MAX_SCHEDULES = 20  # for one workflow
OUTCOMES = {"done": "done", "waiting": "waiting", "stopped": "done"}
log = logging.getLogger("fathom.workflow_schedules")


def wanted(cfg: FathomConfig) -> dict[str, tuple[str, WorkflowScheduleCfg]]:
    """The scheduler's jobs: job id → (schedule's name, schedule)."""
    return {
        f"{JOB_PREFIX}{key}": (key, entry)
        for key, entry in cfg.workflow_schedules.items()
        if entry.enabled
    }


def listing(home: Path) -> list[dict[str, Any]]:
    """Every schedule with its next run and the last run it started."""
    from fathom.core.settings import _next_run

    last = wfm.last_scheduled(home)
    return [
        {
            "id": key,
            "workflow": e.workflow,
            "schedule": e.schedule,
            "input": e.input,
            "enabled": e.enabled,
            "next_run": _next_run(e.schedule) if e.enabled else None,
            "last_run": last.get(key),
            "problem": _problem(home, e.workflow),
        }
        for key, e in load_config(home).workflow_schedules.items()
    ]


def _problem(home: Path, name: str) -> str | None:
    """Why a run of ``name`` could not start now, if it could not."""
    try:
        wfm._check_agents(home, wfm.load(home, name))
    except wfm.WorkflowError as e:
        return str(e)
    return None


def _exists(home: Path, name: str) -> bool:
    try:
        return wfm._path(home, name).is_file()
    except wfm.WorkflowError:
        return False


def check(schedule: Any, input_text: Any = "") -> tuple[str, str]:
    """A schedule and its input, checked; raises WorkflowError in words."""
    cron = wfm._text(schedule, "the schedule", 100, required=True)
    try:
        cron_trigger(cron)
    except ValueError as e:
        raise wfm.WorkflowError(f"the schedule {cron!r} is not valid: {e}") from None
    return cron, wfm._text(input_text, "the input", wfm.MAX_INPUT)


def _edit(home: Path, change: Any) -> None:
    from fathom.core.settings import SettingsError, _mapping, edit_config

    def apply(data: Any) -> None:
        entries = _mapping(data, "workflow_schedules")
        change(entries)
        if not entries:
            del data["workflow_schedules"]

    try:
        edit_config(home, apply)
    except SettingsError as e:
        raise wfm.WorkflowError(str(e)) from None


def add(
    home: Path, workflow: str, schedule: Any, input_text: Any = "", *, enabled: bool = True
) -> str:
    """Put ``workflow`` on a timer; returns the schedule's name."""
    cron, text = check(schedule, input_text)
    if not _exists(home, workflow):
        raise wfm.WorkflowError(f"no workflow named {workflow!r}")
    key = f"{workflow}-{secrets.token_hex(2)}"

    def change(entries: Any) -> None:
        mine = [e for e in entries.values() if e.get("workflow") == workflow]
        if len(mine) >= MAX_SCHEDULES:
            raise wfm.WorkflowError(f"a workflow has at most {MAX_SCHEDULES} schedules")
        entry: dict[str, Any] = {"workflow": workflow, "schedule": cron}
        if text:
            entry["input"] = text
        if not enabled:
            entry["enabled"] = False
        entries[key] = entry

    _edit(home, change)
    return key


def update(home: Path, key: str, changes: dict[str, Any]) -> None:
    """Change a schedule's ``schedule``, ``input`` or ``enabled``."""

    def change(entries: Any) -> None:
        entry = _entry(entries, key)
        cron, text = check(
            changes.get("schedule", entry.get("schedule")),
            changes.get("input", entry.get("input", "")),
        )
        entry["schedule"] = cron
        entry.pop("input", None)
        if text:
            entry["input"] = text
        if "enabled" in changes:
            entry.pop("enabled", None)
            if not changes["enabled"]:
                entry["enabled"] = False

    _edit(home, change)


def _entry(entries: Any, key: str) -> Any:
    if key not in entries:
        raise wfm.WorkflowError(f"no workflow schedule named {key!r}")
    return entries[key]


def remove(home: Path, key: str) -> None:
    def change(entries: Any) -> None:
        _entry(entries, key)
        del entries[key]

    _edit(home, change)


def remove_all(home: Path, workflow: str) -> None:
    """Drop every schedule of ``workflow`` (it is being deleted)."""
    if not any(
        e.workflow == workflow for e in load_config(home).workflow_schedules.values()
    ):
        return

    def change(entries: Any) -> None:
        for key in [k for k, e in entries.items() if e.get("workflow") == workflow]:
            del entries[key]

    _edit(home, change)


def _execute(home: Path, key: str, entry: WorkflowScheduleCfg) -> tuple[str, str] | None:
    """``(outcome, thread)`` of one scheduled run; None when it is left out
    because the last one is still going on. May raise."""
    from fathom.core.session import FathomSession

    last = wfm.last_scheduled(home).get(key)
    if last and last["status"] == "waiting":
        log.info("skipping %s: %s is waiting for you", key, last["run_id"])
        return "waiting", last["run_id"]
    if last and last["status"] == "running" and not wfm._stale(home, last["run_id"]):
        log.info("skipping %s: %s is still going on", key, last["run_id"])
        return None
    with FathomSession(home) as session:
        run = wfm.start(home, session, entry.workflow, entry.input, schedule=key)
    return OUTCOMES.get(run.status, "error"), run.run_id


def scheduled_run(home: Path, key: str) -> None:
    """What the scheduler runs: one run of the schedule ``key``, without
    prompting. Logs the outcome; never raises."""
    from fathom.core import notify
    from fathom.core.scheduler import _head, _log_line

    home = Path(home)
    try:
        entry = load_config(home).workflow_schedules.get(key)
    except Exception:
        log.warning("workflow schedule %s: config.yaml doesn't load", key, exc_info=True)
        return
    if entry is None or not entry.enabled:  # removed as it was about to start
        return
    label = f"{JOB_PREFIX}{entry.workflow}"
    before = _head(home)
    try:
        result = _execute(home, key, entry)
    except Exception as e:  # noqa: BLE001 - one run must not stop the others
        log.warning("workflow %s failed (%s: %s)", entry.workflow, type(e).__name__, e)
        # No run to name: one notice a day for each schedule.
        result = "error", f"{key}-{date.today():%Y-%m-%d}"
    if result is None:
        return
    outcome, thread = result
    after = _head(home)
    commit = after if after is not None and after != before else None
    try:
        _log_line(home, label, outcome, thread, commit)
    except Exception:  # noqa: BLE001
        log.warning("could not write the routine log")
    notify.announce(home, label, outcome, thread, key=f"{JOB_PREFIX}{key}")

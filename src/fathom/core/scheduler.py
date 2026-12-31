"""In-process scheduler: runs routine files on their cron schedules.

``build_scheduler`` adds one job per enabled routine that has a ``schedule``
(standard cron: weekday 0 and 7 are Sunday; see ``fathom.core.cron``).
All jobs share a one-thread executor, so one routine runs at a time, and a
routine that is still running (or paused) is not started a second time.

``scheduled_run`` is what a job does, like ``fathom run NAME --no-input``: it
never prompts and never lets an exception escape. Each run appends one JSON
line to ``<home>/routines.log`` and, when ``config.yaml`` has a ``notify``
section, sends a short notice for the outcomes it lists (``fathom.core.notify``).
Before ``daily-brief`` runs, today's agenda cache is refreshed
(``fathom.core.agenda``), so the Today screen shows the day's calendar,
and every minute a check sends a notice before each meeting on it
(``fathom.core.prep``). Capture from email (``fathom.core.mail_capture``)
checks the mailbox on its own schedule, with no model. Workflows on a timer
(``workflow_schedules:``) run beside the routines, one at a time with them
(``fathom.core.workflow_schedules``).
"""

from __future__ import annotations

import functools
import json
import logging
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.background import BackgroundScheduler

from fathom.core import (
    backup,
    code,
    digest,
    gardener,
    issue_todos,
    mail_capture,
    notify,
    prep,
    themes,
    workflow_schedules,
)
from fathom.core.agenda import refresh_agenda
from fathom.core.config import load_config
from fathom.core.cron import cron_trigger
from fathom.core.inbox import InboxListError, InboxResult, list_thread, run_inbox
from fathom.core.routines import discover_routines, routine_thread, run_routine
from fathom.core.session import FathomSession
from fathom.core.vault import Vault

LOG_FILE = "routines.log"
AGENDA_ROUTINE = "daily-brief"  # refreshes today's agenda before it runs
MISFIRE_GRACE_S = 3600
log = logging.getLogger("fathom.scheduler")


def build_scheduler(home: Path, run: Callable[[str], None]) -> BackgroundScheduler:
    """A scheduler with one cron job per enabled, scheduled routine (not started)."""
    # Routines run one at a time; a backup (a slow push, up to 5 minutes)
    # has its own thread so it never holds a routine up, and so do meeting
    # prep notices, which must go out on time.
    scheduler = BackgroundScheduler(
        executors={
            "default": ThreadPoolExecutor(1),
            "backup": ThreadPoolExecutor(1),
            "prep": ThreadPoolExecutor(1),
        }
    )
    sync_jobs(scheduler, Path(home), run)
    return scheduler


def _log_line(
    home: Path, routine: str, outcome: str, thread: str | None, commit: str | None
) -> None:
    line = {
        "at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "routine": routine,
        "outcome": outcome,
        "thread": thread,
        "commit": commit,
    }
    with (Path(home) / LOG_FILE).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(line, ensure_ascii=False) + "\n")


def _inbox_outcome(result: InboxResult) -> str:
    if result.waiting:
        return "waiting"
    if result.failed and not result.handled:
        return "error"
    return "done"


def _thread_of(name: str, day: date) -> str:
    return list_thread(day) if name == "inbox" else routine_thread(name, day)


def _head(home: Path) -> str | None:
    """The vault's latest commit, or None when it cannot be read."""
    try:
        return Vault(load_config(home).vault).head()
    except Exception:  # noqa: BLE001 - only used to tell whether a run committed
        return None


def _execute(
    home: Path, name: str, day: date
) -> tuple[str, str | None, str | None]:
    """``(outcome, thread, commit)`` of one run on ``day``; may raise."""
    routine = discover_routines(home).get(name)
    if routine is None:
        raise ValueError(f"no routine file for '{name}'")
    with FathomSession(home) as session:
        if name == "inbox":
            # Held across the run so the before/after commit range is ours.
            with session.vault.lock(on_wait=session.on_lock_wait):
                before = session.vault.head()
                thread = _thread_of(name, day)
                try:
                    result = run_inbox(session)
                except InboxListError:
                    return "error", thread, None
                after = session.vault.head()
            commit = after if after != before else None
            return _inbox_outcome(result), thread, commit
        prefix = f"routine-{name}-"
        for p in session.pending_threads():
            if p.thread_id.startswith(prefix):
                log.info("skipping %s: %s is waiting for you", name, p.thread_id)
                return "waiting", p.thread_id, None
        thread = _thread_of(name, day)
        if name == AGENDA_ROUTINE:
            # Today's calendar for the Today screen and meeting-prep notices;
            # the brief runs even if this fails.
            try:
                refresh_agenda(session, home)
            except Exception:
                log.warning("refreshing today's agenda failed", exc_info=True)
        result = run_routine(session, routine, day)
        outcome = "waiting" if result.interrupt is not None else "done"
        return outcome, thread, result.commit


def scheduled_run(home: Path, name: str) -> None:
    """Run routine ``name`` without prompting; log the outcome; never raise."""
    home = Path(home)
    day = date.today()  # one day for the whole run, even across midnight
    before = _head(home)
    try:
        outcome, thread, commit = _execute(home, name, day)
    except Exception as e:  # noqa: BLE001 - one routine must not stop the others
        log.warning("routine %s failed (%s)", name, type(e).__name__)
        thread, outcome = _thread_of(name, day), "error"
        # a run can commit before it fails: the log still points at that commit
        after = _head(home)
        commit = after if after is not None and after != before else None
    try:
        _log_line(home, name, outcome, thread, commit)
    except Exception:  # noqa: BLE001
        log.warning("could not write %s", LOG_FILE)
    notify.announce(home, name, outcome, thread)


def sync_jobs(
    scheduler: BackgroundScheduler, home: Path, run: Callable[[str], None]
) -> None:
    """Make the running scheduler's jobs match ``config.yaml`` again.

    Called after the web UI changes a routine's schedule or turns it on or
    off, so the change applies without restarting ``fathom serve``.
    """
    cfg = load_config(Path(home))
    wanted = {
        name: rc.schedule
        for name, rc in cfg.routines.items()
        if rc.enabled and rc.schedule
    }
    backup_schedule = backup.wanted_schedule(cfg)
    digest_schedule = digest.wanted_schedule(cfg)
    prep_schedule = prep.wanted_schedule(cfg)
    code_schedule = code.wanted_schedule(cfg)
    gardener_schedule = gardener.wanted_schedule(cfg)
    themes_schedule = themes.wanted_schedule(cfg)
    mail_schedule = mail_capture.wanted_schedule(cfg)
    issues_schedule = issue_todos.wanted_schedule(cfg)
    keep = {
        job_id
        for job_id, schedule in (
            (backup.JOB_ID, backup_schedule),
            (digest.JOB_ID, digest_schedule),
            (prep.JOB_ID, prep_schedule),
            (code.JOB_ID, code_schedule),
            (gardener.JOB_ID, gardener_schedule),
            (themes.JOB_ID, themes_schedule),
            (mail_capture.JOB_ID, mail_schedule),
            (issue_todos.JOB_ID, issues_schedule),
        )
        if schedule
    }
    workflow_jobs = workflow_schedules.wanted(cfg)
    keep |= set(workflow_jobs)
    for job in scheduler.get_jobs():
        if job.id not in wanted and job.id not in keep:
            scheduler.remove_job(job.id)
    if digest_schedule:
        # On the routines' executor: it takes the vault lock like a routine.
        scheduler.add_job(
            functools.partial(digest.scheduled_digest, Path(home)),
            cron_trigger(digest_schedule),
            id=digest.JOB_ID,
            name="weekly digest",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=MISFIRE_GRACE_S,
            replace_existing=True,
        )
    if code_schedule:
        # On the routines' executor: it takes the vault lock like a routine.
        scheduler.add_job(
            functools.partial(code.scheduled_sync, Path(home)),
            cron_trigger(code_schedule),
            id=code.JOB_ID,
            name="code sync",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=MISFIRE_GRACE_S,
            replace_existing=True,
        )
    if themes_schedule:
        # On the routines' executor: it takes the vault lock like a routine.
        scheduler.add_job(
            functools.partial(themes.scheduled_refresh, Path(home)),
            cron_trigger(themes_schedule),
            id=themes.JOB_ID,
            name="themes",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=MISFIRE_GRACE_S,
            replace_existing=True,
        )
    if mail_schedule:
        # On the routines' executor: each capture takes the vault lock.
        scheduler.add_job(
            functools.partial(mail_capture.scheduled_check, Path(home)),
            cron_trigger(mail_schedule),
            id=mail_capture.JOB_ID,
            name="capture from email",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=MISFIRE_GRACE_S,
            replace_existing=True,
        )
    if issues_schedule:
        # On the routines' executor: a tick takes the vault lock.
        scheduler.add_job(
            functools.partial(issue_todos.scheduled_check, Path(home)),
            cron_trigger(issues_schedule),
            id=issue_todos.JOB_ID,
            name="Issue to-dos",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=MISFIRE_GRACE_S,
            replace_existing=True,
        )
    if gardener_schedule:
        # On the routines' executor: it reads the whole vault.
        scheduler.add_job(
            functools.partial(gardener.scheduled_run, Path(home)),
            cron_trigger(gardener_schedule),
            id=gardener.JOB_ID,
            name="gardener",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=MISFIRE_GRACE_S,
            replace_existing=True,
        )
    if prep_schedule:
        # On its own executor: it only reads the agenda cache and the vault,
        # so neither a long routine run nor a backup push delays a notice.
        scheduler.add_job(
            functools.partial(prep.scheduled_check, Path(home)),
            cron_trigger(prep_schedule),
            id=prep.JOB_ID,
            name="meeting prep notices",
            executor="prep",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=60,
            replace_existing=True,
        )
    if backup_schedule:
        scheduler.add_job(
            functools.partial(backup.scheduled_backup, Path(home)),
            cron_trigger(backup_schedule),
            id=backup.JOB_ID,
            name="vault backup",
            executor="backup",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=MISFIRE_GRACE_S,
            replace_existing=True,
        )
    for name, schedule in wanted.items():
        scheduler.add_job(
            run,
            cron_trigger(schedule),
            args=[name],
            id=name,
            name=name,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=MISFIRE_GRACE_S,
            replace_existing=True,
        )
    for job_id, (key, entry) in workflow_jobs.items():
        # On the routines' executor: its steps are turns like a routine's.
        scheduler.add_job(
            functools.partial(workflow_schedules.scheduled_run, Path(home), key),
            cron_trigger(entry.schedule),
            id=job_id,
            name=f"workflow {entry.workflow}",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=MISFIRE_GRACE_S,
            replace_existing=True,
        )

"""Outbound notices when a scheduled routine needs you (F-015).

A scheduled routine that stops for an approval or a question, or that fails,
can send a short notice to a URL of your choosing: an ntfy topic (``format:
text``, a plain-text body), or a Slack incoming webhook or a Gotify server
(``format: json``, ``{"title", "message", "text"}``). The text names only the
routine and what happened, never vault content, and known secret values are
masked out of it before it leaves.

``config.yaml``::

    notify:
      url: https://ntfy.sh/my-private-topic   # or url_env: FATHOM_NOTIFY_URL
      auth_env: FATHOM_NOTIFY_TOKEN           # optional, sent as a Bearer token
      when: [waiting, error]                  # which outcomes send a notice
      format: text                            # or json

``send`` never raises: a notice that cannot be delivered is logged and
dropped, so it can never stop a routine. ``announce`` (what the scheduler
calls) sends a ``waiting`` or ``error`` notice once per routine thread: the
last one delivered is kept in ``<home>/notify-state.json``, so a routine
skipped while it waits, or failing again on the same thread, is not
announced twice, and one whose notice could not be delivered is tried again
on its next run.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass
from pathlib import Path

import httpx

from fathom.core.config import NotifyCfg, load_config
from fathom.core.secrets import Secrets

TIMEOUT = httpx.Timeout(10.0, connect=5.0)
DEADLINE_S = 15.0  # the most a scheduled run waits for its notice
STATE_FILE = "notify-state.json"
ONCE = ("waiting", "error")  # outcomes announced once per thread
_URL_RE = re.compile(r"^https?://[^\s/]+")
TITLE = "Fathom"
TAGS = {
    "waiting": "bell",
    "error": "warning",
    "done": "white_check_mark",
    "test": "bell",
}
log = logging.getLogger("fathom.notify")


@dataclass(frozen=True)
class Sent:
    ok: bool
    detail: str


def target(cfg: NotifyCfg, secrets: Secrets) -> tuple[str | None, str | None]:
    """``(url, problem)``: the URL to post to, or why there is none."""
    if cfg.url:
        return cfg.url, None
    if cfg.url_env:
        url = secrets.get(cfg.url_env)
        if not url:
            return None, f"{cfg.url_env} is not set (fathom secret set {cfg.url_env})"
        if not _URL_RE.match(url):
            return None, f"{cfg.url_env} must hold an http:// or https:// URL"
        return url, None
    return None, "no notify url in config.yaml"


def message(routine: str, outcome: str) -> str:
    """The notice text for one routine outcome: names only, no vault content."""
    if outcome == "waiting":
        return f"{routine} is waiting for you (an approval or a question)."
    if outcome == "error" and routine == "fathom:backup":
        return "the vault backup failed. See backup.log or the Schedules tab."
    if outcome == "error":
        return f"{routine} failed. See routines.log or the Schedules tab."
    if outcome == "test":
        return "Test notice: notifications from Fathom reach you."
    return f"{routine} finished."


def _mask(home: Path, text: str) -> str:
    from fathom.core.redaction import redactor_for, secret_values

    return redactor_for(secret_values(home))(text)


def send(
    home: Path,
    routine: str,
    outcome: str,
    *,
    force: bool = False,
    text: str | None = None,
) -> Sent:
    """Post the notice for ``outcome`` if ``config.yaml`` asks for it.

    ``force`` sends even when ``outcome`` is not in ``notify.when`` (for the
    test command). ``text`` replaces the standard message; it must hold no
    vault content (it is masked for secrets all the same). Never raises."""
    home = Path(home)
    try:
        cfg = load_config(home).notify
        if not force and outcome not in cfg.when:
            return Sent(False, f"'{outcome}' is not in notify.when")
        secrets = Secrets(home)
        url, problem = target(cfg, secrets)
        if url is None:
            return Sent(False, problem or "no url")
        text = _mask(home, f"Fathom: {text or message(routine, outcome)}")
        if cfg.format == "json":
            headers = {"Content-Type": "application/json"}
            body = json.dumps({"title": TITLE, "message": text, "text": text})
        else:
            headers = {
                "Title": TITLE,
                "Tags": TAGS.get(outcome, "bell"),
                "Content-Type": "text/plain; charset=utf-8",
            }
            body = text
        if cfg.auth_env:
            token = secrets.get(cfg.auth_env)
            if not token:
                return Sent(False, f"{cfg.auth_env} is not set")
            headers["Authorization"] = f"Bearer {token}"
        resp = httpx.post(
            url,
            content=body.encode("utf-8"),
            headers=headers,
            timeout=TIMEOUT,
            follow_redirects=False,
        )
        if not 200 <= resp.status_code < 300:
            log.warning(
                "notice for %s not delivered (HTTP %s)", routine, resp.status_code
            )
            detail = f"HTTP {resp.status_code}"
            if resp.is_redirect:
                # Redirects are not followed: point the URL at the final address.
                detail += f": the URL redirects to {resp.headers.get('location', '?')}"
            return Sent(False, _mask(home, detail))
        return Sent(True, f"HTTP {resp.status_code}")
    except Exception as e:  # noqa: BLE001 - a notice must never stop a routine
        log.warning("notice for %s not delivered (%s)", routine, type(e).__name__)
        return Sent(False, type(e).__name__)


def _state(home: Path) -> dict[str, list]:
    try:
        data = json.loads((home / STATE_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(home: Path, state: dict[str, list]) -> None:
    path = home / STATE_FILE
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def announce(home: Path, routine: str, outcome: str, thread: str | None) -> Sent:
    """What the scheduler calls after a run: ``send``, at most once per
    ``(outcome, thread)`` for ``waiting`` and ``error``, within ``DEADLINE_S``.

    Never raises."""
    home = Path(home)
    try:
        state = _state(home)
        last = state.get(routine)
        if outcome in ONCE and last == [outcome, thread]:
            return Sent(False, "already announced")
        result: list[Sent] = []
        worker = threading.Thread(
            target=lambda: result.append(send(home, routine, outcome)),
            name=f"notify-{routine}",
            daemon=True,
        )
        worker.start()
        worker.join(DEADLINE_S)
        if not result:
            log.warning("notice for %s not delivered (took too long)", routine)
            return Sent(False, "took too long")
        sent = result[0]
        if sent.ok and outcome in ONCE:
            state[routine] = [outcome, thread]
        elif outcome not in ONCE:
            state.pop(routine, None)  # a later wait or failure is news again
        else:
            return sent
        _save_state(home, state)
        return sent
    except Exception as e:  # noqa: BLE001
        log.warning("notice for %s not delivered (%s)", routine, type(e).__name__)
        return Sent(False, type(e).__name__)

"""Monitoring agent runs in LangSmith, the owner's choice (F-051, ADR-0020).

Fathom's agents run on LangChain and LangGraph, which can report every step of
a run (model calls, tool calls, subagents, timings, tokens) to LangSmith. That
sends what the agents read and write to another server, so it is off until the
owner turns it on under ``tracing:`` in ``config.yaml``, and only that setting
counts:

- ``fathom/core/__init__.py`` turns LangChain's own switch off for the process,
  so ``LANGSMITH_TRACING=true`` left in a shell never sends a vault anywhere.
- :func:`traced` wraps each model run. It reads the setting afresh, so turning
  monitoring off reaches an open chat or ``fathom serve`` at the next turn.
- Everything passes through :class:`_MaskingClient`: known secrets are masked
  in all of it, and with ``content: false`` no text leaves at all.
- Dummy mode sends nothing.

Sending happens in the background. A server that is down or refuses the key
never stops or slows a turn; ``fathom doctor --connect`` says what is wrong.
"""

from __future__ import annotations

import contextlib
import json
import logging
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import langsmith
from langsmith.run_helpers import tracing_context
from urllib3.util.retry import Retry

from fathom.core.config import TracingCfg, load_config
from fathom.core.secrets import Secrets

log = logging.getLogger(__name__)

# Its log lines print each failed request, with a part of the key, into the
# owner's terminal; _MaskingClient logs one plain line instead.
logging.getLogger("langsmith").setLevel(logging.CRITICAL)

# Connect, read. Short, and a server that hangs is not asked twice: a command
# ends only when its last runs are sent or given up (about fifteen seconds at most).
SEND_TIMEOUT_MS = (3_000, 5_000)

# With ``content: false``: the metadata that says how a run went, not what was
# in it. A list of what may leave, so a new key stays here until it is added.
_SAFE_METADATA = frozenset(
    {
        "thread_id",
        "langgraph_node",
        "langgraph_step",
        "lc_agent_name",
        "ls_agent_type",
        "ls_integration",
        "ls_model_name",
        "ls_model_type",
        "ls_provider",
        "ls_temperature",
        "ls_max_tokens",
        "usage_metadata",
    }
)


_OFF = TracingCfg.model_validate({})
DEFAULT_ENDPOINT = _OFF.endpoint
EU_ENDPOINT = "https://eu.api.smith.langchain.com"

# Shown wherever monitoring is turned on.
NOTICE = (
    "While monitoring is on, every agent run is sent to {where}: your messages, "
    "the agents' instructions, the replies, and what the tools read and wrote, "
    "including text from your vault and your mail. Known secrets are masked."
)
NOTICE_STEPS = (
    "While monitoring is on, the steps of every agent run are sent to {where}: "
    "which agent, model and tool ran, when, for how long, token counts and the "
    "type of an error. No text of yours is sent."
)


def notice(cfg: TracingCfg) -> str:
    return (NOTICE if cfg.content else NOTICE_STEPS).format(where=cfg.endpoint)


class TracingError(Exception):
    """Why monitoring cannot be used, in words for the owner."""


def problem(cfg: TracingCfg, secrets: Secrets) -> str | None:
    """Why nothing would be sent although the settings are valid, or None."""
    if not secrets.is_set(cfg.api_key_env):
        return f"its key {cfg.api_key_env} is not set"
    return None


# -- what leaves ----------------------------------------------------------------


def _masker(home: Path) -> Callable[[Any], Any]:
    """Masks every known secret, also as it is written inside JSON text (tool
    arguments travel as a JSON string, where quotes and newlines are escaped)."""
    from fathom.core.redaction import redactor_for, secret_values

    values = set(secret_values(home))
    values |= {json.dumps(v)[1:-1] for v in values}
    values |= {json.dumps(v, ensure_ascii=False)[1:-1] for v in values}
    return redactor_for(values)


class _MaskingClient(langsmith.Client):
    """Sends runs with secrets masked and, without ``content``, no text.

    LangSmith's ``anonymizer`` covers inputs, outputs, metadata and errors; the
    two overrides cover the fields it leaves alone."""

    # Client declares __slots__; a subclass without them has a normal __dict__.
    def __init__(self, *, content: bool, **kwargs: Any) -> None:
        self.content = content
        self.mask: Callable[[Any], Any] = lambda data: data
        self._told = False
        super().__init__(
            anonymizer=self._scrub, tracing_error_callback=self._failed, **kwargs
        )

    def _failed(self, error: Exception) -> None:
        """Say once that runs do not arrive; the turn itself is fine."""
        if not self._told:
            self._told = True
            log.warning(
                "monitoring: a run could not be sent to %s (%s); your work goes on. "
                "fathom monitoring test says more",
                self.api_url,
                type(error).__name__,
            )

    def _scrub(self, data: dict) -> dict:
        return self.mask(data)

    def _fields(self, fields: dict[str, Any]) -> dict[str, Any]:
        """A run's fields as they may leave; the run's own are not changed."""
        out = dict(fields)
        out.pop("serialized", None)  # how the model object was built
        out.pop("attachments", None)
        out["events"] = []  # the first streamed words
        extra = out.get("extra") or {}
        metadata = dict(extra.get("metadata") or {})
        if self.content:
            kept = {
                k: self.mask(json.loads(json.dumps(v, default=str)))
                for k, v in extra.items()
                if k not in ("metadata", "runtime")
            }
            if out.get("tags"):
                out["tags"] = self.mask(list(out["tags"]))
        else:
            kept = {}
            metadata = {k: v for k, v in metadata.items() if k in _SAFE_METADATA}
            out["tags"] = []
            if out.get("inputs") is not None:
                out["inputs"] = {}
            if out.get("outputs") is not None:
                out["outputs"] = {}
            if out.get("error"):
                out["error"] = _error_type(str(out["error"]))
        out["extra"] = {**kept, "metadata": metadata}
        return out

    def create_run(  # type: ignore[override]
        self, name: str, inputs: dict[str, Any], run_type: Any, **kwargs: Any
    ) -> None:
        f = self._fields({**kwargs, "inputs": inputs})
        super().create_run(self.mask(name), f.pop("inputs"), run_type, **f)

    def update_run(self, run_id: Any, **kwargs: Any) -> None:  # type: ignore[override]
        f = self._fields(kwargs)
        if f.get("name"):
            f["name"] = self.mask(f["name"])
        super().update_run(run_id, **f)


def _error_type(error: str) -> str:
    """``ValueError`` of ``ValueError('the text')...``: the text can quote a page."""
    name = error.split("(", 1)[0].strip()
    return name if name.isidentifier() else "Error"


# -- the client, kept between turns -----------------------------------------------


@dataclass
class _Open:
    key: tuple[Any, ...] | None = None
    client: _MaskingClient | None = field(default=None, repr=False)


_lock = threading.Lock()
_open = _Open()


def _close_open() -> None:
    """Drop the client and what it has not sent yet."""
    client, _open.client, _open.key = _open.client, None, None
    if client is not None:
        client.close(timeout=0)


def client_for(home: Path) -> tuple[_MaskingClient, TracingCfg] | None:
    """The client monitoring uses and its settings; None when monitoring is off
    or cannot be used. Also what evaluations should send through, so they mask
    the same things."""
    from fathom.core import dummy

    home = Path(home)
    try:
        cfg = load_config(home).tracing
    except Exception:  # noqa: BLE001 - a broken config is shown elsewhere
        cfg = _OFF
    secrets = Secrets(home)
    with _lock:
        if not cfg.enabled or dummy.enabled() or problem(cfg, secrets):
            _close_open()
            return None
        api_key = secrets.get(cfg.api_key_env)
        key = (str(home), cfg.endpoint, api_key, cfg.workspace_id, cfg.content)
        if _open.client is None or _open.key != key:
            _close_open()
            _open.client = _MaskingClient(
                content=cfg.content,
                api_url=cfg.endpoint,
                api_key=api_key,
                # "" and not None: None would read the shell's variables
                workspace_id=cfg.workspace_id or "",
                timeout_ms=SEND_TIMEOUT_MS,
                retry_config=Retry(total=1, read=0, backoff_factor=0.2),
                hide_inputs=False,
                hide_outputs=False,
                hide_metadata=False,
                omit_traced_runtime_info=True,  # else it adds LANGSMITH_* values
                tracing_mode="langsmith",
                tracing_sampling_rate=1.0,
            )
            _open.key = key
        _open.client.mask = _masker(home)
        return _open.client, cfg


@contextlib.contextmanager
def traced(home: Path) -> Iterator[None]:
    """Run the block monitored if the owner turned monitoring on, and surely
    not monitored otherwise. Never raises on its own account."""
    try:
        found = client_for(home)
    except Exception as e:  # noqa: BLE001 - monitoring must not break a turn
        log.warning("monitoring is off for this run (%s)", type(e).__name__)
        found = None
    if found is None:
        with tracing_context(enabled=False):
            yield
        return
    client, cfg = found
    # replicas=[]: LANGSMITH_RUNS_ENDPOINTS would copy each run to other servers.
    with tracing_context(
        enabled=True, client=client, project_name=cfg.project, replicas=[]
    ):
        yield


# -- the connection test --------------------------------------------------------


def check_connection(
    cfg: TracingCfg, secrets: Secrets, client: httpx.Client | None = None
) -> str:
    """Ask the server to accept the key; sends nothing else. Returns a line
    that says it worked, or raises :class:`TracingError`."""
    if why := problem(cfg, secrets):
        raise TracingError(why)
    headers = {"x-api-key": secrets.get(cfg.api_key_env) or ""}
    if cfg.workspace_id:
        headers["x-tenant-id"] = cfg.workspace_id
    http = client or httpx.Client(timeout=15.0)
    try:
        r = http.get(
            f"{cfg.endpoint}/sessions", params={"limit": 1}, headers=headers
        )
    except httpx.HTTPError as e:
        raise TracingError(
            f"cannot reach {cfg.endpoint} ({type(e).__name__})"
        ) from None
    finally:
        if client is None:
            http.close()
    if r.status_code in (401, 403):
        raise TracingError(
            f"{cfg.endpoint} refused the key in {cfg.api_key_env}. A key works "
            "only in its own region, and a key for a whole organisation also "
            "needs the workspace id"
        )
    try:
        listed = r.is_success and isinstance(r.json(), list)
    except ValueError:
        listed = False
    if not listed:
        raise TracingError(
            f"{cfg.endpoint} answered {r.status_code}, not as LangSmith does; "
            "check the address (your own server's ends in /api/v1)"
        )
    return f"{cfg.endpoint} accepted the key"

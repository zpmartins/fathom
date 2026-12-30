"""The Settings screen's API: agents, models, routines, MCP servers, secrets.

Every route sits behind the same token as the rest of ``/api`` and every
response is redacted (see ``fathom.web.app``). Secrets stay write-only: the
UI learns a secret's name, whether it is set and what uses it, never its
value. An agent or routine prompt that holds a secret value is shown masked
and cannot be saved from here (saving the mask would overwrite the value).
"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from fathom.core import model_setup as ms
from fathom.core import settings as st
from fathom.core.config import ConfigError, load_config
from fathom.core.secrets import Secrets, in_env_file, unset_secret
from fathom.core.vault import Vault

log = logging.getLogger("fathom.web.settings")

_NAME = r"^[a-z][a-z0-9-]{0,63}$"


class AgentIn(BaseModel):
    description: str | None = Field(None, max_length=4000)
    model: str | None = Field(None, max_length=200)
    enabled: bool | None = None
    tools: list[str] | None = None
    skills: list[str] | None = None
    mcp_expose: bool | None = None
    prompt: str | None = Field(None, max_length=200_000)


class NewAgentIn(AgentIn):
    name: str = Field(pattern=_NAME)


class RoutineIn(BaseModel):
    description: str | None = Field(None, max_length=4000)
    prompt: str | None = Field(None, max_length=200_000)
    schedule: str | None = Field(None, max_length=200)
    enabled: bool | None = None


class NewRoutineIn(RoutineIn):
    name: str = Field(pattern=_NAME)


class ToolSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # tool name → allow | ask | deny, or null to clear (the tool then asks)
    permissions: dict[str, Literal["allow", "ask", "deny"] | None]


class McpIn(BaseModel):
    transport: str = Field("stdio", pattern=r"^(stdio|streamable_http|sse)$")
    command: str | None = Field(None, max_length=2000)
    args: list[str] = Field(default_factory=list)
    env: dict[str, str | None] = Field(default_factory=dict)
    cwd: str | None = Field(None, max_length=2000)
    url: str | None = Field(None, max_length=2000)
    headers: dict[str, str | None] = Field(default_factory=dict)
    disabled: bool = False


class NewMcpIn(McpIn):
    name: str = Field(pattern=_NAME)


MAX_TOKENS = 1_000_000_000_000


class BudgetIn(BaseModel):
    monthly_usd: float | None = Field(None, gt=0, le=1_000_000)
    warn_at: float | None = Field(None, gt=0, le=1)
    request_tokens: int | None = Field(None, gt=0, le=MAX_TOKENS)


class CapIn(BaseModel):
    """One model's monthly cap (F-052); null removes a part, absent keeps it."""

    model_config = ConfigDict(extra="forbid")
    monthly_tokens: int | None = Field(None, gt=0, le=MAX_TOKENS)
    monthly_usd: float | None = Field(None, gt=0, le=1_000_000)


class LimitsIn(BaseModel):
    """One agent's token limits (F-052); null removes one, absent keeps it."""

    model_config = ConfigDict(extra="forbid")
    monthly_tokens: int | None = Field(None, gt=0, le=MAX_TOKENS)
    request_tokens: int | None = Field(None, gt=0, le=MAX_TOKENS)


class BackupIn(BaseModel):
    remote: str | None = Field(None, max_length=500)
    branch: str | None = Field(None, max_length=100)
    auth_env: str | None = Field(None, pattern=r"^[A-Z_][A-Z0-9_]*$", max_length=100)
    schedule: str | None = Field(None, max_length=100)
    enabled: bool | None = None


class MonitoringIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool | None = None
    endpoint: str | None = Field(None, max_length=500)
    project: str | None = Field(None, max_length=200)
    workspace_id: str | None = Field(None, max_length=100)
    content: bool | None = None
    api_key: str | None = Field(None, max_length=10_000)  # write-only


class MailCaptureIn(BaseModel):
    enabled: bool | None = None
    # Any MCP server that lists mail (MailSourceCfg); null: none.
    source: dict[str, Any] | None = None
    tag: str | None = Field(None, max_length=40)
    safe_senders: list[str] | None = Field(None, max_length=50)
    schedule: str | None = Field(None, max_length=100)
    review: bool | None = None  # F-039: captures wait for the owner first
    attachments: bool | None = None  # F-041: keep a captured mail's files


class IssueTodosIn(BaseModel):
    enabled: bool | None = None
    schedule: str | None = Field(None, max_length=100)


class ConnectionsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job: str | None = Field(None, max_length=40)
    value: dict[str, Any] | None = None
    downloads: list[dict[str, Any]] | None = Field(None, max_length=20)
    drafts: dict[str, str] | None = None


class DummyMailIn(BaseModel):
    subject: str = Field(min_length=1, max_length=300)
    sender: str = Field(min_length=3, max_length=200)
    body: str = Field("", max_length=5000)


class RuleIn(BaseModel):
    id: int | None = Field(None, ge=1)  # its number in the file; None for a new rule
    tool: str | None = Field(None, max_length=500)
    source: str | None = Field(None, max_length=200)
    agent: str | None = Field(None, max_length=100)
    when: str | None = Field(None, max_length=1000)
    decision: str = Field("ask", pattern=r"^(allow|ask|deny)$")


class ApprovalsIn(BaseModel):
    default: str = Field(pattern=r"^(allow|ask|deny)$")
    rules: list[RuleIn] = Field(max_length=500)
    version: str = Field(max_length=64)


class ExplainIn(BaseModel):
    tool: str = Field(min_length=1, max_length=200)
    source: str = Field("builtin", max_length=200)
    agent: str = Field("orchestrator", max_length=100)
    args: dict[str, Any] = Field(default_factory=dict)


class SystemIn(BaseModel):
    name: str = Field(pattern=_NAME)
    url: str = Field(max_length=500)
    kind: str = Field(pattern=r"^(api|web|mcp)$")
    description: str = Field("", max_length=5000)
    auth_env: str | None = Field(None, max_length=200)
    mcp_server: str | None = Field(None, max_length=100)
    confirm_unset: bool = False  # the owner says auth_env is a name, not a key
    save_rules: bool = True


class ModelIn(BaseModel):
    """A model profile (``models.<name>`` in config.yaml); its price is kept."""

    provider: str = Field(max_length=100)
    model: str = Field(max_length=300)
    base_url: str | None = Field(None, max_length=500)
    api_key_env: str | None = Field(None, max_length=128)
    kind: str = Field("chat", pattern=r"^(chat|embedding)$")


class NewModelIn(ModelIn):
    name: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")


class ModelCheckIn(BaseModel):
    """Which server to ask for its models; an empty key uses the one profile
    ``name`` already has for that same server."""

    name: str | None = Field(None, max_length=64)
    provider: Literal["openai-compatible", "openai", "anthropic"]
    base_url: str | None = Field(None, max_length=500)
    api_key: str | None = Field(None, max_length=10_000)
    kind: Literal["chat", "embedding"] = "chat"  # embedding: the search model


class ModelSetupIn(ModelCheckIn):
    model: str = Field(min_length=1, max_length=300)
    make_default: bool = True
    key_needed: bool = False  # this server takes no call without a key


class DefaultModelIn(BaseModel):
    name: str = Field(max_length=64)


class SearchModelIn(BaseModel):
    name: str | None = Field(max_length=64)  # None: match words only


class PriceIn(BaseModel):
    """US dollars per million tokens; ``None`` for the whole body removes it."""

    input: float = Field(ge=0, le=10_000)
    output: float = Field(ge=0, le=10_000)
    cache_read: float | None = Field(None, ge=0, le=10_000)
    cache_write: float | None = Field(None, ge=0, le=10_000)


def secret_uses(home: Path) -> dict[str, list[str]]:
    """Secret name -> what refers to it (models, notify, backup, MCP servers, systems)."""
    import contextlib

    from fathom.core.mcp_config import _REF_RE
    from fathom.core.models import key_env_for
    from fathom.core.systems import load_systems
    from fathom.core.vault import Vault

    uses: dict[str, list[str]] = {}

    def add(name: str, what: str) -> None:
        if what not in uses.setdefault(name, []):
            uses[name].append(what)

    with contextlib.suppress(Exception):
        cfg = load_config(home)
        for pname, p in sorted(cfg.models.items()):
            if key := key_env_for(p):
                add(key, f"model {pname}")
        for ref in (cfg.notify.url_env, cfg.notify.auth_env):
            if ref:
                add(ref, "notifications")
        if cfg.backup.auth_env:
            add(cfg.backup.auth_env, "vault backup")
        if cfg.tracing.model_fields_set:
            add(cfg.tracing.api_key_env, "monitoring")
        for sname, s in sorted(load_systems(Vault(cfg.vault))[0].items()):
            if s.auth_env:
                add(s.auth_env, f"system {sname}")
    with contextlib.suppress(Exception):
        for server in st.list_mcp_servers(home)["servers"]:
            values = [
                *server["args"],
                *server["env"].values(),
                *server["headers"].values(),
            ]
            for v in values:
                for ref in _REF_RE.findall(v or ""):
                    add(ref, f"MCP {server['name']}")
    return uses


class PluginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    settings: dict[str, Annotated[str, Field(max_length=500)]] = Field(
        default_factory=dict
    )
    secrets: dict[str, Annotated[str, Field(max_length=10000)]] = Field(
        default_factory=dict
    )
    replace: bool = False


def settings_router(
    home: Path,
    redactor: Callable[[Any], Any],
    reset_session: Callable[[], None],
    on_routines_changed: Callable[[], bool | None] | None = None,
) -> APIRouter:
    """The ``/settings`` and ``/secrets`` routes (mounted under ``/api``)."""
    home = Path(home)
    r = APIRouter()
    reindexing = threading.Lock()

    def guarded(fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except (st.SettingsError, ConfigError, FileExistsError) as e:
            raise HTTPException(422, redactor(str(e))) from None

    def masked(text: str) -> bool:
        return redactor(text) != text

    def unmask(new: Any, old: Any) -> Any:
        """``new`` with every value the UI got masked put back as stored.

        A field holding a secret value reaches the browser as ``***``; saved
        back unchanged it would overwrite the secret. Where the new value is
        exactly the masked form of the stored one, the stored one is kept."""
        if isinstance(new, str):
            if isinstance(old, str) and old != new and redactor(old) == new:
                return old
            return new
        if isinstance(new, dict) and isinstance(old, dict):
            return {k: unmask(v, old.get(k)) for k, v in new.items()}
        if isinstance(new, list) and isinstance(old, list):
            out = []
            for i, v in enumerate(new):
                if not isinstance(v, str):
                    out.append(unmask(v, old[i] if i < len(old) else None))
                    continue
                # The stored items this masked string could have come from.
                found = list(
                    dict.fromkeys(
                        o
                        for o in old
                        if isinstance(o, str) and o != v and redactor(o) == v
                    )
                )
                if len(found) == 1:
                    out.append(found[0])
                elif not found:
                    out.append(v)
                elif len(new) == len(old) and old[i] in found:
                    out.append(old[i])  # same shape: it is still in its place
                else:
                    raise HTTPException(
                        409,
                        "several stored values are masked the same way and the "
                        "list changed shape; edit the file instead",
                    )
            return out
        return new

    def routines_changed() -> bool:
        """Tell the scheduler; True when it took the change up."""
        if on_routines_changed is None:
            return False
        return on_routines_changed() is not False

    # -- models ---------------------------------------------------------------------
    def models_out() -> dict[str, Any]:
        return redactor(
            {
                "models": st.model_profiles(home),
                "providers": st.PROVIDERS,
                "choices": [c.as_json() for c in ms.CHOICES],
                "problem": ms.default_problem(load_config(home), Secrets(home)),
            }
        )

    @r.get("/settings/models")
    def models() -> dict[str, Any]:
        return guarded(models_out)

    # -- the setup wizard (fathom setup)
    @r.post("/settings/models/check")
    def check_server(body: ModelCheckIn) -> dict[str, Any]:
        """The server's models, asked for with the key typed (no tokens)."""

        def ask() -> dict[str, Any]:
            url = ms.clean_url(body.base_url) if body.provider == ms.COMPATIBLE else ""
            cfg = load_config(home)
            usual = (
                ms.search_profile_name(cfg)
                if body.kind == "embedding"
                else cfg.orchestrator.model
            )
            key = (body.api_key or "").strip() or ms.stored_key(
                home, body.name or usual, body.provider, url
            )
            return ms.list_models(body.provider, url, key, kind=body.kind).as_json()

        return redactor(guarded(ask))

    @r.post("/settings/models/setup")
    def setup_model(body: ModelSetupIn) -> dict[str, Any]:
        saved = guarded(lambda: ms.save_model(home, **body.model_dump()))
        reset_session()
        return {**models_out(), "saved": saved.as_json()}

    # -- the search (embedding) model, on its own (F-010)
    def search_out() -> dict[str, Any]:
        from fathom.core.search.indexer import index_status

        cfg = load_config(home)
        status = index_status(cfg, Vault(cfg.vault), Secrets(home))
        return redactor(
            {
                "profile": cfg.search.embedding_profile,
                "choices": [c.as_json() for c in ms.SEARCH_CHOICES],
                "index": {**asdict(status), "building": reindexing.locked()},
            }
        )

    @r.get("/settings/search")
    def search_model() -> dict[str, Any]:
        return guarded(search_out)

    @r.put("/settings/search")
    def put_search_model(body: SearchModelIn) -> dict[str, Any]:
        guarded(lambda: st.set_search_model(home, body.name))
        reset_session()
        return guarded(search_out)

    @r.post("/settings/search/reindex")
    def reindex() -> dict[str, Any]:
        """``fathom reindex``: runs the embedding model, no chat model. It uses
        its own connection, so chats go on meanwhile (search by words)."""
        from fathom.core.search.indexer import open_indexer

        if not reindexing.acquire(blocking=False):
            raise HTTPException(409, "the search index is being built already")
        try:
            cfg = guarded(lambda: load_config(home))
            indexer = open_indexer(cfg, Vault(cfg.vault), Secrets(home))
            try:
                report = indexer.sync()
            finally:
                indexer.close()
        finally:
            reindexing.release()
        if report.error:
            raise HTTPException(502, redactor(report.error))
        return guarded(search_out)

    def profile_changes(name: str, body: ModelIn) -> dict[str, Any]:
        new = body.model_dump()
        stored = {p["name"]: p for p in guarded(lambda: st.model_profiles(home))}
        old = stored.get(name)
        if old is not None:
            # a value the UI got masked (a key in a URL, say) comes back as stored
            new = unmask(new, {k: old.get(k) for k in new})
        return new

    @r.post("/settings/models")
    def create_model(body: NewModelIn) -> dict[str, Any]:
        fields = body.model_dump(exclude={"name"})
        guarded(lambda: st.save_model_profile(home, body.name, fields, create=True))
        reset_session()
        return models_out()

    @r.put("/settings/models/{name}")
    def save_model(name: str, body: ModelIn) -> dict[str, Any]:
        fields = profile_changes(name, body)
        guarded(lambda: st.save_model_profile(home, name, fields))
        reset_session()
        return models_out()

    @r.delete("/settings/models/{name}")
    def delete_model(name: str) -> dict[str, Any]:
        guarded(lambda: st.remove_model_profile(home, name))
        reset_session()
        return models_out()

    @r.put("/settings/default-model")
    def put_default_model(body: DefaultModelIn) -> dict[str, Any]:
        guarded(lambda: st.set_default_model(home, body.name))
        reset_session()
        return models_out()

    @r.put("/settings/models/{name}/price")
    def put_price(name: str, body: PriceIn) -> dict[str, Any]:
        guarded(lambda: st.set_price(home, name, body.model_dump()))
        return {"models": st.model_profiles(home)}

    @r.delete("/settings/models/{name}/price")
    def delete_price(name: str) -> dict[str, Any]:
        guarded(lambda: st.set_price(home, name, None))
        return {"models": st.model_profiles(home)}

    @r.put("/settings/models/{name}/cap")
    def put_cap(name: str, body: CapIn) -> dict[str, Any]:
        guarded(lambda: st.set_cap(home, name, body.model_dump(exclude_unset=True)))
        return {"models": st.model_profiles(home)}

    # -- usage and the monthly budget -----------------------------------------------
    # -- setup check (fathom doctor) ---------------------------------------------------
    @r.get("/doctor")
    def setup_check(connect: bool = False) -> dict[str, Any]:
        """``fathom doctor``: every check, and whether a real run is ready.
        ``connect`` also asks the providers about keys and models (no tokens)
        and starts each MCP server."""
        from fathom.core import doctor

        checks = doctor.run_checks(home, connect=connect)
        return redactor(
            {
                "checks": [c.as_json() for c in checks],
                "summary": doctor.summary(checks),
                "connect": connect,
            }
        )

    @r.get("/usage")
    def get_usage(month: str | None = None) -> dict[str, Any]:
        from fathom.core.usage import (
            budget_state,
            by_agent,
            largest_request,
            month_of,
            summary,
        )

        if month is not None and not re.fullmatch(r"\d{4}-\d{2}", month):
            raise HTTPException(400, "month must look like 2026-12")
        month = month or month_of()
        cfg = guarded(lambda: load_config(home))
        return summary(home, month) | {
            "budget": budget_state(home, cfg.budget, month)
            | {
                "warn_at": cfg.budget.warn_at,
                "request_tokens": cfg.budget.request_tokens,
            },
            "by_agent": by_agent(home, cfg.budget, month, st.limited_agents(home)),
            "largest_request": largest_request(home, month),
            "this_month": month == month_of(),
            "priced": {n: p.price is not None for n, p in cfg.models.items()},
        }

    @r.put("/settings/budget")
    def put_budget(body: BudgetIn) -> dict[str, Any]:
        cfg = guarded(lambda: load_config(home))
        # Only an explicit null removes the cap; a body without it keeps it.
        cap = (
            body.monthly_usd
            if "monthly_usd" in body.model_fields_set
            else cfg.budget.monthly_usd
        )
        guarded(lambda: st.set_budget(home, cap, body.warn_at))
        if "request_tokens" in body.model_fields_set:
            change = {"request_tokens": body.request_tokens}
            guarded(lambda: st.set_limits(home, change))
        return get_usage()

    @r.put("/settings/agents/{name}/limits")
    def put_limits(name: str, body: LimitsIn) -> dict[str, Any]:
        if name not in guarded(lambda: st.limited_agents(home)):
            raise HTTPException(404, f"no agent named {name!r}")
        guarded(lambda: st.set_limits(home, body.model_dump(exclude_unset=True), name))
        return get_usage()

    # -- monitoring (F-051) -----------------------------------------------------------
    @r.get("/settings/monitoring")
    def get_monitoring() -> dict[str, Any]:
        from fathom.core import dummy, tracing

        t = guarded(lambda: load_config(home)).tracing
        return redactor(
            {
                **t.model_dump(),
                "key_set": Secrets(home).is_set(t.api_key_env),
                "dummy": dummy.enabled(),
                "endpoints": {
                    "us": tracing.DEFAULT_ENDPOINT,
                    "eu": tracing.EU_ENDPOINT,
                },
            }
        )

    @r.put("/settings/monitoring")
    def put_monitoring(body: MonitoringIn) -> dict[str, Any]:
        from fathom.core.config import TracingCfg
        from fathom.core.secrets import set_secret

        changes = body.model_dump(include=body.model_fields_set - {"api_key"})
        for key in ("endpoint", "project", "workspace_id"):
            if isinstance(changes.get(key), str):
                changes[key] = changes[key].strip() or None
        key = (body.api_key or "").strip()
        now = guarded(lambda: load_config(home)).tracing
        # Check everything first: a refused save must not store the key.
        wanted = {
            **now.model_dump(exclude_unset=True),
            **changes,
        }
        try:
            t = TracingCfg.model_validate(
                {k: v for k, v in wanted.items() if v is not None}
            )
        except ValidationError as e:
            detail = "; ".join(
                x["msg"].removeprefix("Value error, ") for x in e.errors()
            )
            raise HTTPException(422, redactor(detail)) from None
        if t.enabled and not key and not Secrets(home).is_set(t.api_key_env):
            raise HTTPException(422, "monitoring needs an API key from LangSmith")
        if key:
            guarded(lambda: set_secret(home, t.api_key_env, key))
            reset_session()  # an open session masks the new key too
        guarded(lambda: st.set_section(home, "tracing", changes))
        return get_monitoring()

    @r.post("/settings/monitoring/test")
    def test_monitoring() -> dict[str, Any]:
        """Is the key accepted? Sends the key and nothing else."""
        from fathom.core import dummy, tracing

        if dummy.enabled():
            raise HTTPException(409, "dummy mode connects to nothing")
        t = guarded(lambda: load_config(home)).tracing
        try:
            detail = tracing.check_connection(t, Secrets(home))
        except tracing.TracingError as e:
            raise HTTPException(502, redactor(str(e))) from None
        return {"ok": True, "detail": detail}

    # -- vault backup ---------------------------------------------------------------
    @r.get("/backup")
    def get_backup() -> dict[str, Any]:
        from fathom.core.backup import display_remote, history, wanted_schedule

        cfg = guarded(lambda: load_config(home))
        b = cfg.backup
        schedule = wanted_schedule(cfg)
        return redactor(
            {
                "remote": display_remote(b.remote),
                "branch": b.branch,
                "auth_env": b.auth_env,
                "auth_set": bool(b.auth_env and Secrets(home).get(b.auth_env)),
                "schedule": b.schedule,
                "enabled": b.enabled,
                "next_run": st._next_run(schedule) if schedule else None,
                "history": history(home, 10),
            }
        )

    @r.post("/backup/run")
    def run_backup_now() -> dict[str, Any]:
        from fathom.core.backup import BackupError, run_backup

        try:
            result = run_backup(home)
        except BackupError as e:
            raise HTTPException(502, redactor(str(e))) from None
        return {"ok": True, "detail": result.detail, "backup": get_backup()}

    @r.put("/settings/backup")
    def put_backup(body: BackupIn) -> dict[str, Any]:
        from fathom.core.backup import display_remote

        cfg = guarded(lambda: load_config(home))
        changes = body.model_dump(include=body.model_fields_set)
        # The UI shows the remote without its user part; saved back as shown,
        # the stored one stays.
        if "remote" in changes and changes["remote"] == display_remote(
            cfg.backup.remote
        ):
            changes["remote"] = cfg.backup.remote
        for key in ("remote", "auth_env", "schedule"):
            if key in changes and isinstance(changes[key], str):
                changes[key] = changes[key].strip() or None
        guarded(lambda: st.set_backup(home, changes))
        rescheduled = routines_changed()
        return {**get_backup(), "rescheduled": rescheduled}

    # -- capture from email (F-037) ---------------------------------------------------
    @r.get("/mail-capture")
    def get_mail_capture() -> dict[str, Any]:
        from fathom.core import capture_review, dummy
        from fathom.core import mail_capture as mc
        from fathom.core.mcp_config import load_mcp_config

        cfg = guarded(lambda: load_config(home))
        c = cfg.mail_capture
        spec = mc.source(home, cfg)
        schedule = mc.wanted_schedule(cfg)
        state = mc.load_state(home)
        try:
            servers = sorted(load_mcp_config(home))
        except Exception:  # noqa: BLE001 - a broken mcp.json shows elsewhere
            servers = []
        return redactor(
            {
                "dummy": dummy.enabled(),
                "dummy_mails": mc.dummy_count(home),
                "dummy_sender": mc.DUMMY_SENDER,
                "custom_source": c.source.model_dump(by_alias=True)
                if c.source
                else None,
                "servers": servers,
                "enabled": c.enabled,
                "tag": c.tag,
                "typed_tags": mc.typed_tags(c.tag),
                "safe_senders": c.safe_senders,
                "review": c.review,
                "waiting": capture_review.count(home),
                "attachments": c.attachments,
                "attachment_max_mb": c.attachment_max_mb,
                "attachment_types": c.attachment_types,
                "schedule": c.schedule,
                "source": mc.source_label(spec),
                "next_run": st._next_run(schedule) if schedule else None,
                "last_check": state["last_check"],
                "results": state["results"][:10],
            }
        )

    @r.get("/settings/issue-todos")
    def get_issue_todos() -> dict[str, Any]:
        from fathom.core import dummy
        from fathom.core import issue_todos as jt
        from fathom.core.vault import Vault

        cfg = guarded(lambda: load_config(home))
        c = cfg.issue_todos
        spec = jt.source(home, cfg)
        state = jt.load_state(home)
        schedule = jt.wanted_schedule(cfg)
        return redactor(
            {
                "dummy": dummy.enabled(),
                "enabled": c.enabled,
                "schedule": c.schedule,
                "source": None
                if spec is None
                else "the dummy tracker (dummy mode)"
                if spec["server"] == jt.DUMMY_SERVER
                else f"MCP server {spec['server']}",
                "linked": len(jt.linked(Vault(cfg.vault))),
                "waiting": len(state["pending"]),
                "next_run": st._next_run(schedule) if schedule else None,
                "last_check": state["last_check"],
                "results": state["results"][:10],
            }
        )

    @r.put("/settings/issue-todos")
    def put_issue_todos(body: IssueTodosIn) -> dict[str, Any]:
        changes = body.model_dump(include=body.model_fields_set)
        if isinstance(changes.get("schedule"), str):
            changes["schedule"] = changes["schedule"].strip() or None
        guarded(lambda: st.set_section(home, "issue_todos", changes))
        rescheduled = routines_changed()
        return {**get_issue_todos(), "rescheduled": rescheduled}

    @r.put("/settings/mail-capture")
    def put_mail_capture(body: MailCaptureIn) -> dict[str, Any]:
        changes = body.model_dump(include=body.model_fields_set)
        if isinstance(changes.get("tag"), str):
            changes["tag"] = changes["tag"].strip() or None
        if isinstance(changes.get("schedule"), str):
            changes["schedule"] = changes["schedule"].strip() or None
        if "source" in changes and changes["source"] is not None:
            from fathom.core.config import MailSourceCfg

            try:
                changes["source"] = MailSourceCfg.model_validate(
                    changes["source"]
                ).model_dump(by_alias=True)
            except ValueError as e:
                raise HTTPException(422, redactor(str(e))) from None
        if isinstance(changes.get("safe_senders"), list):
            changes["safe_senders"] = [
                s.strip().lower() for s in changes["safe_senders"] if s.strip()
            ]
        guarded(lambda: st.set_mail_capture(home, changes))
        rescheduled = routines_changed()
        return {**get_mail_capture(), "rescheduled": rescheduled}

    @r.post("/mail-capture/dummy")
    def send_dummy_mail(body: DummyMailIn) -> dict[str, Any]:
        """Dummy mode only: put a test mail in the dummy mailbox."""
        from fathom.core import dummy
        from fathom.core.mail_capture import MailCaptureError, send_dummy

        if not dummy.enabled():
            raise HTTPException(409, "the dummy mailbox is used only in dummy mode")
        try:
            send_dummy(home, body.subject, body.sender, body.body)
        except MailCaptureError as e:
            raise HTTPException(422, str(e)) from None
        return get_mail_capture()

    # -- agents ---------------------------------------------------------------------
    def agent_out(a: dict[str, Any]) -> dict[str, Any]:
        return {**a, "prompt_editable": not masked(a["prompt"])}

    @r.get("/settings/agents")
    def agents() -> dict[str, Any]:
        data = guarded(lambda: st.list_agents(home))
        return {
            **data,
            "agents": [agent_out(a) for a in data["agents"]],
            "mcp_servers": st.mcp_server_names(home),
            # whether other tools can reach offered agents (F-012 agents group)
            "mcp_agents_on": mcp_agents_on(),
        }

    def mcp_agents_on() -> bool:
        from fathom.core.mcp_server import exposed_groups, http_enabled

        try:
            cfg = load_config(home)
            return "agents" in exposed_groups(cfg)[0] and http_enabled(cfg)
        except Exception:  # noqa: BLE001 - a hint only
            return False

    def current_agent(name: str) -> dict[str, Any] | None:
        agents = guarded(lambda: st.list_agents(home))["agents"]
        return {a["name"]: a for a in agents}.get(name)

    def check_prompt(name: str, body: AgentIn) -> None:
        if body.prompt is None:
            return
        current = current_agent(name)
        if current is not None and masked(current["prompt"]):
            raise HTTPException(
                409,
                "this prompt holds a secret value, which the web UI masks; "
                "edit prompt.md in the agent folder instead",
            )

    @r.post("/settings/agents")
    def create_agent(body: NewAgentIn) -> dict[str, Any]:
        changes = body.model_dump(exclude={"name"}, exclude_unset=True)
        out = guarded(lambda: st.create_agent(home, body.name, changes))
        reset_session()
        return agent_out(out)

    @r.put("/settings/agents/{name}")
    def save_agent(name: str, body: AgentIn) -> dict[str, Any]:
        check_prompt(name, body)
        changes = body.model_dump(exclude_unset=True)
        if (current := current_agent(name)) is not None:
            changes = unmask(changes, {k: current.get(k) for k in changes})
        out = guarded(lambda: st.save_agent(home, name, changes))
        reset_session()
        return agent_out(out)

    @r.delete("/settings/agents/{name}")
    def delete_agent(name: str) -> dict[str, Any]:
        guarded(lambda: st.remove_agent(home, name))
        reset_session()
        return {"name": name, "removed": True}

    # -- routines -------------------------------------------------------------------
    def routine_out(x: dict[str, Any]) -> dict[str, Any]:
        return {**x, "prompt_editable": not masked(x["prompt"])}

    @r.get("/settings/routines")
    def routines() -> dict[str, Any]:
        data = guarded(lambda: st.list_routines(home))
        return {**data, "routines": [routine_out(x) for x in data["routines"]]}

    @r.post("/settings/routines")
    def create_routine(body: NewRoutineIn) -> dict[str, Any]:
        changes = body.model_dump(exclude={"name"}, exclude_unset=True)
        out = guarded(lambda: st.save_routine(home, body.name, changes, create=True))
        rescheduled = routines_changed()
        return {**routine_out(out), "rescheduled": rescheduled}

    @r.put("/settings/routines/{name}")
    def save_routine(name: str, body: RoutineIn) -> dict[str, Any]:
        routines = guarded(lambda: st.list_routines(home))["routines"]
        current = {x["name"]: x for x in routines}.get(name)
        if (body.prompt is not None or body.description is not None) and (
            current is not None and masked(current["prompt"])
        ):
            raise HTTPException(
                409,
                "this routine's prompt holds a secret value, which the web UI "
                "masks; edit the routine file instead",
            )
        changes = body.model_dump(exclude_unset=True)
        if current is not None:
            changes = unmask(changes, {k: current.get(k) for k in changes})
        out = guarded(lambda: st.save_routine(home, name, changes))
        rescheduled = routines_changed()
        return {**routine_out(out), "rescheduled": rescheduled}

    @r.delete("/settings/routines/{name}")
    def delete_routine(name: str) -> dict[str, Any]:
        guarded(lambda: st.remove_routine(home, name))
        rescheduled = routines_changed()
        return {"name": name, "removed": True, "rescheduled": rescheduled}

    # -- approvals ------------------------------------------------------------------
    def sources() -> list[str]:
        import contextlib

        from fathom.core.systems import load_systems
        from fathom.core.vault import Vault

        out = ["builtin", "custom"]
        out += [f"mcp:{n}" for n in st.mcp_server_names(home)]
        with contextlib.suppress(Exception):
            vault = Vault(load_config(home).vault)
            out += [f"system:{n}" for n in sorted(load_systems(vault)[0])]
        return out

    @r.get("/settings/approvals")
    def get_approvals() -> dict[str, Any]:
        from fathom.core.policy_edit import read_policy

        data = guarded(lambda: read_policy(home))
        agents = guarded(lambda: st.list_agents(home))["agents"]
        return data | {
            "agents": ["orchestrator", *(a["name"] for a in agents)],
            "sources": sources(),
        }

    @r.put("/settings/approvals")
    def put_approvals(body: ApprovalsIn) -> dict[str, Any]:
        from fathom.core.conditions import ConditionError
        from fathom.core.policy_edit import PolicyConflict, read_policy, save_policy

        # A rule that holds a secret value reached the browser masked; put the
        # stored text back where the rule came back unchanged. (A stale read
        # is caught by the version check in save_policy.)
        stored = {r["id"]: r for r in guarded(lambda: read_policy(home))["rules"]}
        rules = []
        for x in body.rules:
            rule = x.model_dump()
            old = stored.get(rule["id"])
            if old is not None:
                rule = unmask(rule, old)
                for k, v in rule.items():
                    o = old.get(k)
                    if (
                        isinstance(v, str)
                        and v != o
                        and isinstance(o, str)
                        and (redactor(o) != o and "***" in v)
                    ):
                        raise HTTPException(
                            422,
                            f"rule {rule['id']}: its {k} holds a secret value, "
                            "shown as ***; change it in approvals.yaml instead",
                        )
            rules.append(rule)
        try:
            save_policy(home, body.default, rules, body.version)
        except PolicyConflict as e:
            raise HTTPException(409, str(e)) from None
        except (ValueError, ConditionError, ConfigError) as e:
            raise HTTPException(422, str(e)) from None
        return get_approvals()

    @r.post("/settings/approvals/explain")
    def explain(body: ExplainIn) -> dict[str, Any]:
        from fathom.core.factory import settings_guard_for
        from fathom.core.mcp_tools import ToolPermissions, combine
        from fathom.core.policy import (
            PolicyStore,
            ToolCall,
            decision_rank,
            locked_floor,
        )
        from fathom.core.vault import Vault

        store = guarded(lambda: PolicyStore(home / "approvals.yaml"))
        policy = store.current()
        perms = ToolPermissions(home)
        cfg = guarded(lambda: load_config(home))
        guard = settings_guard_for(cfg, Vault(cfg.vault), home)
        call = ToolCall(
            name=body.tool, source=body.source, agent=body.agent, args=body.args
        )
        v = policy.decide(call)
        index = next(
            (i for i, rule in enumerate(policy.rules, 1) if rule is v.rule), None
        )
        out = {
            "decision": v.decision,
            "rule": str(v.rule) if v.rule is not None else None,
            "rule_index": index,
            "locked": bool(v.rule is not None and v.rule.locked),
            "reason": v.reason,
        }
        # The built-in floor for system pages, as the approval middleware
        # applies it. (A system's own limits need a running session.)
        decision, rule, reason = combine(
            v.decision,
            out["rule"],
            v.reason,
            body.source,
            body.tool,
            perms,
            conditional=v.rule is not None and v.rule.when is not None,
        )
        if body.source.startswith("mcp:"):
            # An MCP tool: its own setting decides (a deny rule still blocks).
            out |= {"decision": decision, "rule": rule, "reason": reason}
            if v.decision != "deny":
                out["rule_index"] = None
        floors = [
            locked_floor(body.tool, body.args),
            guard.floor(body.tool, body.args, None, body.source),
        ]
        for floor in floors:
            if floor is not None and decision_rank(floor[0]) > decision_rank(
                out["decision"]
            ):
                out |= {
                    "decision": floor[0],
                    "rule": None,
                    "rule_index": None,
                    "locked": True,
                    "reason": floor[1],
                }
        return redactor(out)

    # -- corporate systems ------------------------------------------------------------
    @r.get("/settings/systems")
    def get_systems() -> dict[str, Any]:
        from fathom.core.systems import load_systems, proposed_rules
        from fathom.core.vault import Vault

        cfg = guarded(lambda: load_config(home))
        vault = Vault(cfg.vault)
        systems, errors = load_systems(vault)
        secrets = Secrets(home)
        rows = []
        for spec in systems.values():
            rows.append(
                {
                    "name": spec.name,
                    "title": spec.title,
                    "kind": spec.kind,
                    "base_url": str(spec.base_url),
                    "auth_env": spec.auth_env,
                    "auth_set": bool(spec.auth_env and secrets.is_set(spec.auth_env)),
                    "hosts": spec.hosts,
                    "paths": spec.paths,
                    "methods": spec.methods,
                    "safe_actions": spec.safe_actions,
                    "max_requests": spec.max_requests,
                    "max_pages": spec.max_pages,
                    "explore_mode": spec.explore_mode,
                    "over_limit": spec.over_limit,
                    "mcp_server": spec.mcp_server,
                    "path": f"wiki/systems/{spec.name}.md",
                    "proposed_rules": proposed_rules(spec),
                }
            )
        return redactor(
            {
                "systems": rows,
                "errors": [
                    {"path": f"wiki/systems/{p.name}", "error": e} for p, e in errors
                ],
                "mcp_servers": st.mcp_server_names(home),
            }
        )

    @r.post("/settings/systems")
    def add_system(body: SystemIn) -> dict[str, Any]:
        from fathom.core.models import model_key_names
        from fathom.core.policy_edit import add_rules
        from fathom.core.systems import (
            SystemInputError,
            check_auth_name,
            proposed_rules,
            register_system,
            secret_names,
        )
        from fathom.core.vault import Vault

        cfg = guarded(lambda: load_config(home))
        vault = Vault(cfg.vault)
        secrets = Secrets(home)
        keys = model_key_names(cfg)
        auth_env = None
        try:
            if body.kind == "api" and body.auth_env and body.auth_env.strip():
                auth_env = check_auth_name(
                    body.auth_env, secrets, secret_names(vault, keys)
                )
                # A pasted key is never the name of a set secret: ask first.
                if not secrets.is_set(auth_env) and not body.confirm_unset:
                    raise HTTPException(
                        409,
                        "No secret is set under that name yet. Store the key "
                        "under Keys & models first, or confirm that it is the "
                        "secret's name (not the key itself).",
                    )
            spec = register_system(
                vault,
                secrets,
                keys,
                name=body.name,
                url=body.url.strip(),
                kind=body.kind,
                description=body.description,
                auth_env=auth_env,
                mcp_server=(body.mcp_server or "").strip() or None,
            )
        except SystemInputError as e:
            raise HTTPException(422, redactor(str(e))) from None
        rules = proposed_rules(spec) if body.save_rules else []
        note = None
        if rules:
            try:
                add_rules(home, rules)
            except ConfigError as e:  # the page is registered; say why no rules
                note = f"approval rules not saved: {e}"
                rules = []
        reset_session()
        return {
            "name": spec.name,
            "rules_saved": len(rules),
            "note": redactor(note) if note else None,
            **get_systems(),
        }

    # -- MCP servers ------------------------------------------------------------------
    @r.get("/settings/mcp")
    def mcp() -> dict[str, Any]:
        from fathom.core.mcp_tools import rows as tool_rows

        out = guarded(lambda: st.list_mcp_servers(home))
        for server in out["servers"]:
            try:
                tools = [t for t in tool_rows(home, server["name"]) if not t["gone"]]
            except ConfigError:
                tools = []
            server["tools_count"] = len(tools)
            server["tools_unset"] = sum(t["state"] != "set" for t in tools)
        return out

    def tool_table(name: str) -> dict[str, Any]:
        """The server's recorded tools, the owner's setting for each, what
        approvals.yaml would suggest, and what a call gets now."""
        from fathom.core.mcp_tools import ToolPermissions, combine, listed_at
        from fathom.core.mcp_tools import rows as tool_rows
        from fathom.core.policy import PolicyStore, ToolCall

        policy = guarded(lambda: PolicyStore(home / "approvals.yaml")).current()
        perms = ToolPermissions(home)
        rows = guarded(lambda: tool_rows(home, name))
        for row in rows:
            v = policy.decide(
                ToolCall(row["name"], source=f"mcp:{name}", agent="*", args={})
            )
            # What the approval rules would say: a hint for a tool not set yet.
            row["suggested"] = v.decision
            row["suggested_by"] = str(v.rule) if v.rule is not None else "default"
            decision, _, reason = combine(
                v.decision,
                None,
                v.reason,
                f"mcp:{name}",
                row["name"],
                perms,
                conditional=v.rule is not None and v.rule.when is not None,
            )
            row["decision"] = decision
            row["reason"] = reason
        return redactor(
            {"server": name, "listed_at": listed_at(home, name), "tools": rows}
        )

    @r.get("/settings/tools")
    def all_tools() -> dict[str, Any]:
        """Every tool each agent binds, with its decision (one screen, F-011).
        Starts no MCP server: their tools are the ones last recorded."""
        from fathom.core.tool_overview import overview

        return redactor(guarded(lambda: overview(home)))

    @r.get("/settings/mcp/{name}/tools")
    def mcp_tools(name: str) -> dict[str, Any]:
        return tool_table(name)

    @r.put("/settings/mcp/{name}/tools")
    def set_mcp_tools(name: str, body: ToolSettingsIn) -> dict[str, Any]:
        from fathom.core.mcp_tools import rows as tool_rows
        from fathom.core.mcp_tools import set_permissions

        known = {t["name"] for t in guarded(lambda: tool_rows(home, name))}
        unknown = sorted(set(body.permissions) - known)
        if unknown:
            raise HTTPException(
                422,
                f"not offered by {name} when it last started: {', '.join(unknown)}; "
                "press Test to list its tools again",
            )
        guarded(lambda: set_permissions(home, name, dict(body.permissions), by="web"))
        return tool_table(name)

    @r.post("/settings/mcp")
    def create_mcp(body: NewMcpIn) -> dict[str, Any]:
        data = body.model_dump(exclude={"name"})
        out = guarded(lambda: st.save_mcp_server(home, body.name, data, create=True))
        reset_session()
        return out

    @r.put("/settings/mcp/{name}")
    def save_mcp(name: str, body: McpIn) -> dict[str, Any]:
        data = unmask(body.model_dump(), guarded(lambda: st.raw_mcp_server(home, name)))
        out = guarded(lambda: st.save_mcp_server(home, name, data))
        reset_session()
        return out

    @r.delete("/settings/mcp/{name}")
    def delete_mcp(name: str) -> dict[str, Any]:
        from fathom.core.mcp_tools import forget_server

        guarded(lambda: st.remove_mcp_server(home, name))
        reset_session()
        try:
            forget_server(home, name)
        except (ConfigError, OSError) as exc:
            # The server is gone either way; a bad mcp_tools.json only
            # keeps its old settings (and a bad file asks for every tool).
            log.warning("could not forget the tools of %s: %s", name, exc)
        return {"name": name, "removed": True}

    @r.post("/settings/mcp/{name}/test")
    def test_mcp(name: str) -> dict[str, Any]:
        """Start the server, record the tools it offers, and list them with
        the owner's setting for each and what a call gets now."""
        from fathom.core.mcp_config import load_mcp_config
        from fathom.core.mcp_hub import McpHub
        from fathom.core.mcp_tools import recorder

        servers = guarded(lambda: load_mcp_config(home))
        if name not in servers:
            raise HTTPException(
                409, f"MCP server {name!r} is missing or turned off; turn it on first"
            )
        cfg = guarded(lambda: load_config(home))
        hub = McpHub(
            {name: servers[name]},
            Secrets(home),
            timeout_s=cfg.mcp_timeout_s,
            on_tools=recorder(home),
        )
        try:
            hub.start([name])
            offered = {t.name for t in hub.tools(name)}
            if name in hub.errors:
                return {"ok": False, "error": hub.errors[name], "tools": []}
        finally:
            hub.close()
        table = tool_table(name)
        tools = [t for t in table["tools"] if t["name"] in offered]
        for t in tools:
            t["description"] = (t["description"] or "").split("\n")[0][:200]
        return {"ok": True, "error": None, "tools": tools}

    # -- which MCP server does which job (ADR-0018) ------------------------------------
    @r.get("/settings/connections")
    def get_connections() -> dict[str, Any]:
        from fathom.core import connections

        return redactor(guarded(lambda: connections.state(home)))

    @r.put("/settings/connections")
    def put_connections(body: ConnectionsIn) -> dict[str, Any]:
        """Set a job's server and tools (null clears it), the download tools
        or the servers that send replies; whatever is given."""
        from fathom.core import connections

        def change() -> None:
            if body.downloads is not None:
                connections.save_downloads(home, body.downloads)
            if body.drafts is not None:
                connections.save_drafts(home, body.drafts)
            if body.job is not None:
                old = connections.value_of(home, body.job)
                connections.save(home, body.job, unmask(body.value, old))

        try:
            guarded(change)
        except connections.BadConnection as e:
            raise HTTPException(422, redactor(str(e))) from None
        reset_session()
        return get_connections()

    # -- integration plugins ----------------------------------------------------------
    @r.get("/settings/plugins")
    def plugins() -> dict[str, Any]:
        from fathom.core.plugins import status

        return {"plugins": guarded(lambda: status(home))}

    @r.post("/settings/plugins/{name}")
    def enable_plugin(name: str, body: PluginIn) -> dict[str, Any]:
        from fathom.core.plugins import PluginError, enable

        try:
            out = guarded(
                lambda: enable(home, name, body.settings, body.secrets, body.replace)
            )
        except PluginError as e:
            raise HTTPException(422, redactor(str(e))) from None
        reset_session()
        return out

    @r.delete("/settings/plugins/{name}")
    def disable_plugin(name: str) -> dict[str, Any]:
        from fathom.core.plugins import PluginError, disable

        try:
            out = guarded(lambda: disable(home, name))
        except PluginError as e:
            raise HTTPException(422, redactor(str(e))) from None
        reset_session()
        return out

    # -- secrets (write-only) -------------------------------------------------------------
    @r.get("/secrets")
    def secrets() -> dict[str, Any]:
        from fathom.core.redaction import secret_names
        from fathom.core.secrets import secret_status

        uses = secret_uses(home)
        status = secret_status(home, sorted(secret_names(home) | set(uses)))
        return {
            "secrets": [
                {
                    "name": n,
                    "set": v,
                    "stored": in_env_file(home, n),
                    "used_by": uses.get(n, []),
                }
                for n, v in status.items()
            ]
        }

    @r.delete("/secrets/{name}")
    def delete_secret(name: str) -> dict[str, Any]:
        try:
            removed = unset_secret(home, name)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        if not removed:
            raise HTTPException(404, f"{name} is not stored in .env")
        reset_session()
        return {"name": name, "removed": True}

    return r

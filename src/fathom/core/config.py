"""Configuration loading and validation for ``config.yaml`` (F-014)."""

from __future__ import annotations

import json
import os
import re
from importlib import resources
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)


class ConfigError(Exception):
    """A configuration problem, located by file and (when known) line."""

    def __init__(self, file: Path, line: int | None, message: str) -> None:
        super().__init__(file, line, message)
        self.file = Path(file)
        self.line = line
        self.message = message

    def __str__(self) -> str:
        loc = self.file.name if self.line is None else f"{self.file.name}:{self.line}"
        return f"{loc}: {self.message}"


class PriceCfg(BaseModel):
    """What a model costs, in US dollars per million tokens (from the provider's
    price page; Fathom ships no prices, since they change)."""

    model_config = ConfigDict(extra="forbid")

    input: float = Field(ge=0)
    output: float = Field(ge=0)
    cache_read: float | None = Field(None, ge=0)  # default: the input price
    cache_write: float | None = Field(None, ge=0)  # default: the input price


class ModelCapCfg(BaseModel):
    """What one model may use in a month (F-052), in tokens, in US dollars
    (needs the profile's ``price``), or both. Fathom asks when it is reached."""

    model_config = ConfigDict(extra="forbid")

    monthly_tokens: int | None = Field(None, gt=0)
    monthly_usd: float | None = Field(None, gt=0)


class ModelProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    model: str
    base_url: str | None = None
    api_key_env: str | None = None
    kind: Literal["chat", "embedding"] = "chat"
    price: PriceCfg | None = None
    cap: ModelCapCfg | None = None


class BackupCfg(BaseModel):
    """Push the vault to a git remote on a schedule (``fathom.core.backup``)."""

    model_config = ConfigDict(extra="forbid")

    remote: str | None = None  # https://..., ssh://..., git@host:path or a folder
    branch: str = "main"
    auth_env: str | None = None  # secret holding an HTTPS token (never in the URL)
    username: str = "x-access-token"  # sent with the token over HTTPS
    schedule: str | None = "0 3 * * *"  # crontab; applies once a remote is set
    enabled: bool = True

    @field_validator("remote")
    @classmethod
    def _no_password(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not v:
            return None
        # scp-like: [user@]host:path (an ~/.ssh/config alias works as host);
        # "::" would be git's <transport>::<address> form, so it is refused.
        scp = r"([A-Za-z0-9._-]+@)?[A-Za-z0-9][A-Za-z0-9.-]*:(?!:)"
        if not re.match(rf"^(https?://|ssh://|file://|/|~/|{scp})", v) or any(
            c.isspace() for c in v
        ):
            raise ValueError(
                "backup.remote must be an https://, ssh:// or file:// URL, "
                "[user@]host:path, or an absolute folder path"
            )
        # Over HTTPS the user part can itself be a token (GitHub, GitLab
        # accept one there), so none is allowed: backup.username sets it.
        if re.match(r"^https?://[^/]*@", v, re.IGNORECASE) or re.match(
            r"^[a-z][a-z0-9+.-]*://[^/@\s]*:[^/@\s]*@", v, re.IGNORECASE
        ):
            raise ValueError(
                "backup.remote must not hold a user name, password or token; "
                "put the token in a secret named in backup.auth_env (and the "
                "user name, if needed, in backup.username)"
            )
        return v

    @field_validator("branch")
    @classmethod
    def _branch_name(cls, v: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}", v) or ".." in v:
            raise ValueError(f"invalid backup.branch {v!r}")
        return v

    @field_validator("schedule")
    @classmethod
    def _valid_cron(cls, v: str | None) -> str | None:
        if v is None:
            return v
        from fathom.core.cron import cron_trigger

        try:
            cron_trigger(v)
        except ValueError as exc:
            raise ValueError(f"invalid cron expression {v!r}: {exc}") from None
        return v


class AgentLimitsCfg(BaseModel):
    """Token limits of one agent (input and output, as the provider counts)."""

    model_config = ConfigDict(extra="forbid")

    monthly_tokens: int | None = Field(None, gt=0)
    request_tokens: int | None = Field(None, gt=0)


class BudgetCfg(BaseModel):
    """A monthly cap on model spend, counted from the profiles' prices, and
    token limits (F-052), which need no price."""

    model_config = ConfigDict(extra="forbid")

    monthly_usd: float | None = Field(None, gt=0)
    warn_at: float = Field(0.8, gt=0, le=1)  # share of a monthly limit that warns
    request_tokens: int | None = Field(None, gt=0)  # one request, all its agents
    # By agent name, "orchestrator" and "general-purpose" included. Kept here,
    # not in agent.yaml, so a limit never needs a copy of a built-in agent.
    agents: dict[str, AgentLimitsCfg] = Field(default_factory=dict)


class OrchestratorCfg(BaseModel):
    model_config = ConfigDict(validate_default=True)

    model: str = "main"
    agents_dirs: list[Path] = Field(default_factory=list)

    @field_validator("agents_dirs")
    @classmethod
    def _expand(cls, v: list[Path]) -> list[Path]:
        return [p.expanduser() for p in v]


class WebCfg(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8765


NotifyOutcome = Literal["waiting", "error", "done"]


class NotifyCfg(BaseModel):
    """Where to send a notice when a scheduled routine needs you (F-015)."""

    model_config = ConfigDict(extra="forbid")

    url: str | None = None
    url_env: str | None = None
    auth_env: str | None = None
    when: list[NotifyOutcome] = Field(default_factory=lambda: ["waiting", "error"])
    format: Literal["text", "json"] = "text"

    @model_validator(mode="after")
    def _one_url(self) -> NotifyCfg:
        if self.url and self.url_env:
            raise ValueError("set notify.url or notify.url_env, not both")
        return self

    @field_validator("url")
    @classmethod
    def _http_url(cls, v: str | None) -> str | None:
        if v is not None and not re.match(r"^https?://[^\s/]+", v):
            raise ValueError("notify.url must start with http:// or https://")
        return v


class ClipCfg(BaseModel):
    """The web clipper (``fathom.core.clipper``, F-032)."""

    model_config = ConfigDict(extra="forbid")

    # Allow pages on private, loopback and link-local networks (an intranet).
    allow_private: bool = False


class ImagesCfg(BaseModel):
    """Image descriptions (``fathom.core.images``, F-032)."""

    model_config = ConfigDict(extra="forbid")

    describe: bool = True  # an ingested image gets a description beside it
    model: str | None = None  # model profile; None: the orchestrator's model


class SearchCfg(BaseModel):
    model_config = ConfigDict(extra="forbid")

    embedding_profile: str | None = "embedding"
    chunk_chars: int = Field(2000, ge=200, le=20000)
    # Ranking again by the graph and by time (F-031, core/search/rerank.py).
    graph_weight: float = Field(0.3, ge=0, le=1)  # 0: words only
    recency_weight: float = Field(0.1, ge=0, le=2)  # 0: no bonus for newer pages
    recency_half_life_days: int = Field(90, ge=1, le=3650)


class RoutineCfg(BaseModel):
    """When a routine runs (``schedule``, crontab syntax) and whether it is on."""

    model_config = ConfigDict(extra="forbid")

    schedule: str | None = None
    enabled: bool = True

    @field_validator("schedule")
    @classmethod
    def _valid_cron(cls, v: str | None) -> str | None:
        if v is None:
            return v
        from fathom.core.cron import cron_trigger

        try:
            cron_trigger(v)
        except ValueError as exc:
            raise ValueError(f"invalid cron expression {v!r}: {exc}") from None
        return v


class WorkflowScheduleCfg(BaseModel):
    """When a workflow runs by itself (F-043): the workflow, a crontab
    schedule and the input each run starts with."""

    model_config = ConfigDict(extra="forbid")

    workflow: str = Field(min_length=1, max_length=40)
    schedule: str
    input: str = Field(default="", max_length=4000)
    enabled: bool = True

    @field_validator("schedule")
    @classmethod
    def _valid_cron(cls, v: str) -> str:
        from fathom.core.cron import cron_trigger

        try:
            cron_trigger(v)
        except ValueError as exc:
            raise ValueError(f"invalid cron expression {v!r}: {exc}") from None
        return v


class DigestCfg(BaseModel):
    """The weekly "what changed" digest (``fathom.core.digest``)."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False  # on: fathom serve saves one on the schedule
    schedule: str = "0 8 * * 1"  # crontab: Mondays at 08:00
    days: int = Field(default=7, ge=1, le=31)
    notify: bool = True  # send a one-line notice (counts only) when notify: is set

    @field_validator("schedule")
    @classmethod
    def _valid_cron(cls, v: str) -> str:
        from fathom.core.cron import cron_trigger

        try:
            cron_trigger(v)
        except ValueError as exc:
            raise ValueError(f"invalid cron expression {v!r}: {exc}") from None
        return v


class GardenerCfg(BaseModel):
    """The nightly gardener (``fathom.core.gardener``): proposes, never applies."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True  # on: fathom serve proposes a change set on the schedule
    schedule: str = "30 2 * * *"  # crontab: every night at 02:30
    notify: bool = True  # a one-line notice (counts only) when a set is waiting
    # Forgetting (F-032): an old record nothing in use links to is proposed
    # for the archive after this many days; 0 never proposes archiving.
    archive_after_days: int = Field(365, ge=0, le=3650)

    @field_validator("schedule")
    @classmethod
    def _valid_cron(cls, v: str) -> str:
        from fathom.core.cron import cron_trigger

        try:
            cron_trigger(v)
        except ValueError as exc:
            raise ValueError(f"invalid cron expression {v!r}: {exc}") from None
        return v


class MailSourceCfg(BaseModel):
    """Any MCP server that lists mail (F-037): which tool to call, with which
    arguments, and where each field is in its JSON reply (dotted paths, no
    defaults: every server has its own shape). ``{word}``, ``{since}``
    (YYYY-MM-DD), ``{since_slash}`` (YYYY/MM/DD) and ``{since_iso}`` (UTC)
    are filled in the arguments."""

    server: str = Field(min_length=1, max_length=100)  # a server in mcp.json
    tool: str = Field(min_length=1, max_length=200)
    args: dict[str, Any] = Field(default_factory=dict)
    items: str = Field(
        min_length=1
    )  # the list of mails; "." when the reply is the list
    id: str = Field(min_length=1)
    subject: str = Field(min_length=1)
    from_: str = Field(min_length=1, alias="from")
    received: str = ""  # "": the reply does not say
    body: str = ""  # "": the reply has no text
    # Attachments (F-041): where a mail says it has files, and how to list
    # and download them (see core/mail_files.py). Unset: no files.
    has_attachments: str | None = None
    attachments: dict[str, Any] | None = None

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    def spec(self) -> dict[str, Any]:
        return self.model_dump(by_alias=True)


class MailCalendarCfg(BaseModel):
    """Where calendar capture (F-038) adds events: any MCP server in
    ``mcp.json`` and its tool that creates an event, with argument templates
    (``{subject}``, ``{start}``/``{end}`` local, ``{start_utc}``/``{end_utc}``,
    ``{start_iso}``/``{end_iso}`` with the offset, ``{minutes}``)."""

    server: str = Field(min_length=1, max_length=100)
    tool: str = Field(min_length=1, max_length=200)
    args: dict[str, Any] = Field(default_factory=dict)

    model_config = ConfigDict(extra="forbid")


class ToolCallCfg(BaseModel):
    """One MCP tool Fathom's own code calls, with argument templates."""

    model_config = ConfigDict(extra="forbid")

    tool: str = Field(min_length=1, max_length=200)
    args: dict[str, Any] = Field(default_factory=dict)


class IssueGetCfg(ToolCallCfg):
    """Reads one issue: where its status name is in the reply and, when the
    tracker groups its statuses, where that group is (dotted paths)."""

    status: str = Field(min_length=1)
    category: str = ""


class IssueTransitionsCfg(ToolCallCfg):
    """Lists the moves an issue can make, for trackers that name each move."""

    items: str = "."  # the list of moves; "." when the reply is the list
    id: str = "id"
    name: str = "name"
    category: str = Field(min_length=1)  # what tells a move into done


class IssueSourceCfg(BaseModel):
    """The issue tracker (F-048): any MCP server in ``mcp.json`` and its tools.
    ``{key}`` is the issue's key and ``{number}`` its number; ``{transition}``
    is the id of the chosen move. Without ``transitions``, ``transition`` is
    called as it is (a tool that sets the status, say to "closed")."""

    model_config = ConfigDict(extra="forbid")

    server: str = Field(min_length=1, max_length=100)
    get: IssueGetCfg
    transitions: IssueTransitionsCfg | None = None
    transition: ToolCallCfg
    # The statuses (or status groups) that mean done, any case.
    done: list[str] = Field(
        default_factory=lambda: ["done", "closed", "resolved", "completed"],
        min_length=1,
        max_length=20,
    )


class IssueTodosCfg(BaseModel):
    """Two-way issue to-dos (``fathom.core.issue_todos``, F-048): a to-do that
    names an issue (``🎫 ABC-123``) is ticked when the issue is done in the
    tracker, and ticking it in Fathom offers to move the issue (asks first)."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    schedule: str = "*/30 * * * *"  # crontab: every 30 minutes
    source: IssueSourceCfg | None = None

    @field_validator("schedule")
    @classmethod
    def _valid_cron(cls, v: str) -> str:
        from fathom.core.cron import cron_trigger

        try:
            cron_trigger(v)
        except ValueError as exc:
            raise ValueError(f"invalid cron expression {v!r}: {exc}") from None
        return v


class PublishCreateCfg(ToolCallCfg):
    id: str = "id"  # where the new page's id is in the reply


class PublishSourceCfg(BaseModel):
    """Where status pages are published (F-049): any MCP server in
    ``mcp.json`` with a tool that creates a page and one that updates it.
    Templates: ``{title}``, ``{body}`` (Markdown), ``{space}``, ``{page}``."""

    model_config = ConfigDict(extra="forbid")

    server: str = Field(min_length=1, max_length=100)
    # Where new pages go by default (a space, folder or parent id); a page's
    # own ``publish_space:`` wins.
    space: str = ""
    create: PublishCreateCfg
    update: ToolCallCfg


class PublishCfg(BaseModel):
    """Publishing status pages (``fathom.core.status_publish``, F-049)."""

    model_config = ConfigDict(extra="forbid")

    source: PublishSourceCfg | None = None


class DownloadCfg(BaseModel):
    """A tool that hands a received file's bytes to Fathom (F-020). Fathom
    calls it itself (``attach_file``, captured mails), so the bytes never pass
    through a model."""

    model_config = ConfigDict(extra="forbid")

    server: str = Field(min_length=1, max_length=100)
    tool: str = Field(min_length=1, max_length=200)
    arg: str = Field(min_length=1, max_length=100)  # the argument naming the file
    content: str = Field(min_length=1, max_length=200)  # the reply's base64 field
    about: str = Field("", max_length=1000)  # what to pass, told to the agents


class DraftsCfg(BaseModel):
    """The MCP servers that send a reviewed reply (``fathom.core.drafts``)."""

    model_config = ConfigDict(extra="forbid")

    mail_server: str = Field("mail", min_length=1, max_length=100)
    chat_server: str = Field("chat", min_length=1, max_length=100)


# File types a captured mail's attachments may have (F-041): documents,
# sheets, slides, text and pictures; never programs or archives.
ATTACHMENT_TYPES = (
    "pdf",
    "docx",
    "xlsx",
    "pptx",
    "csv",
    "txt",
    "md",
    "json",
    "png",
    "jpg",
    "jpeg",
    "gif",
    "eml",
)


class MailCaptureCfg(BaseModel):
    """Capture from email (``fathom.core.mail_capture``, F-037): a mail you
    send yourself with the tag in its subject becomes a to-do, note, idea or
    worklog line, with no model call."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    tag: str = Field("[fathom]", min_length=2, max_length=40)
    # Safe senders: the only addresses a capture is taken from (yours).
    # Empty: nothing is captured.
    safe_senders: list[str] = Field(default_factory=list, max_length=50)
    schedule: str = "*/10 * * * *"  # crontab: every 10 minutes
    # How far back the first check looks, in days.
    first_days: int = Field(2, ge=1, le=30)
    # Review queue (F-039): captures wait in Waiting for you to be accepted,
    # edited or rejected before they are filed. Off: filed straight in.
    review: bool = False
    # Attachments (F-041): keep a captured mail's files in the vault, beside
    # its capture. Off by default; only files of these types, up to this size.
    attachments: bool = False
    attachment_max_mb: int = Field(10, ge=1, le=25)
    attachment_types: list[str] = Field(
        default_factory=lambda: list(ATTACHMENT_TYPES), max_length=50
    )
    # Calendar capture (F-038): the MCP server and tool that add an event.
    calendar: MailCalendarCfg | None = None
    # The mail server to read: any MCP server in mcp.json.
    source: MailSourceCfg | None = None

    @field_validator("tag")
    @classmethod
    def _tag_has_a_word(cls, v: str) -> str:
        v = v.strip()
        if not re.search(r"[A-Za-z0-9]", v) or any(c in v for c in '"\n\r'):
            raise ValueError("the tag needs a letter or digit and no quotes")
        return v

    @field_validator("attachment_types")
    @classmethod
    def _types(cls, v: list[str]) -> list[str]:
        out = []
        for t in v:
            t = t.strip().lower().lstrip(".")
            if t and t not in out:
                if not re.fullmatch(r"[a-z0-9]{1,10}", t):
                    raise ValueError(f"{t!r} is not a file type such as pdf")
                out.append(t)
        return out

    @field_validator("safe_senders")
    @classmethod
    def _emails(cls, v: list[str]) -> list[str]:
        out = [s.strip().lower() for s in v if s.strip()]
        for s in out:
            if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", s):
                raise ValueError(f"{s!r} is not an email address")
        return out

    @field_validator("schedule")
    @classmethod
    def _valid_cron(cls, v: str) -> str:
        from fathom.core.cron import cron_trigger

        try:
            cron_trigger(v)
        except ValueError as exc:
            raise ValueError(f"invalid cron expression {v!r}: {exc}") from None
        return v


class ThemesCfg(BaseModel):
    """Theme pages from the graph (``fathom.core.themes``), refreshed nightly."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True  # on: fathom serve refreshes the theme pages on the schedule
    schedule: str = "15 2 * * *"  # crontab: every night at 02:15

    @field_validator("schedule")
    @classmethod
    def _valid_cron(cls, v: str) -> str:
        from fathom.core.cron import cron_trigger

        try:
            cron_trigger(v)
        except ValueError as exc:
            raise ValueError(f"invalid cron expression {v!r}: {exc}") from None
        return v


class TracingCfg(BaseModel):
    """Monitoring in LangSmith (``fathom.core.tracing``, F-051): off unless the
    owner turns it on, because runs hold prompts, replies and vault text."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    # The API address: LangSmith's own (US by default, EU has another), or
    # your own server's.
    endpoint: str = "https://api.smith.langchain.com"
    project: str = Field("fathom", min_length=1, max_length=200)
    api_key_env: str = Field("LANGSMITH_API_KEY", pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    workspace_id: str | None = Field(None, max_length=100)
    # False: only steps, timings, token counts and error types are sent.
    content: bool = True

    @field_validator("endpoint")
    @classmethod
    def _address(cls, v: str) -> str:
        from urllib.parse import urlsplit

        from fathom.core.models import is_this_computer

        v = v.strip().rstrip("/")
        parts = urlsplit(v)
        if not parts.hostname or parts.scheme not in ("http", "https"):
            raise ValueError("tracing.endpoint must be an https:// address")
        if parts.scheme == "http" and not is_this_computer(v):
            raise ValueError(
                "tracing.endpoint must use https:// (http:// only on this computer)"
            )
        if "@" in parts.netloc or parts.query or parts.fragment:
            raise ValueError(
                "tracing.endpoint must hold no user name, key or query; the key "
                "is a secret named in tracing.api_key_env"
            )
        return v

    @field_validator("project")
    @classmethod
    def _project(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("tracing.project needs a name")
        return v.strip()


class PrepCfg(BaseModel):
    """Notices before a meeting (``fathom.core.prep``), sent through ``notify:``."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True  # sends only when notify: has a url
    minutes_before: int = Field(default=10, ge=1, le=120)
    details: bool = False  # true: the notice names the meeting and attendees


_REPO_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")


class RepoCfg(BaseModel):
    """A repository bound as a source (``fathom.core.code``, F-026)."""

    model_config = ConfigDict(extra="forbid")

    path: Path  # a local clone, read with git only; never written
    platform: str | None = None  # the platform page it belongs to (file name)
    branch: str | None = None  # default: the clone's current HEAD
    url: str | None = None  # where people browse it, for links (https only)

    @field_validator("path")
    @classmethod
    def _expand(cls, v: Path) -> Path:
        return v.expanduser()

    @field_validator("url")
    @classmethod
    def _https(cls, v: str | None) -> str | None:
        if v and not v.startswith("https://"):
            raise ValueError("code repository url must start with https://")
        if v and "@" in v.split("/")[2]:
            raise ValueError("code repository url must not hold a user name or token")
        return v.rstrip("/") if v else v


class CodeCfg(BaseModel):
    """Repositories as sources (``fathom.core.code``, F-026)."""

    model_config = ConfigDict(extra="forbid")

    repos: dict[str, RepoCfg] = Field(default_factory=dict)
    schedule: str | None = None  # crontab: fathom serve syncs every repository

    @field_validator("repos")
    @classmethod
    def _names(cls, v: dict[str, RepoCfg]) -> dict[str, RepoCfg]:
        for name in v:
            if not _REPO_NAME_RE.fullmatch(name):
                raise ValueError(
                    f"invalid repository name {name!r}: lowercase letters, digits and -"
                )
        return v

    @field_validator("schedule")
    @classmethod
    def _valid_cron(cls, v: str | None) -> str | None:
        if not v:
            return None
        from fathom.core.cron import cron_trigger

        try:
            cron_trigger(v)
        except ValueError as exc:
            raise ValueError(f"invalid cron expression {v!r}: {exc}") from None
        return v


class FathomConfig(BaseModel):
    model_config = ConfigDict(validate_default=True)

    vault: Path = Path("~/Knowledge")
    # The names, aliases or emails you go by on to-do lines: the open to-dos
    # owned by anyone else are what you wait on (fathom.core.waiting_on).
    me: list[str] = Field(default_factory=list)
    models: dict[str, ModelProfile] = Field(default_factory=dict)
    orchestrator: OrchestratorCfg = Field(default_factory=OrchestratorCfg)
    search: SearchCfg = Field(default_factory=SearchCfg)  # pyright: ignore[reportArgumentType] (pydantic model with all defaults)
    routines: dict[str, RoutineCfg] = Field(default_factory=dict)
    # Workflows on a timer, by a short name of the schedule's own (F-043).
    workflow_schedules: dict[str, WorkflowScheduleCfg] = Field(default_factory=dict)
    mcp_server: dict[str, Any] = Field(default_factory=lambda: {"expose": ["read"]})
    web: WebCfg = Field(default_factory=WebCfg)
    notify: NotifyCfg = Field(default_factory=NotifyCfg)
    budget: BudgetCfg = Field(default_factory=BudgetCfg)  # pyright: ignore[reportArgumentType] (pydantic model with all defaults)
    backup: BackupCfg = Field(default_factory=BackupCfg)
    digest: DigestCfg = Field(default_factory=DigestCfg)
    gardener: GardenerCfg = Field(default_factory=GardenerCfg)  # pyright: ignore[reportArgumentType] (pydantic model with all defaults)
    themes: ThemesCfg = Field(default_factory=ThemesCfg)
    prep: PrepCfg = Field(default_factory=PrepCfg)
    tracing: TracingCfg = Field(default_factory=TracingCfg)  # pyright: ignore[reportArgumentType] (pydantic model with all defaults)
    code: CodeCfg = Field(default_factory=CodeCfg)
    clip: ClipCfg = Field(default_factory=ClipCfg)
    mail_capture: MailCaptureCfg = Field(default_factory=MailCaptureCfg)  # pyright: ignore[reportArgumentType] (pydantic model with all defaults)
    issue_todos: IssueTodosCfg = Field(default_factory=IssueTodosCfg)
    publish: PublishCfg = Field(default_factory=PublishCfg)
    downloads: list[DownloadCfg] = Field(default_factory=list, max_length=20)
    drafts: DraftsCfg = Field(default_factory=DraftsCfg)  # pyright: ignore[reportArgumentType] (pydantic model with all defaults)
    images: ImagesCfg = Field(default_factory=ImagesCfg)
    # Integration plugins that are on, with their settings (fathom.core.plugins).
    plugins: dict[str, dict[str, str]] = Field(default_factory=dict)
    mcp_timeout_s: int = 60

    @field_validator("vault")
    @classmethod
    def _expand_vault(cls, v: Path) -> Path:
        return v.expanduser()


def fathom_home() -> Path:
    env = os.environ.get("FATHOM_HOME")
    return Path(env).expanduser() if env else Path.home() / ".fathom"


def ensure_home(home: Path) -> Path:
    """Create the Fathom home (mode 0700) if missing; an existing folder is left as is."""
    home = Path(home)
    if not home.exists():
        home.mkdir(parents=True, mode=0o700, exist_ok=True)
        home.chmod(0o700)
    _ensure_mcp_json(home)
    return home


def _ensure_mcp_json(home: Path) -> Path:
    path = home / "mcp.json"
    if not path.exists():
        default = resources.files("fathom.resources.defaults").joinpath("mcp.json")
        path.write_text(default.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def _ensure_config(home: Path) -> Path:
    path = home / "config.yaml"
    if not path.exists():
        ensure_home(home)
        default = resources.files("fathom.resources.defaults").joinpath("config.yaml")
        path.write_text(default.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def _line_for(root: yaml.Node | None, loc: tuple[Any, ...]) -> int | None:
    """1-based line of the deepest node along ``loc`` that exists in the YAML."""
    node = root
    if node is None:
        return None
    for key in loc:
        child = None
        if isinstance(node, yaml.MappingNode):
            for k, v in node.value:
                if getattr(k, "value", None) == key:
                    child = v
                    break
        elif (
            isinstance(node, yaml.SequenceNode)
            and isinstance(key, int)
            and 0 <= key < len(node.value)
        ):
            child = node.value[key]
        if child is None:
            break
        node = child
    return node.start_mark.line + 1


def _collect(path: Path) -> tuple[FathomConfig | None, list[ConfigError]]:
    text = path.read_text(encoding="utf-8")
    try:
        root = yaml.compose(text)
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        line = mark.line + 1 if mark else None
        return None, [ConfigError(path, line, f"invalid YAML: {exc}")]
    if data is None:
        data = {}
    if not isinstance(data, dict):
        return None, [ConfigError(path, 1, "top level must be a mapping")]

    try:
        cfg = FathomConfig.model_validate(data)
    except ValidationError as exc:
        errs = [
            ConfigError(
                path,
                _line_for(root, tuple(e["loc"])),
                ".".join(str(p) for p in e["loc"]) + ": " + e["msg"],
            )
            for e in exc.errors()
        ]
        return None, errs

    errs = []
    from fathom.core import dummy

    if dummy.enabled():
        return cfg, errs  # dummy mode: no model profile is needed
    if cfg.models and cfg.orchestrator.model not in cfg.models:
        errs.append(
            ConfigError(
                path,
                _line_for(root, ("orchestrator", "model")),
                f"orchestrator.model references unknown model profile "
                f"'{cfg.orchestrator.model}' (known: {', '.join(sorted(cfg.models))})",
            )
        )
    elif not cfg.models:
        errs.append(
            ConfigError(path, _line_for(root, ("models",)), "no model profiles defined")
        )
    return (cfg if not errs else None), errs


def check_config(home: Path) -> list[ConfigError]:
    """Return every problem found in ``home/config.yaml`` (empty list if valid)."""
    from fathom.core.mcp_config import load_mcp_config

    home = Path(home)
    errs = _collect(_ensure_config(home))[1]
    _ensure_mcp_json(home)
    try:
        load_mcp_config(home)
    except ConfigError as exc:
        errs.append(exc)
    return errs


def load_config(home: Path | None = None) -> FathomConfig:
    """Load config, creating defaults first if missing; raise the first error."""
    path = _ensure_config(Path(home) if home is not None else fathom_home())
    cfg, errs = _collect(path)
    if errs:
        raise errs[0]
    assert cfg is not None
    env_vault = vault_from_env()
    if env_vault is not None:
        cfg = cfg.model_copy(update={"vault": env_vault})
    return cfg


def vault_from_env() -> Path | None:
    """The vault named by ``FATHOM_VAULT`` (set by the Docker image), if non-empty."""
    env = os.environ.get("FATHOM_VAULT", "").strip()
    return Path(env).expanduser() if env else None


def set_vault(home: Path, vault: Path) -> None:
    """Point ``vault:`` in ``home/config.yaml`` at ``vault`` (comments preserved)."""
    path = _ensure_config(Path(home))
    text = path.read_text(encoding="utf-8")
    new = f"vault: {json.dumps(str(vault))}"
    out, n = re.subn(r"(?m)^vault:[^\n]*", lambda _m: new, text, count=1)
    if n == 0:
        out = new + "\n" + text
    path.write_text(out, encoding="utf-8")

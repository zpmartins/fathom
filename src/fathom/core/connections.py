"""Which MCP server does which job (ADR-0018).

Fathom names no outside service. A few of its features call a tool of an MCP
server themselves, with no model: reading mail to capture, adding a calendar
event, reading and moving an issue, publishing a status page, fetching a
received file's bytes. For each job the owner picks any server in ``mcp.json``
and says which of its tools does it, with which arguments, and where the
answer is in its reply:

============  ==========================  ==================================
job           ``config.yaml``             used by
============  ==========================  ==================================
``mail``      ``mail_capture.source``     capture from email (F-037, F-041)
``calendar``  ``mail_capture.calendar``   ``[fathom event]`` mails (F-038)
``issues``    ``issue_todos.source``      issue to-dos (F-048)
``publish``   ``publish.source``          status pages (F-049)
``files``     ``downloads``               ``attach_file`` (F-020, F-041)
``replies``   ``drafts``                  drafted replies you send
============  ==========================  ==================================

Settings → Integrations → Connections edits them; ``fathom connections``
lists them. Each job's shape is a model in :mod:`fathom.core.config`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fathom.core.config import FathomConfig, load_config


class BadConnection(ValueError):
    """A connection that cannot be saved; the message is for the owner."""


# -- shared by the jobs -------------------------------------------------------------


def fill(value: Any, values: dict[str, Any]) -> Any:
    """Argument templates: ``"{number}"`` alone keeps its type, inside other
    text it is text; an unknown name is left as it is."""
    if isinstance(value, str):
        whole = re.fullmatch(r"\{(\w+)\}", value)
        if whole and whole[1] in values:
            return values[whole[1]]
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m[1], m[0])), value)
    if isinstance(value, list):
        return [fill(v, values) for v in value]
    if isinstance(value, dict):
        return {k: fill(v, values) for k, v in value.items()}
    return value


def blocked(home: Path, server: str, tool: str) -> bool:
    """The owner set this tool to Block in Settings → MCP servers."""
    from fathom.core import mcp_tools

    try:
        entry = (
            mcp_tools.load(home)["servers"].get(server, {}).get("tools", {}).get(tool)
        )
    except Exception:  # noqa: BLE001 - an unreadable file is reported elsewhere
        return False
    return bool(entry) and entry.get("permission") == "deny"


def downloads(home: Path, cfg: FathomConfig | None = None) -> dict[str, dict[str, str]]:
    """The tools that hand over a file's bytes, by MCP server name."""
    cfg = cfg or load_config(Path(home))
    return {d.server: d.model_dump() for d in cfg.downloads}


# -- the jobs, as the Settings screen shows them ---------------------------------------


@dataclass(frozen=True)
class Job:
    id: str
    title: str
    about: str
    path: tuple[str, ...]  # where it is in config.yaml
    # Each tool to pick: {name, label, optional, values, fields: [{key, label, hint, optional}]}
    parts: tuple[dict[str, Any], ...]
    fields: tuple[dict[str, Any], ...] = ()  # of the job itself


def _field(key: str, label: str, hint: str = "", optional: bool = False) -> dict[str, Any]:
    return {"key": key, "label": label, "hint": hint, "optional": optional}


def _part(name: str, label: str, values: str, *fields: dict[str, Any], optional: bool = False) -> dict[str, Any]:
    return {"name": name, "label": label, "values": values, "fields": list(fields), "optional": optional}


JOBS: tuple[Job, ...] = (
    Job(
        "calendar",
        "Calendar",
        "Adds the events you mail yourself, after you press Add to calendar.",
        ("mail_capture", "calendar"),
        (
            _part(
                "",
                "Tool that creates an event",
                "{subject}, {start}, {end} (local), {start_utc}, {end_utc}, {start_iso}, {end_iso}, {minutes}",
            ),
        ),
    ),
    Job(
        "issues",
        "Issue tracker",
        "Reads an issue's status for issue to-dos, and moves it to done when you say so.",
        ("issue_todos", "source"),
        (
            _part(
                "get",
                "Tool that reads an issue",
                "{key}, {number}",
                _field("status", "Status name", "Where it is in the reply, e.g. status or issue.status.name"),
                _field("category", "Status group", "If statuses are grouped (to do, doing, done): where the group is", True),
            ),
            _part(
                "transitions",
                "Tool that lists an issue's moves",
                "{key}, {number}",
                _field("items", "List of moves", "\".\" when the reply is the list"),
                _field("id", "Move id"),
                _field("name", "Move name"),
                _field("category", "Leads to", "The status, or status group, the move leads to"),
                optional=True,
            ),
            _part("transition", "Tool that moves an issue", "{key}, {number}, {transition} (the chosen move's id)"),
        ),
        (_field("done", "Statuses that mean done", "Separated by commas, any case"),),
    ),
    Job(
        "publish",
        "Status pages",
        "Publishes the status report you previewed, after you press Publish.",
        ("publish", "source"),
        (
            _part(
                "create",
                "Tool that creates a page",
                "{title}, {body} (Markdown), {space}",
                _field("id", "New page's id", "Where it is in the reply"),
            ),
            _part("update", "Tool that updates a page", "{title}, {body} (Markdown), {page}"),
        ),
        (_field("space", "Default place", "A space, folder or parent page id; a page's publish_space wins", True),),
    ),
)


def job(job_id: str) -> Job:
    for j in JOBS:
        if j.id == job_id:
            return j
    raise BadConnection(f"no connection named {job_id!r}")


def _value(cfg: FathomConfig, j: Job) -> dict[str, Any] | None:
    node: Any = cfg
    for key in j.path:
        node = getattr(node, key)
    return node.model_dump(exclude_none=True) if node is not None else None


def value_of(home: Path, job_id: str) -> dict[str, Any] | None:
    """What does a job now, unmasked."""
    return _value(load_config(Path(home)), job(job_id))


def _servers(home: Path) -> list[dict[str, Any]]:
    """Every MCP server and the tools it was last seen to offer."""
    from fathom.core import mcp_tools
    from fathom.core.settings import mcp_server_names

    try:
        seen = mcp_tools.load(home)["servers"]
    except Exception:  # noqa: BLE001 - an unreadable file is reported elsewhere
        seen = {}
    return [
        {"name": n, "tools": sorted(seen.get(n, {}).get("tools", {}))}
        for n in sorted(mcp_server_names(home))
    ]


def state(home: Path) -> dict[str, Any]:
    """Every job, what it uses, and the servers and tools to pick from."""
    home = Path(home)
    cfg = load_config(home)
    return {
        "servers": _servers(home),
        "jobs": [
            {
                "id": j.id,
                "title": j.title,
                "about": j.about,
                "parts": list(j.parts),
                "fields": list(j.fields),
                "value": _value(cfg, j),
            }
            for j in JOBS
        ],
        "downloads": [d.model_dump() for d in cfg.downloads],
        "drafts": cfg.drafts.model_dump(),
    }


def _check_servers(home: Path, names: list[str]) -> None:
    from fathom.core.settings import mcp_server_names

    known = set(mcp_server_names(home))
    for n in names:
        if n not in known:
            raise BadConnection(
                f"no MCP server named {n!r}: add it under Settings → MCP servers first"
            )


def save(home: Path, job_id: str, value: dict[str, Any] | None) -> None:
    """Set (or, with ``None``, clear) what does a job."""
    from fathom.core.settings import set_section

    home = Path(home)
    j = job(job_id)
    if value is not None:
        _check_servers(home, [str(value.get("server") or "")])
    section, key = j.path
    set_section(home, section, {key: value})


def save_downloads(home: Path, value: list[dict[str, Any]]) -> None:
    from fathom.core.settings import edit_config

    home = Path(home)
    names = [str(d.get("server") or "") for d in value]
    _check_servers(home, names)
    if len(set(names)) != len(names):
        raise BadConnection("one download tool for each MCP server")

    def change(data: Any) -> None:
        if value:
            data["downloads"] = value
        else:
            data.pop("downloads", None)

    edit_config(home, change)


def save_drafts(home: Path, value: dict[str, str]) -> None:
    from fathom.core.settings import set_section

    set_section(Path(home), "drafts", dict(value))


def summary(home: Path) -> list[tuple[str, str, str]]:
    """``(job, title, what does it)`` for the terminal."""
    home = Path(home)
    cfg = load_config(home)
    src = cfg.mail_capture.source
    out = [("mail", "Capture from email", f"{src.server}: {src.tool}" if src else "")]
    for j in JOBS:
        v = _value(cfg, j)
        tools = [v["tool"]] if v and "tool" in v else [v[p["name"]]["tool"] for p in j.parts if v and p["name"] in v]
        out.append((j.id, j.title, f"{v['server']}: {', '.join(tools)}" if v else ""))
    out.append(("files", "Received files", ", ".join(f"{d.server}: {d.tool}" for d in cfg.downloads)))
    out.append(("replies", "Drafted replies", f"mail through {cfg.drafts.mail_server}, chat through {cfg.drafts.chat_server}"))
    return out

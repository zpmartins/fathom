"""Making agents easy (F-022): templates, a plain-words draft, review, create.

Every way of starting an agent ends in the same **draft**, a plain dict the
owner reviews before anything is written:

    {name, description, tools, model, prompt, schedule, task, approvals,
     notes, template, origin, request}

- :func:`from_template` fills one of :data:`TEMPLATES`.
- :func:`draft_from_words` reads a sentence like "every Friday at 4pm, write
  release notes from merged tickets" without a model: the name, the
  tools (core ones, the MCP servers and systems it names), a schedule and the
  approval rules it would want. Instant, offline, and the fallback for:
- :func:`draft_with_model`, which asks the orchestrator's model for the same
  draft and checks its answer with :func:`clean_draft` like any other.
- The orchestrator's ``draft_agent`` tool (chat) saves a draft for review in
  ``<home>/agent-drafts/`` (:func:`save_draft`); it never creates an agent.

:func:`clean_draft` is the one gate: a valid free name, known tools only (no
``tools.py``: code never comes from a draft), a known chat model, a valid
cron schedule, and approval rules that name this agent and never allow
every tool. :func:`create_from_draft` then writes the agent folder (as the
Settings screen does), a routine when there is a schedule, and the rules
the owner kept, undoing the agent when a later step fails.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets as _secrets
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fathom.core.config import load_config
from fathom.core.registry import NAME_RE

DRAFTS_DIR = "agent-drafts"
_DRAFT_ID_RE = re.compile(r"^a-[a-z0-9]{8}$")
RESERVED = frozenset({"orchestrator", "general-purpose"})
MAX_REQUEST = 4000
MAX_PROMPT = 40_000
MAX_RULES = 12

# -- templates ---------------------------------------------------------------------

_REPORT = (
    "## Report\nFinish with one final report. Put anything you need from the "
    "owner in a `## Questions` section.\n"
)
_NEVER = "## Never\n- Write to `raw/` directly.\n- Handle secrets.\n"

TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "researcher",
        "label": "Researcher",
        "hint": "Finds and explains what the notes say. Writes nothing.",
        "tools": ["search", "graph"],
        "job": "You answer questions from the owner's notes{about}.",
        "steps": [
            "Search the wiki before answering and follow links to related pages.",
            "Cite the pages you used as [[Page name]].",
            "Say plainly when the notes do not hold the answer; never guess.",
            "Do not change any page.",
        ],
    },
    {
        "id": "writer",
        "label": "Writer",
        "hint": "Writes and updates wiki pages.",
        "tools": ["files", "search", "graph"],
        "job": "You keep the wiki's pages{about} accurate and readable.",
        "steps": [
            "Search first: update an existing page rather than make a second one.",
            "Link people, projects and concepts as [[Page name]].",
            "Keep the page's front matter and headings.",
            "Say what you changed, page by page.",
        ],
    },
    {
        "id": "reporter",
        "label": "Regular report",
        "hint": "Writes a summary page on a schedule (a weekly update, say).",
        "tools": ["files", "search", "graph", "actions", "portfolio"],
        "schedule": "0 16 * * 5",
        "job": "You write a regular report{about} from the owner's notes.",
        "steps": [
            (
                "Read what changed since the last report: recent pages, open to-dos "
                "and initiative status."
            ),
            (
                "Write the report as one wiki page dated today, short sections, "
                "each point linked to its page."
            ),
            "Lead with what needs the owner's attention.",
        ],
    },
    {
        "id": "follow-up",
        "label": "Follow-ups",
        "hint": "Keeps to-dos and promises from going stale.",
        "tools": ["search", "actions", "meetings"],
        "job": "You keep the owner's to-dos and follow-ups{about} moving.",
        "steps": [
            "List open to-dos that are overdue or have no owner or date.",
            "Check recent meetings for promises that never became a to-do.",
            "Suggest the next step for each; change a to-do only when asked.",
        ],
    },
    {
        "id": "systems",
        "label": "Systems explorer",
        "hint": "Looks things up in your connected corporate systems.",
        "tools": ["files", "search", "systems", "system:*"],
        "job": "You look things up in the owner's corporate systems{about}.",
        "steps": [
            (
                "Read the system's page (list_systems) before calling it, and stay "
                "within its limits."
            ),
            "Prefer the fewest requests; say what you looked up.",
            "Save useful findings as wiki pages, with where they came from.",
        ],
    },
    {
        "id": "blank",
        "label": "Blank",
        "hint": "Choose everything yourself.",
        "tools": [],
        "job": "",
        "steps": [],
    },
]
_TEMPLATES = {t["id"]: t for t in TEMPLATES}


def templates() -> list[dict[str, Any]]:
    """The templates for the web UI and ``fathom agents templates``."""
    return [
        {
            "id": t["id"],
            "label": t["label"],
            "hint": t["hint"],
            "tools": list(t["tools"]),
            "schedule": t.get("schedule"),
        }
        for t in TEMPLATES
    ]


def _prompt(name: str, job: str, steps: list[str], files: bool) -> str:
    if not job and not steps:
        return ""
    lines = [f"You are the {name} agent. {job}".rstrip(), ""]
    if steps:
        lines += ["## How you work", *(f"- {s}" for s in steps), ""]
    never = _NEVER if files else _NEVER + "- Change any page.\n"
    return "\n".join(lines) + "\n" + _REPORT + "\n" + never


def from_template(
    template: str, name: str = "", about: str = "", home: Path | None = None
) -> dict[str, Any]:
    """A draft from template ``template`` ("" or "blank" for an empty one)."""
    t = _TEMPLATES.get(template or "blank")
    if t is None:
        raise ValueError(f"unknown template {template!r}")
    about = " ".join(about.split()).rstrip(".")
    name = name.strip() or (_name_from(about) if about else t["id"])
    if home is not None:
        name = free_name(home, name)
    tools = list(t["tools"])
    job = t["job"].format(about=f" about {about}" if about else "")
    schedule = t.get("schedule")
    return {
        "name": name,
        "description": about[:1].upper() + about[1:] + "." if about else t["hint"],
        "tools": tools,
        "model": None,
        "prompt": _prompt(name, job, t["steps"], "files" in tools),
        "schedule": schedule,
        "task": _task(name, about or t["hint"]) if schedule else "",
        "approvals": [],
        "notes": [],
        "template": t["id"],
        "origin": "template",
        "request": about,
    }


# -- reading plain words -----------------------------------------------------------

_DAYS = {
    "sunday": 0,
    "monday": 1,
    "tuesday": 2,
    "wednesday": 3,
    "thursday": 4,
    "friday": 5,
    "saturday": 6,
}
_DAY_RE = r"(sun|mon|tues|tue|wednes|wed|thurs|thu|fri|satur|sat)(?:day)?s?\b"
_DAY_SHORT = {
    "sun": 0,
    "mon": 1,
    "tue": 2,
    "tues": 2,
    "wed": 3,
    "wednes": 3,
    "thu": 4,
    "thurs": 4,
    "fri": 5,
    "sat": 6,
    "satur": 6,
}
_TIME_RE = re.compile(
    r"\b(?:at|by|around)\s+(\d{1,2})(?:[:.h](\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?",
    re.IGNORECASE,
)
_TIME24_RE = re.compile(r"\b(\d{1,2}):(\d{2})\b")
_PART_OF_DAY = {
    "morning": (8, 0),
    "noon": (12, 0),
    "midday": (12, 0),
    "lunchtime": (12, 0),
    "afternoon": (14, 0),
    "end of (?:the )?day": (17, 0),
    "evening": (18, 0),
    "night": (21, 0),
}


def _time_of(text: str) -> tuple[int, int] | None:
    m = _TIME_RE.search(text)
    if m:
        hour, minute = int(m[1]), int(m[2] or 0)
        mer = (m[3] or "").lower().replace(".", "")
        if mer == "pm" and hour < 12:
            hour += 12
        elif mer == "am" and hour == 12:
            hour = 0
        if hour <= 23 and minute <= 59:
            return hour, minute
    m = _TIME24_RE.search(text)
    if m and int(m[1]) <= 23 and int(m[2]) <= 59:
        return int(m[1]), int(m[2])
    for words, at in _PART_OF_DAY.items():
        if re.search(rf"\b{words}s?\b", text, re.IGNORECASE):
            return at
    return None


def schedule_from_words(text: str) -> tuple[str | None, str]:
    """A cron schedule for the first schedule phrase in ``text``, and the text
    without that phrase: "every Friday at 4pm" -> ``0 16 * * 5``. ``None`` when
    the text names no schedule."""
    low = text.lower()
    days: list[int] | None = None
    month_day: int | None = None
    hourly = False
    patterns: list[str] = []
    many = rf"\b(?:every|each|on)\s+((?:{_DAY_RE})(?:\s*(?:,|and|&)\s*(?:{_DAY_RE}))*)"
    if m := re.search(many, low):
        days = sorted({_DAY_SHORT[d] for d in re.findall(_DAY_RE, m[1])})
        patterns.append(m[0])
    elif m := re.search(r"\b(sun|mon|tues|wednes|thurs|fri|satur)days\b", low):
        # "Fridays at 4": a day named in the plural reads as every one
        days = [_DAY_SHORT[m[1]]]
        patterns.append(m[0])
    if m := re.search(
        r"\b(?:every\s+|each\s+|on\s+)?week\s?days?\b|\bmonday to friday\b", low
    ):
        days = [1, 2, 3, 4, 5]
        patterns.append(m[0])
    if days is None:
        if m := re.search(r"\b(?:every|each)\s+hour\b|\bhourly\b", low):
            hourly = True
            patterns.append(m[0])
        elif m := re.search(
            r"\b(?:every|each)\s+(?:day|morning|evening|night|afternoon)\b|\bdaily\b|\bnightly\b",
            low,
        ):
            days = []
            patterns.append(m[0])
        elif m := re.search(
            r"\b(?:every|each)\s+week\b|\bweekly\b|\bonce a week\b", low
        ):
            days = [1]
            patterns.append(m[0])
        elif m := re.search(
            r"\b(?:every|each)\s+month\b|\bmonthly\b|\bfirst (?:day )?of (?:the|each|every) month\b"
            r"|\bstart of (?:the|each|every) month\b",
            low,
        ):
            month_day = 1
            patterns.append(m[0])
    if days is None and month_day is None and not hourly:
        return None, text
    at = _time_of(text)
    if at is not None:
        tm = _TIME_RE.search(text) or _TIME24_RE.search(text)
        if tm:
            patterns.append(tm[0].lower())
    hour, minute = at or (9, 0)
    if hourly:
        cron = f"{minute if at else 0} * * * *"
    elif month_day is not None:
        cron = f"{minute} {hour} {month_day} * *"
    elif days:
        cron = f"{minute} {hour} * * {_days_field(days)}"
    else:
        cron = f"{minute} {hour} * * *"
    rest = text
    for p in patterns:
        rest = re.sub(re.escape(p), " ", rest, count=1, flags=re.IGNORECASE)
    rest = re.sub(r"\s+([,.;])", r"\1", " ".join(rest.split())).strip(" ,;:")
    rest = re.sub(r"^(?:and|then)\s+", "", rest, flags=re.IGNORECASE)
    return cron, rest


def _days_field(days: list[int]) -> str:
    if days == [1, 2, 3, 4, 5]:
        return "1-5"
    return ",".join(str(d) for d in days)


def describe_schedule(cron: str | None) -> str:
    """A cron string in words, for the few shapes drafts make ("" otherwise)."""
    if not cron:
        return ""
    parts = cron.split()
    if len(parts) != 5:
        return cron
    minute, hour, dom, month, dow = parts
    if not (minute.isdigit() and (hour.isdigit() or hour == "*")) or month != "*":
        return cron
    if hour == "*":
        return f"every hour at :{int(minute):02d}" if dom == dow == "*" else cron
    at = f"{int(hour):02d}:{int(minute):02d}"
    names = list(_DAYS)
    if dom == "*" and dow == "*":
        return f"every day at {at}"
    if dom == "*" and dow == "1-5":
        return f"weekdays at {at}"
    if dom == "*" and re.fullmatch(r"[0-6](,[0-6])*", dow):
        days = [names[int(d)].title() for d in dow.split(",")]
        return f"every {' and '.join(days)} at {at}"
    if dow == "*" and dom.isdigit():
        return f"on day {dom} of each month at {at}"
    return cron


_STOP = set(
    """
    a an the and or but if then so to of for from in on at by with about into onto
    over under than as is are be been being am i me my mine we us our you your it its
    this that these those there here which who whom whose what when where why how
    agent agents assistant bot helper fathom please can could would should will shall
    want need like make makes create creates build builds write writes keep keeps
    help helps me tell tells give gives send sends let lets do does done get gets
    look looks find finds check checks watch watches read reads track tracks
    every each daily weekly monthly hourly morning evening night afternoon day days
    week weeks month months hour hours am pm all any some new also just only always
    never not no don't dont up out off one them they he she his her their
    summarise summarize summarises summarizes summary answer answers question
    questions report reports draft drafts list lists explain explains review
    reviews prepare prepares remind reminds collect collects gather gathers
    monday tuesday wednesday thursday friday saturday sunday mondays tuesdays
    wednesdays thursdays fridays saturdays sundays weekday weekdays
    """.split()  # noqa: SIM905 - a word list reads better as text
)

# Words that ask for a core tool group.
_TOOL_WORDS: list[tuple[str, str]] = [
    (
        (
            r"\b(writ\w*|draft\w*|updat\w*|maintain\w*|summar\w*|record\w*|log\w*|report\w*|"
            r"page|pages|note down|document\w*|digest|recap|notes? on|keep .* up to date)\b"
        ),
        "files",
    ),
    (
        r"\b(action|actions|to-?dos?|tasks?|follow[- ]?ups?|owe[ds]?|due|deadlines?|overdue)\b",
        "actions",
    ),
    (
        r"\b(meetings?|transcripts?|minutes|1:1s?|one-on-ones?|stand-?ups?)\b",
        "meetings",
    ),
    (
        r"\b(initiatives?|platforms?|portfolio|status|milestones?|risks?|roadmap)\b",
        "portfolio",
    ),
    (
        r"\b(duplicates?|contacts?|people|person|colleagues?|team members?)\b",
        "contacts",
    ),
    (
        r"\b(repl(?:y|ies)|respond\w*|answer emails?|draft (?:an )?(?:email|answer|response)s?)\b",
        "drafts",
    ),
    (r"\b(links?|related|connections?|graph)\b", "graph"),
    (r"\b(raw sources?|save (?:the )?sources?|archive)\b", "save_source"),
    (r"\b(lint|broken links|orphan\w*|tidy|health check)\b", "lint"),
    (r"\b(facts?|claims?|provenance|contradict\w*|stale|as of)\b", "claims"),
    (
        (
            r"\b(source code|code ?base|repositor(?:y|ies)|repos?|modules?|hotspots?"
            r"|bus factor|tech(?:nical)? debt)\b"
        ),
        "code",
    ),
    (r"\b(attach\w*|received files?|attachments?)\b", "attach"),
]

# Words that name a kind of work done through an MCP server, not a product:
# which of the owner's servers does it is worked out in ``_servers_by_kind``.
_SERVICE_WORDS: list[tuple[str, str]] = [
    (r"\b(tickets?|issues?|issue tracker|sprints?|epics?|backlog)\b", "issues"),
    (r"\b(e-?mails?|mails?|inbox)\b", "mail"),
    (r"\b(calendar|invites?|schedule[ds]? meetings?)\b", "calendar"),
    (r"\b(chats?|channels?)\b", "chat"),
]
_READ_TOOLS = "*get*|*list*|*search*|*read*|*find*"
_WRITE_TOOLS = (
    "*send*|*create*|*update*|*delete*|*post*|*reply*|*forward*|*move*|*transition*"
)
_READ_ONLY_RE = re.compile(
    r"\b(read[- ]only|never (?:send|post|change|update|write)|"
    r"(?:do not|don't|dont|without) (?:send\w*|post\w*|chang\w*|updat\w*))\b",
    re.IGNORECASE,
)


def _name_from(text: str) -> str:
    words = [
        w
        for w in re.findall(
            r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", text.lower().replace("'", "")
        )
        if w not in _STOP and len(w) > 1
    ]
    name = "-".join(words[:2]) or "helper"
    name = re.sub(r"-+", "-", name)[:40].strip("-")
    return name if NAME_RE.fullmatch(name) else "helper"


_PREAMBLE_RE = re.compile(
    r"^(?:please\s+)?(?:(?:i|we)\s+(?:want|need|would like|'d like)\s+)?"
    r"(?:(?:create|make|build|add|set up)\s+)?(?:an?\s+|one\s+)?"
    r"(?:agent|assistant|bot|helper)\s*(?:that|which|who|to)?\s+",
    re.IGNORECASE,
)


def _strip_preamble(text: str) -> str:
    """ "An agent that watches..." -> "watches..."."""
    rest = _PREAMBLE_RE.sub("", text, count=1).strip()
    return rest or text


def _task(name: str, request: str) -> str:
    request = " ".join(request.split()).rstrip(".")
    return f"Use the {name} agent: {request}." if request else f"Use the {name} agent."


def _servers_by_kind(home: Path) -> dict[str, str]:
    """The MCP server that does each kind of work here: the one the owner
    chose for it (Settings → Integrations), else the one named after it."""
    cfg = load_config(home)
    issues, chat = cfg.issue_todos.source, cfg.plugins.get("chat", {})
    tracker = cfg.plugins.get("work-tracker", {})
    calendar = cfg.mail_capture.calendar
    return {
        "mail": cfg.drafts.mail_server,
        "calendar": calendar.server if calendar else "calendar",
        "chat": chat.get("server") or cfg.drafts.chat_server,
        "issues": tracker.get("issues") or (issues.server if issues else "issues"),
    }


def _catalogue(home: Path) -> dict[str, Any]:
    """What a draft may use here: tools, MCP servers, systems, chat models."""
    from fathom.core.settings import AGENT_TOOLS, mcp_server_names
    from fathom.core.systems import load_systems
    from fathom.core.vault import Vault

    cfg = load_config(home)
    try:
        systems = sorted(load_systems(Vault(cfg.vault))[0])
    except Exception:  # noqa: BLE001 - a vault that will not load has no systems
        systems = []
    return {
        "tools": [t for t in AGENT_TOOLS if t != "tools.py"],
        "mcp_servers": mcp_server_names(home),
        "systems": systems,
        "models": sorted(n for n, p in cfg.models.items() if p.kind == "chat"),
        "default_model": cfg.orchestrator.model,
    }


def draft_from_words(home: Path, text: str) -> dict[str, Any]:
    """A draft agent from a plain description, without a model."""
    home = Path(home)
    request = " ".join(text.split())[:MAX_REQUEST]
    if not request:
        raise ValueError("describe what the agent should do")
    cat = _catalogue(home)
    schedule, job_text = schedule_from_words(_strip_preamble(request))
    low = job_text.lower()
    name = free_name(home, _name_from(job_text))
    notes: list[str] = []
    tools = ["search"]
    for pattern, tool in _TOOL_WORDS:
        if re.search(pattern, low) and tool not in tools:
            tools.append(tool)
    if "files" in tools and "graph" not in tools:
        tools.append("graph")
    approvals: list[dict[str, Any]] = []
    read_only = bool(_READ_ONLY_RE.search(request))
    if read_only and "files" in tools:
        tools.remove("files")
    by_kind = _servers_by_kind(home)
    kinds: dict[str, str] = {}  # server -> the kind of work it was picked for
    servers: list[str] = []
    for pattern, kind in _SERVICE_WORDS:
        server = by_kind[kind]
        if re.search(pattern, low) and server not in servers:
            servers.append(server)
            kinds[server] = kind
    for server in cat["mcp_servers"]:
        if re.search(rf"\b{re.escape(server)}\b", low) and server not in servers:
            servers.append(server)
    for server in servers:
        if server in cat["mcp_servers"]:
            tools.append(f"mcp:{server}")
        elif server in kinds:
            tools.append(f"mcp:{server}?")
            notes.append(
                f"It uses the {server!r} MCP server, which is not set up yet: add "
                f"one for {kinds[server]} under that name in Settings → MCP servers. "
                "Until then the agent runs without it."
            )
        else:
            continue
        approvals.append(
            {
                "tool": _READ_TOOLS,
                "source": f"mcp:{server}",
                "decision": "allow",
                "why": f"Let it read {server} without asking each time.",
            }
        )
        if read_only:
            approvals.append(
                {
                    "tool": _WRITE_TOOLS,
                    "source": f"mcp:{server}",
                    "decision": "deny",
                    "why": f"You said it must not change anything in {server}.",
                }
            )
    named_systems = [
        s for s in cat["systems"] if re.search(rf"\b{re.escape(s)}\b", low)
    ]
    if named_systems or re.search(r"\b(corporate )?systems?\b", low):
        tools.append("systems")
        tools += [f"system:{s}" for s in named_systems] or ["system:*"]
    if "drafts" in tools and not {"mail", "chat"} & set(kinds.values()):
        notes.append("It drafts replies for you to review; it never sends them.")

    template = (
        "writer"
        if "files" in tools
        else "systems"
        if "systems" in tools
        else "researcher"
    )
    if schedule and "files" in tools:
        template = "reporter"
    job = job_text[:1].upper() + job_text[1:]
    job = job.rstrip(".") + "."
    steps = _steps_for(tools, servers, read_only)
    prompt = _prompt(name, f"Your job: {job}", steps, "files" in tools)
    if schedule:
        notes.append(
            f"Runs {describe_schedule(schedule)} as the routine {name!r}; "
            "untick the schedule to run it only when you ask."
        )
    else:
        notes.append(
            "Runs when you or the orchestrator ask; add a schedule to run it regularly."
        )
    return clean_draft(
        home,
        {
            "name": name,
            "description": _description(job, tools),
            "tools": tools,
            "model": None,
            "prompt": prompt,
            "schedule": schedule,
            "task": _task(name, job_text) if schedule else "",
            "approvals": approvals,
            "notes": notes,
            "template": template,
            "origin": "words",
            "request": request,
        },
    )


def _description(job: str, tools: list[str]) -> str:
    desc = job if len(job) <= 300 else job[:297].rsplit(" ", 1)[0] + "..."
    if "files" not in tools:
        desc += " Reads only; it does not change pages."
    return desc


def _steps_for(tools: list[str], servers: list[str], read_only: bool) -> list[str]:
    steps = ["Search the wiki first for what the owner already knows."]
    for s in servers:
        if f"mcp:{s}" in tools or f"mcp:{s}?" in tools:
            verb = "Read" if read_only else "Use"
            steps.append(
                f"{verb} {s} through its tools; quote ids and links so the owner can check."
            )
    if "systems" in tools:
        steps.append("Read a system's page (list_systems) before calling it.")
    if "actions" in tools:
        steps.append("Work with to-dos through list_actions and update_action.")
    if "meetings" in tools:
        steps.append("Use meeting notes and transcripts (read_transcript) as sources.")
    if "portfolio" in tools:
        steps.append("Check initiative and platform pages with status_check.")
    if "drafts" in tools:
        steps.append(
            "Write any reply with draft_reply for the owner to review; never send."
        )
    if "files" in tools:
        steps.append(
            "Write results as wiki pages, linking people and projects as [[Page name]]."
        )
    else:
        steps.append("Answer in your report; do not change pages.")
    return steps


# -- the model's draft --------------------------------------------------------------

_AI_INSTRUCTIONS = """You design one specialist agent for Fathom, a personal knowledge \
assistant. The owner described the agent they want. Answer with ONE JSON object and \
nothing else, with these keys:

name: lowercase letters, digits and hyphens, at most 40 characters.
description: one or two sentences. The orchestrator routes work on this text: say what \
the agent handles and what it does not.
tools: a list chosen ONLY from the allowed tools below.
prompt: the agent's instructions in Markdown (job, how it works, a "## Report" section \
saying to finish with one report and put questions under "## Questions", and a \
"## Never" section). Under 400 words.
schedule: a five-field cron string if the owner wants it to run on a schedule, else null.
task: when there is a schedule, the one-line request sent on each run, else "".
approvals: a list of at most 4 rules {tool, source, decision, why}: decision is allow, \
ask or deny; tool is a tool name or a glob such as "*get*|*list*"; source is \
"mcp:<server>" or "builtin". Suggest allow only for reading tools.
notes: a list of short remarks for the owner (assumptions, what to set up).

Allowed tools:
{tools}
Never use tools.py.
"""


def _ai_tool_list(cat: dict[str, Any]) -> str:
    from fathom.core.registry import _CORE_TOOL_MAP

    lines = [
        f"- {t}: {', '.join(_CORE_TOOL_MAP.get(t, ('write and edit wiki pages',)))}"
        for t in cat["tools"]
    ]
    lines += [
        f"- mcp:{s}: every tool of the {s} MCP server" for s in cat["mcp_servers"]
    ]
    lines += [f"- system:{s}: the corporate system {s}" for s in cat["systems"]]
    return "\n".join(lines)


def _json_in(text: str) -> dict[str, Any]:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if fence:
        text = fence[1]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("the model did not answer with a JSON object")
    data = json.loads(text[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("the model did not answer with a JSON object")  # noqa: TRY004
    return data


def draft_with_model(home: Path, text: str) -> dict[str, Any]:
    """The orchestrator's model drafts the agent; its answer goes through
    :func:`clean_draft`. When the model fails, the plain-words draft comes
    back instead, with a note saying so."""
    from langchain_core.messages import HumanMessage, SystemMessage

    from fathom.core.models import chat_model_for
    from fathom.core.secrets import Secrets
    from fathom.core.tracing import traced

    home = Path(home)
    base = draft_from_words(home, text)
    cat = _catalogue(home)
    try:
        cfg = load_config(home)
        model = chat_model_for(cfg, cfg.orchestrator.model, Secrets(home), home)
        with traced(home):
            reply = model.invoke(
                [
                    SystemMessage(
                        _AI_INSTRUCTIONS.replace("{tools}", _ai_tool_list(cat))
                    ),
                    HumanMessage(base["request"]),
                ]
            )
        content = reply.content
        if isinstance(content, list):
            content = "".join(
                c.get("text", "") if isinstance(c, dict) else str(c) for c in content
            )
        data = _json_in(str(content))
    except Exception as e:  # noqa: BLE001 - the quick draft still helps
        base["notes"].insert(
            0, f"The model could not draft it ({_short(e)}); this is the quick draft."
        )
        return base
    merged = {
        **base,
        **{
            k: data[k]
            for k in ("name", "description", "tools", "prompt")
            if data.get(k)
        },
        "schedule": data.get("schedule") or None,
        "task": data.get("task") or "",
        "approvals": data.get("approvals") or [],
        "notes": [str(n) for n in data.get("notes") or [] if str(n).strip()][:6],
        "origin": "ai",
    }
    if merged["name"] != base["name"]:
        merged["name"] = free_name(home, str(merged["name"]))
    return clean_draft(home, merged)


def _short(e: Exception) -> str:
    msg = " ".join(str(e).split()) or e.__class__.__name__
    return msg if len(msg) <= 160 else msg[:157] + "..."


# -- the gate ------------------------------------------------------------------------


def taken_names(home: Path) -> set[str]:
    from fathom.core.settings import list_agents

    data = list_agents(home)
    return {a["name"] for a in data["agents"]} | {e["name"] for e in data["errors"]}


def free_name(home: Path, name: str) -> str:
    """``name`` made valid, and suffixed (-2, -3...) when an agent has it."""
    base = re.sub(r"[^a-z0-9-]+", "-", name.strip().lower()).strip("-")[:60]
    if not base or not base[0].isalpha():
        base = f"agent-{base}".strip("-")
    taken = taken_names(home) | RESERVED
    if base not in taken:
        return base
    for i in range(2, 100):
        if f"{base}-{i}" not in taken:
            return f"{base}-{i}"
    return f"{base}-{_secrets.token_hex(2)}"


def _clean_rule(rule: Any, name: str) -> tuple[dict[str, Any] | None, str | None]:
    from fathom.core.policy import Rule

    if not isinstance(rule, dict):
        return None, "dropped an approval rule that is not a mapping"
    tool = str(rule.get("tool") or "").strip()
    source = str(rule.get("source") or "").strip() or None
    decision = str(rule.get("decision") or "ask").strip().lower()
    if not tool:
        return None, "dropped an approval rule without a tool"
    if decision not in ("allow", "ask", "deny"):
        return None, f"dropped a rule with decision {decision!r}"
    if decision == "allow" and set(tool) <= {"*", "|", " "}:
        return None, "dropped a rule that would allow every tool without asking"
    if source and not (source == "builtin" or source.startswith(("mcp:", "system:"))):
        return None, f"dropped a rule with source {source!r}"
    when = " ".join(str(rule.get("when") or "").split()) or None
    try:
        Rule(tool=tool, source=source, agent=name, when=when, decision=decision)  # type: ignore[arg-type]
    except Exception as e:  # noqa: BLE001
        return None, f"dropped an approval rule: {_short(e)}"
    out: dict[str, Any] = {"tool": tool, "agent": name, "decision": decision}
    if source:
        out["source"] = source
    if when:
        out["when"] = when
    why = " ".join(str(rule.get("why") or "").split())[:200]
    if why:
        out["why"] = why
    return out, None


def renamed(draft: dict[str, Any], old: str, new: str) -> dict[str, Any]:
    """``draft`` with "the <old> agent" in its prompt and task now naming ``new``."""
    pat = re.compile(rf"\bthe {re.escape(old)} agent\b")
    out = dict(draft, name=new)
    for key in ("prompt", "task"):
        if isinstance(out.get(key), str):
            out[key] = pat.sub(f"the {new} agent", out[key])
    return out


def clean_draft(
    home: Path, draft: dict[str, Any], *, new: bool = True
) -> dict[str, Any]:
    """``draft`` checked and normalised. Fixable problems are fixed with a note
    (unknown tools dropped, a taken name suffixed...); a missing description
    raises ValueError. ``new`` (default) requires a name no agent has."""
    from fathom.core.cron import cron_trigger
    from fathom.core.settings import AGENT_TOOLS

    home = Path(home)
    cat = _catalogue(home)
    notes = [str(n) for n in draft.get("notes") or [] if str(n).strip()]
    name = str(draft.get("name") or "").strip().lower()
    if not NAME_RE.fullmatch(name) or name in RESERVED:
        fixed = free_name(home, name or "helper")
        if name:
            notes.append(
                f"Renamed to {fixed!r}: names use lowercase letters, digits and hyphens."
            )
        name = fixed
    elif new and name in taken_names(home):
        fixed = free_name(home, name)
        notes.append(f"An agent named {name!r} exists, so this one is {fixed!r}.")
        name = fixed
    old_name = str(draft.get("name") or "").strip()
    if old_name and old_name != name:
        draft = renamed(draft, old_name, name)
    description = " ".join(str(draft.get("description") or "").split())[:1000]
    if not description:
        raise ValueError("an agent needs a description: say what it is for")
    tools: list[str] = []
    for t in draft.get("tools") or []:
        t = str(t).strip()
        bare = t.rstrip("?")
        if not t or t in tools:
            continue
        if t == "tools.py":
            notes.append("Left out tools.py: code is added to an agent folder by hand.")
        elif t in AGENT_TOOLS:
            tools.append(t)
        elif bare.startswith("mcp:") and re.fullmatch(
            r"mcp:[A-Za-z0-9_.-]+(/[^?]*)?\??", t
        ):
            server = bare[4:].split("/", 1)[0]
            if server not in cat["mcp_servers"] and not t.endswith("?"):
                t += "?"
                notes.append(
                    f"The MCP server {server!r} is not set up, so the agent runs "
                    "without it until you add it."
                )
            tools.append(t)
        elif t.startswith("system:"):
            sysname = t[7:]
            if sysname == "*" or sysname in cat["systems"]:
                tools.append(t)
            else:
                notes.append(f"Left out {t}: no system of that name is registered.")
        else:
            notes.append(f"Left out the unknown tool {t!r}.")
    if any(t.startswith("system:") for t in tools) and "systems" not in tools:
        tools.append("systems")
    model = draft.get("model") or None
    if model is not None and model not in cat["models"]:
        notes.append(
            f"Uses the default model: {model!r} is not a chat model profile here."
        )
        model = None
    prompt = str(draft.get("prompt") or "")[:MAX_PROMPT]
    schedule = " ".join(str(draft.get("schedule") or "").split()) or None
    if schedule:
        try:
            cron_trigger(schedule)
        except ValueError as e:
            notes.append(f"Dropped the schedule {schedule!r}: {_short(e)}.")
            schedule = None
    task = " ".join(str(draft.get("task") or "").split())[:MAX_REQUEST]
    if schedule and not task:
        task = _task(name, description)
    rules: list[dict[str, Any]] = []
    for rule in list(draft.get("approvals") or [])[:MAX_RULES]:
        clean, why = _clean_rule(rule, name)
        if clean is not None:
            rules.append(clean)
        elif why:
            notes.append(why[:1].upper() + why[1:] + ".")
    return {
        "name": name,
        "description": description,
        "tools": tools,
        "model": model,
        "prompt": prompt,
        "schedule": schedule,
        "schedule_text": describe_schedule(schedule),
        "task": task if schedule else "",
        "approvals": rules,
        "notes": list(dict.fromkeys(notes)),
        "template": str(draft.get("template") or ""),
        "origin": str(draft.get("origin") or "words"),
        "request": " ".join(str(draft.get("request") or "").split())[:MAX_REQUEST],
    }


# -- create ----------------------------------------------------------------------------


def create_from_draft(home: Path, draft: dict[str, Any]) -> dict[str, Any]:
    """Write the agent, its routine (when scheduled) and its approval rules.
    The draft is checked again first; a taken name is an error here (the
    owner saw the name). If the routine or the rules fail, the agent is
    removed again so nothing half-made stays."""
    from fathom.core import settings as st
    from fathom.core.policy_edit import add_rules
    from fathom.core.routines import discover_routines

    home = Path(home)
    want = str(draft.get("name") or "").strip()
    if want in taken_names(home) | RESERVED:
        raise st.SettingsError(f"an agent named {want!r} already exists")
    d = clean_draft(home, draft)
    name = d["name"]
    if draft.get("schedule") and not d["schedule"]:
        raise st.SettingsError(
            f"the schedule {draft['schedule']!r} is not a valid cron string "
            "(minute hour day month weekday)"
        )
    if name != want:
        raise st.SettingsError(f"invalid agent name {want!r}")
    changes: dict[str, Any] = {"description": d["description"], "tools": d["tools"]}
    if d["prompt"].strip():
        changes["prompt"] = d["prompt"]
    if d["model"]:
        changes["model"] = d["model"]
    agent = st.create_agent(home, name, changes)
    routine = None
    try:
        if d["schedule"]:
            routine = name if name not in discover_routines(home) else f"{name}-run"
            if routine in discover_routines(home):
                raise st.SettingsError(f"a routine named {routine!r} already exists")
            st.save_routine(
                home,
                routine,
                {
                    "description": f"Runs the {name} agent.",
                    "prompt": d["task"],
                    "schedule": d["schedule"],
                },
                create=True,
            )
        if d["approvals"]:
            add_rules(
                home,
                [{k: v for k, v in r.items() if k != "why"} for r in d["approvals"]],
            )
    except Exception:
        if routine is not None:
            with contextlib.suppress(Exception):  # it may not have been written
                st.remove_routine(home, routine)
        st.remove_agent(home, name)
        raise
    return {"agent": agent, "routine": routine, "rules": len(d["approvals"])}


# -- drafts from chat ---------------------------------------------------------------


def _drafts_dir(home: Path) -> Path:
    d = Path(home) / DRAFTS_DIR
    d.mkdir(mode=0o700, exist_ok=True)
    return d


def valid_draft_id(draft_id: str) -> bool:
    return bool(_DRAFT_ID_RE.fullmatch(draft_id))


def save_draft(home: Path, draft: dict[str, Any], thread: str = "") -> dict[str, Any]:
    """Keep a (cleaned) draft for the owner to review; returns it with its id."""
    d = clean_draft(home, draft)
    d["id"] = f"a-{_secrets.token_hex(4)}"
    d["created"] = datetime.now(UTC).isoformat(timespec="seconds")
    d["thread"] = thread
    path = _drafts_dir(home) / f"{d['id']}.json"
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".draft.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(d, fh, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return d


def list_drafts(home: Path) -> list[dict[str, Any]]:
    folder = Path(home) / DRAFTS_DIR
    out = []
    if folder.is_dir():
        for p in sorted(folder.glob("a-*.json")):
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(d, dict) and valid_draft_id(str(d.get("id"))):
                out.append(d)
    return sorted(out, key=lambda d: d.get("created", ""), reverse=True)


def get_draft(home: Path, draft_id: str) -> dict[str, Any] | None:
    if not valid_draft_id(draft_id):
        return None
    return next((d for d in list_drafts(home) if d["id"] == draft_id), None)


def discard_draft(home: Path, draft_id: str) -> bool:
    if not valid_draft_id(draft_id):
        return False
    path = Path(home) / DRAFTS_DIR / f"{draft_id}.json"
    if not path.is_file():
        return False
    path.unlink()
    return True

"""``fathom demo``: a made-up but lifelike world to try Fathom with.

Brightwater Labs builds autonomous ocean buoys that measure waves, tides and
water quality, and sells the data to ports and coastal agencies. The owner of
this vault runs Platform Engineering there. The demo fills:

- a vault with people, orgs, initiatives, platforms, meetings, concepts, a
  source, an analysis and action items (some overdue, some due today), with
  a backdated git history (eight weeks) so Activity and the progress
  dashboards show work moving;
- the Fathom home with a custom agent, a custom routine, schedules, two
  example MCP servers (turned off), a routine-run log;
- chat threads made offline by a scripted stand-in for the model: answered
  questions, an approval and a question waiting for you, an approved change
  in the audit log, and a daily-brief routine run.

No model, key or network is used. Every date is relative to today, so the
demo always looks current. Nothing existing is overwritten: the vault folder
must be new or empty, and agents, routines and MCP servers that already exist
are left alone.
"""

from __future__ import annotations

import contextlib
import json
import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from fathom.core.config import ensure_home, load_config, set_vault, vault_from_env
from fathom.core.demo_pages import _pages

DEMO_AGENT = "release-scribe"
DEMO_ROUTINE = "friday-wins"
DEMO_ME = "Alex Moreno"  # the owner of the demo vault, Head of Platform Engineering


@dataclass
class DemoResult:
    vault: Path
    pages: int = 0
    commits: int = 0
    threads: list[str] = field(default_factory=list)
    waiting: int = 0
    notes: list[str] = field(default_factory=list)


# -- the scripted stand-in for a model -------------------------------------------------


def _scripted_model(script: list[Any]) -> Any:
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, ChatResult
    from pydantic import Field

    class DemoModel(BaseChatModel):
        """Replays ``script`` in order, then answers "Done."."""

        queue: list[Any] = Field(default_factory=list)

        @property
        def _llm_type(self) -> str:
            return "fathom-demo"

        def bind_tools(self, tools: Any, **kwargs: Any) -> DemoModel:  # type: ignore[override]
            return self

        def _generate(
            self, messages: Any, stop: Any = None, run_manager: Any = None, **kw: Any
        ) -> ChatResult:
            msg = self.queue.pop(0) if self.queue else AIMessage("Done.")
            return ChatResult(generations=[ChatGeneration(message=msg)])

    model = DemoModel()
    model.queue = script
    return model


def _call(name: str, args: dict[str, Any], cid: str) -> Any:
    from langchain_core.messages import AIMessage

    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": cid}])


def _say(text: str) -> Any:
    from langchain_core.messages import AIMessage

    return AIMessage(text)


@contextlib.contextmanager
def _offline_models(script: list[Any]) -> Iterator[None]:
    """Every chat model is the scripted one; search runs without embeddings."""
    from fathom.core import models, usage

    saved = models.MODEL_OVERRIDE
    saved_meter = usage.ENABLED
    model = _scripted_model(script)
    models.MODEL_OVERRIDE = lambda _name: model
    usage.ENABLED = False  # scripted calls cost nothing: never metered or capped
    try:
        yield
    finally:
        models.MODEL_OVERRIDE = saved
        usage.ENABLED = saved_meter


@contextlib.contextmanager
def _git_date(when: datetime) -> Iterator[None]:
    keys = ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE")
    saved = {k: os.environ.get(k) for k in keys}
    stamp = when.astimezone().isoformat(timespec="seconds")
    for k in keys:
        os.environ[k] = stamp
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


# -- the world ---------------------------------------------------------------------------


# -- the Fathom home -------------------------------------------------------------------------


_AGENT_YAML = """name: release-scribe
description: >
  Writes release notes and stakeholder updates from the wiki: what shipped,
  what slipped and why, in plain language for non-engineers. Not for
  meeting notes or action items.
enabled: true
tools: [files, search, actions]
skills: [page-conventions]
mcp_expose: false
"""

_AGENT_PROMPT = """You write short, honest updates for people outside engineering.

- Lead with what changed for customers, then what slipped and the new date.
- Cite every claim with a [[link]] to the page it came from.
- Under 200 words. No jargon: say "login outage", not "SAML IdP signing failure".
- Save drafts under /vault/wiki/analyses/ as update-<date>.md.
"""

_ROUTINE = """---
description: Friday afternoon list of the week's wins, for the team channel
---
Look through this week's meetings, closed action items and status changes in the wiki.
Write five bullets of wins for the team, each with a [[link]] and a name to thank.
Keep it warm and short. Change nothing in the vault.
"""

_MCP_EXAMPLES = {
    "github": {
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-github"],
        "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "${GITHUB_TOKEN}"},
        "disabled": True,
    },
    "tracker": {
        "transport": "streamable_http",
        "url": "https://mcp.tracker.example.com/mcp",
        "headers": {"Authorization": "Bearer ${TRACKER_API_KEY}"},
        "disabled": True,
    },
}


# The tools the demo's tracker server "offered" when it was last tested, and
# the owner's setting for some of them (Settings → MCP servers → tracker).
_TRACKER_TOOLS = [
    ("search_issues", "Search issues with a JQL-like query"),
    ("get_issue", "Read one issue with its comments"),
    ("list_projects", "List the projects you can see"),
    ("add_comment", "Add a comment to an issue"),
    ("create_issue", "Create an issue in a project"),
    ("transition_issue", "Move an issue to another status"),
    ("delete_issue", "Delete an issue"),
]
_TRACKER_SETTINGS = {
    "search_issues": "allow",
    "get_issue": "allow",
    "list_projects": "allow",
    "transition_issue": "ask",
    "delete_issue": "deny",
}


def _demo_tool_settings(home: Path) -> None:
    """Record the tracker's tools and set some, once: one tool is left not
    set and one changed since it was set, to show both states."""
    from fathom.core import mcp_tools

    if mcp_tools.load(home)["servers"].get("tracker"):
        return
    schema = {"type": "object"}
    mcp_tools.record_tools(home, "tracker", [(n, d, schema) for n, d in _TRACKER_TOOLS])
    mcp_tools.set_permissions(home, "tracker", dict(_TRACKER_SETTINGS), by="demo")
    changed = [
        (n, d + ", and close it" if n == "transition_issue" else d, schema)
        for n, d in _TRACKER_TOOLS
    ]
    mcp_tools.record_tools(home, "tracker", changed)


# -- a demo repository (F-026) -------------------------------------------------------

DEMO_REPO = "tidepool"
DEMO_REPO_URL = "https://git.example.com/brightwater/tidepool"

_REPO_FILES: list[tuple[int, str, str, dict[str, str]]] = [
    (
        40,
        "Lena Fischer",
        "TP-101 Kafka to Iceberg ingest, first cut",
        {
            "README.md": (
                "# Tidepool ingest\n\n"
                "Moves buoy readings from the fleet's Kafka topics into the Tidepool\n"
                "lake as Iceberg tables, and serves recent readings to Harbor and Beacon.\n\n"
                "Run it with `python -m tidepool.cli ingest --topic buoy.readings`.\n"
            ),
            "pyproject.toml": (
                "[project]\n"
                'name = "tidepool"\n'
                'description = "Buoy readings from Kafka into Iceberg tables."\n'
                'dependencies = ["confluent-kafka>=2.3", "pyiceberg[s3]>=0.6", '
                '"pydantic>=2", "fastapi", "trino"]\n'
            ),
            "CODEOWNERS": (
                "* @lena-fischer\n"
                "/src/tidepool/store/ @priya-raman @lena-fischer\n"
                "/src/tidepool/api/ @lena-fischer\n"
            ),
            "src/tidepool/__init__.py": (
                '"""Tidepool: the data lake every buoy reading lands in."""\n'
            ),
            "src/tidepool/cli.py": (
                '"""Command line: run an ingest worker or a compaction pass."""\n\n'
                "from tidepool.ingest.consumer import run_consumer\n"
                "from tidepool.store.compaction import compact\n\n\n"
                "def main(argv=None):\n"
                '    """Parse arguments and run ingest or compaction."""\n'
            ),
            "src/tidepool/ingest/__init__.py": '"""Reading buoy messages from Kafka."""\n',
            "src/tidepool/ingest/consumer.py": (
                '"""Consume buoy topics and hand batches to the store."""\n\n'
                "from tidepool.ingest.schema import Reading\n"
                "from tidepool.store.writer import write_batch\n\n\n"
                "class BuoyConsumer:\n"
                '    """One consumer per topic partition, committing offsets after each batch."""\n\n\n'
                "def run_consumer(topic: str, batch_size: int = 5000):\n"
                '    """Consume a topic and write its readings in batches."""\n'
            ),
            "src/tidepool/ingest/schema.py": (
                '"""Reading schemas: firmware 4.0 and 4.2 field names to one model."""\n\n'
                "from pydantic import BaseModel\n\n\n"
                "class Reading(BaseModel):\n"
                '    """One buoy reading: buoy id, time, wave height, tide level, sensors."""\n\n\n'
                "def from_firmware(message: dict) -> Reading:\n"
                '    """Map a raw message to a Reading, whatever the firmware version."""\n'
            ),
            "src/tidepool/store/__init__.py": '"""Writing readings to Iceberg tables."""\n',
            "src/tidepool/store/writer.py": (
                '"""Append readings to the partitioned Iceberg table."""\n\n\n'
                'def write_batch(rows, table: str = "readings.raw"):\n'
                '    """Append rows to the table, partitioned by day and buoy."""\n'
            ),
            "tests/test_schema.py": (
                "from tidepool.ingest.schema import from_firmware\n\n\n"
                "def test_firmware_42_fields():\n    assert from_firmware\n"
            ),
            "docs/adr/0001-iceberg-tables.md": (
                "# ADR-0001: Iceberg tables for readings\n\n"
                "- **Status:** Accepted\n\n"
                "Readings are stored as Iceberg tables on object storage, partitioned by day.\n"
            ),
        },
    ),
    (
        24,
        "Priya Raman",
        "TP-118 compaction job for small files",
        {
            "src/tidepool/store/compaction.py": (
                '"""Compact small Iceberg data files; the object count doubled at 1 Hz."""\n\n'
                "from tidepool.store.writer import write_batch\n\n\n"
                "def compact(table: str, target_mb: int = 256):\n"
                '    """Rewrite small files of a table into files of about target_mb."""\n\n\n'
                "def plan(table: str):\n"
                '    """List the partitions worth compacting, largest gain first."""\n'
            ),
        },
    ),
    (
        18,
        "Priya Raman",
        "TP-118 compaction skips partitions still being written",
        {
            "src/tidepool/store/compaction.py": (
                '"""Compact small Iceberg data files; the object count doubled at 1 Hz."""\n\n'
                "from tidepool.store.writer import write_batch\n\n\n"
                "def compact(table: str, target_mb: int = 256):\n"
                '    """Rewrite small files of a table into files of about target_mb."""\n\n\n'
                "def plan(table: str, skip_open: bool = True):\n"
                '    """List the partitions worth compacting, largest gain first; skip open ones."""\n'
            ),
            "src/tidepool/store/writer.py": (
                '"""Append readings to the partitioned Iceberg table."""\n\n\n'
                'def write_batch(rows, table: str = "readings.raw"):\n'
                '    """Append rows to the table, partitioned by day and buoy."""\n\n\n'
                "def open_partitions(table: str):\n"
                '    """Partitions a writer still appends to (today, per buoy)."""\n'
            ),
        },
    ),
    (
        12,
        "Lena Fischer",
        "TP-124 readings API for Harbor and Beacon",
        {
            "src/tidepool/api/__init__.py": '"""HTTP API over recent readings."""\n',
            "src/tidepool/api/routes.py": (
                '"""Recent readings and buoy health, read through Trino."""\n\n'
                "from fastapi import APIRouter\n\n"
                "from tidepool.ingest.schema import Reading\n\n"
                "router = APIRouter()\n\n\n"
                "def recent_readings(buoy_id: str, minutes: int = 60):\n"
                '    """The readings of one buoy in the last minutes."""\n\n\n'
                "def buoy_health():\n"
                '    """Per-buoy freshness: minutes since the last reading."""\n'
            ),
            "api/openapi.yaml": (
                "openapi: 3.0.0\n"
                'info: {title: Tidepool readings, version: "1.0"}\n'
                "paths:\n"
                "  /buoys/{buoy_id}/readings:\n"
                "    get: {summary: Recent readings of one buoy}\n"
                "  /buoys/health:\n"
                "    get: {summary: Minutes since each buoy's last reading}\n"
            ),
        },
    ),
    (
        8,
        "Lena Fischer",
        "Raise the consumer batch size after the load test",
        {
            "src/tidepool/ingest/consumer.py": (
                '"""Consume buoy topics and hand batches to the store."""\n\n'
                "from tidepool.ingest.schema import Reading\n"
                "from tidepool.store.writer import write_batch\n\n\n"
                "class BuoyConsumer:\n"
                '    """One consumer per topic partition, committing offsets after each batch."""\n\n\n'
                "def run_consumer(topic: str, batch_size: int = 20000):\n"
                '    """Consume a topic and write its readings in batches."""\n'
            ),
        },
    ),
    (
        5,
        "Priya Raman",
        "TP-131 cold-storage tiering after 90 days",
        {
            "src/tidepool/store/tiering.py": (
                '"""Move raw readings older than 90 days to cold storage."""\n\n\n'
                'def tier(table: str = "readings.raw", days: int = 90):\n'
                '    """Move partitions older than the given days to the cold storage class."""\n'
            ),
            "docs/adr/0002-cold-storage.md": (
                "# ADR-0002: Cold storage after 90 days\n\n"
                "- **Status:** Accepted\n\n"
                "Decided in the Kelp cost review: raw readings older than 90 days "
                "move to cold storage.\n"
            ),
        },
    ),
]


def _demo_code(home: Path, v: Any, today: date, result: DemoResult) -> None:
    """A small repository for Tidepool in ``<home>/demo-repos/``, bound and read."""
    import subprocess

    from fathom.core import code

    repo = home / "demo-repos" / DEMO_REPO
    if DEMO_REPO in load_config(home).code.repos:
        result.notes.append(f"code repository {DEMO_REPO} already bound; left as is")
        return
    if repo.exists() and any(repo.iterdir()):
        result.notes.append(f"{repo} already exists; demo repository not bound")
        return
    repo.mkdir(parents=True, exist_ok=True)

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    for days_ago, author, message, files in _REPO_FILES:
        for rel, text in files.items():
            path = repo / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        git("add", "-A")
        email = author.lower().replace(" ", ".") + "@brightwater.example"
        when = datetime.combine(today - timedelta(days=days_ago), time(15, 30))
        with _git_date(when.astimezone()):
            git("-c", f"user.name={author}", "-c", f"user.email={email}",
                "commit", "-q", "-m", message)  # fmt: skip
    code.bind_repo(home, DEMO_REPO, repo, platform="tidepool", url=DEMO_REPO_URL)
    repos = load_config(home).code.repos
    with _git_date(datetime.combine(today, time(7, 45)).astimezone()):
        code.sync_repo(
            home,
            v,
            DEMO_REPO,
            repos[DEMO_REPO],
            all_repos=repos,
            mask=code.masker(home),
            today=today,
        )


def _seed_home(home: Path, today: date, result: DemoResult) -> None:
    from fathom.core import settings as st
    from fathom.core.evals import DEMO_SET, EVALS_FILE
    from fathom.core.routines import discover_routines

    evals = home / EVALS_FILE
    if evals.exists():
        result.notes.append(f"{EVALS_FILE} already exists; left as is")
    else:
        evals.write_text(DEMO_SET.read_text(encoding="utf-8"), encoding="utf-8")

    user_dir = st.user_agents_dir(home, create=True)
    assert user_dir is not None
    agent = user_dir / DEMO_AGENT
    if agent.exists():
        result.notes.append(f"agent {DEMO_AGENT} already exists; left as is")
    else:
        agent.mkdir(parents=True)
        (agent / "agent.yaml").write_text(_AGENT_YAML, encoding="utf-8")
        (agent / "prompt.md").write_text(_AGENT_PROMPT, encoding="utf-8")

    if DEMO_ROUTINE in discover_routines(home):
        result.notes.append(f"routine {DEMO_ROUTINE} already exists; left as is")
    else:
        st.save_routine(
            home,
            DEMO_ROUTINE,
            {
                "prompt": _ROUTINE.split("---\n", 2)[2],
                "description": "Friday afternoon list of the week's wins, for the team channel",
                "schedule": "0 16 * * 5",
            },
            create=True,
        )
    cfg = load_config(home)
    if "daily-brief" not in cfg.routines:
        st.save_routine(home, "daily-brief", {"schedule": "0 7 * * 1-5"})

    existing = set(st.mcp_server_names(home))
    for name, server in _MCP_EXAMPLES.items():
        if name in existing:
            result.notes.append(f"MCP server {name} already exists; left as is")
            continue
        st.save_mcp_server(home, name, server, create=True)
    _demo_tool_settings(home)

    # Today's calendar for the Today screen (made up: the demo has no calendar).
    from fathom.core.agenda import Event, load_agenda, save_agenda

    if load_agenda(home, today) is None:
        save_agenda(
            home,
            today,
            [
                Event(
                    "demo-kittiwake-sync",
                    "Kittiwake firmware sync",
                    "09:30",
                    "10:00",
                    ["Lena Fischer", "Tomás Reyes"],
                ),
                Event(
                    "demo-kelp-invoice",
                    "Kelp invoice check-in",
                    "11:00",
                    "11:30",
                    ["Ravi Menon"],
                    location="Room Harbour",
                ),
                Event(
                    "demo-atlas-dual-run",
                    "Atlas dual-run planning",
                    "14:00",
                    "15:00",
                    ["Priya Raman", "Lena Fischer", "Marta Oliveira"],
                    join_url="https://meet.example.com/meet/atlas-dual-run",
                ),
                Event(
                    "demo-arch-guild",
                    "Architecture guild",
                    "15:00",
                    "16:00",
                    ["Lena Fischer", "Priya Raman", "Sam Okafor"],
                    join_url="https://meet.example.com/meet/arch-guild",
                ),
                Event(
                    "demo-cirrus-call",
                    "Cirrus Cloud commitment call",
                    "16:30",
                    "17:00",
                    ["Jonas Berg", "Ravi Menon"],
                    join_url="https://meet.example.com/meet/cirrus",
                ),
            ],
            source="demo",
        )

    # A reply the inbox agent drafted, for Waiting for you → Replies to review.
    from fathom.core import drafts

    if not drafts.all_drafts(home):
        drafts.create(
            home,
            channel="mail",
            to=["ravi.menon@kelp.example.com"],
            subject="Re: Kelp invoice for November",
            body=(
                "Hi Ravi,\n\nThanks for sending the November invoice. The storage "
                "line is higher than the quote we agreed; could you check it "
                "against the September order before our call at 11:00?\n\n"
                "Best,\nAlex"
            ),
            in_reply_to="demo-msg-kelp-invoice",
            about="Ravi Menon sent the November invoice",
        )

    # Four approvals of the same tracker tool, never rejected: Waiting for
    # you suggests letting it run without asking.
    audit = home / "audit.jsonl"
    if not audit.exists():
        with audit.open("a", encoding="utf-8") as fh:
            for n in (11, 8, 4, 1):
                at = datetime.combine(
                    today - timedelta(days=n), time(10, 4)
                ).astimezone()
                fh.write(
                    json.dumps(
                        {
                            "ts": at.isoformat(),
                            "agent": "orchestrator",
                            "source": "mcp:tracker",
                            "tool": "add_comment",
                            "args": {
                                "issue": f"ATL-{40 + n}",
                                "body": "Linked the meeting notes.",
                            },
                            "decision": "approved",
                            "rule": None,
                            "approver": "owner",
                        }
                    )
                    + "\n"
                )
        audit.chmod(0o600)

    # A fortnight of routine runs for Activity and the Schedules screen.
    lines = []
    for n in range(13, 0, -1):
        day = today - timedelta(days=n)
        if day.weekday() < 5:
            at = datetime.combine(day, time(7, 0, 12)).astimezone()
            outcome = "error" if n == 9 else "done"
            lines.append(
                {
                    "at": at.isoformat(timespec="seconds"),
                    "routine": "daily-brief",
                    "outcome": outcome,
                    "thread": f"routine-daily-brief-{day.isoformat()}",
                    "commit": None,
                }
            )
        if day.weekday() == 4:
            at = datetime.combine(day, time(16, 0, 3)).astimezone()
            lines.append(
                {
                    "at": at.isoformat(timespec="seconds"),
                    "routine": "weekly-review",
                    "outcome": "done",
                    "thread": f"routine-weekly-review-{day.isoformat()}",
                    "commit": None,
                }
            )
    log = home / "routines.log"
    if log.exists() and log.stat().st_size > 0:
        return  # a real history: never mix made-up runs into it
    with log.open("a", encoding="utf-8") as fh:
        for line in lines:
            fh.write(json.dumps(line) + "\n")


# -- conversations ----------------------------------------------------------------------------


def _conversations(home: Path, today: date, result: DemoResult) -> None:
    from fathom.core.routines import discover_routines, run_routine
    from fathom.core.scheduler import _log_line
    from fathom.core.session import FathomSession

    def d(n: int) -> str:
        return (today + timedelta(days=n)).isoformat()

    atlas_answer = f"""**Project Atlas is amber, holding steady.** ([[atlas]])

- ✅ Wave pipelines are live in [[tidepool]] with no data loss.
- ⏳ The tide-gauge cutover slipped two weeks: firmware 4.2 renamed fields and the schema still isn't signed off. That sign-off was due {d(-2)} and is **overdue** (owner [[Lena Fischer]]).
- 💶 Each week on-prem costs about €4.5k, so [[Ravi Menon]] is updating the forecast ([[{d(-6)}-atlas-steering]]).

**Next:** 7-day dual-run starting {d(2)} ([[Priya Raman]]), cutover around {d(9)}.

**Watch:** Lena's leave in January leaves one schema reviewer. Want me to draft a note to [[Marta Oliveira]] proposing a backup reviewer?"""

    kelp_answer = f"""Talk to these three, in this order:

1. **[[Ravi Menon]]**: owns the cloud budget line and wants every saving tied to an invoice line. Your reconciled Q4 invoice is due to him **today** ([[kelp]]).
2. **[[Lena Fischer]]**: knows where the storage growth comes from (1 Hz sampling, small Iceberg files); she estimated compaction cuts 15% ([[{d(-4)}-kelp-cost-review]]).
3. **[[Jonas Berg]]** at [[cirrus-cloud]]: has the 18% committed-use offer, but [[object-storage-options]] suggests tiering first and a 1-year commitment instead of 3.

The open question nobody could answer: do analysts query readings older than 90 days? Worth asking Priya before tiering."""

    brief = f"""## Daily brief, {today.strftime("%A %d %B")}

**Calendar** (made up for the demo)
- 09:30 Kittiwake firmware sync · [[Lena Fischer]], [[Tomás Reyes]] (notes taken, waiting to be written up)
- 11:00 Kelp invoice check-in · [[Ravi Menon]]: bring the reconciled Q4 invoice
- 14:00 Atlas dual-run planning · [[Priya Raman]], [[Lena Fischer]], [[Marta Oliveira]]
- 16:30 Cirrus Cloud commitment call · [[Jonas Berg]], [[Ravi Menon]]

**Overdue**
- Sign off firmware 4.2 schema · [[Lena Fischer]] · due {d(-2)} · ^a-at02
- Iceberg compaction job · [[Priya Raman]] · due {d(-1)} · ^a-kp03
- Rotation runbook for Anchor certificates · [[Sam Okafor]] · due {d(-1)} · ^a-cp01
- Send the incident summary to Ingrid · [[Tomás Reyes]] · due {d(-1)} · ^a-mt04

**Due today**
- Send Ravi the reconciled Q4 invoice · you · ^a-kp01

**Attention.** One approval and one question are waiting for you."""

    script = [
        # 1. a question answered from the wiki
        _call("read_file", {"file_path": "/vault/wiki/initiatives/atlas.md"}, "demo-1"),
        _say(atlas_answer),
        # 2. a plain answer
        _say(kelp_answer),
        # 3. an approved delete (lands in the audit log)
        _call(
            "delete",
            {"file_path": "/vault/wiki/analyses/harbor-kickoff-draft.md"},
            "demo-3",
        ),
        _say(
            "Deleted the old Harbor kickoff draft; everything in it is on the [[harbor]] page."
        ),
        # 4. an approval waiting for you
        _call(
            "write_file",
            {
                "file_path": "/vault/AGENTS.md",
                "content": "# Vault rules\n\nEvery new sensor type needs a [[data-contracts]] page before its first pipeline.\n",
            },
            "demo-4",
        ),
        # 5. a question waiting for you
        _call(
            "ask_user",
            {
                "questions": [
                    "Should Friday's steering update mention the Atlas slip to the whole group, or keep it to Marta?",
                    "Who should be the backup schema reviewer while Lena is on leave: Priya or Aiko?",
                ]
            },
            "demo-5",
        ),
        # 6. the daily brief routine
        _say(brief),
    ]

    with _offline_models(script), FathomSession(home) as s:

        def chat(tid: str, text: str) -> Any:
            r = s.send(tid, text)
            result.threads.append(tid)
            return r

        chat("demo-atlas-status", "What's the status of Project Atlas?")
        chat(
            "demo-kelp-who",
            "Who should I talk to about the Tidepool cost overrun?",
        )
        r = chat(
            "demo-tidy-drafts",
            "Can you delete the old Harbor kickoff draft? It's superseded.",
        )
        if r.interrupt is not None:
            s.resume(
                "demo-tidy-drafts", {"type": "approve", "comment": "Yes, it's stale."}
            )
        r = chat(
            "demo-agents-rule",
            "Add a rule to the vault's AGENTS.md: new sensor types need a data contract page first.",
        )
        result.waiting += r.interrupt is not None
        r = chat(
            "demo-steering-note",
            "Draft my update for Friday's Atlas steering.",
        )
        result.waiting += r.interrupt is not None

        routine = discover_routines(home).get("daily-brief")
        if routine is not None:
            r = run_routine(s, routine, today)
            thread = f"routine-daily-brief-{today.isoformat()}"
            result.threads.append(thread)
            _log_line(home, "daily-brief", "done", thread, r.commit)


# -- entry point ---------------------------------------------------------------------------


def _demo_files(v: Any, today: date, result: DemoResult) -> None:
    """Two received files kept with initiatives and platforms (F-020)."""
    import io

    from docx import Document

    from fathom.core.attachments import attach
    from fathom.core.derived import refresh_derived

    quote = (
        b"Item,Monthly (EUR),Notes\n"
        b"Object storage (cool tier for raw buoy readings),18900,-37% vs today\n"
        b"Lifecycle rules setup,2400,one-off\n"
        b"Egress (unchanged),7900,\n"
        b"Total,26800,\n"
    )
    doc = Document()
    doc.add_heading("Tide-gauge dual-run checklist", 1)
    for line in (
        "Run the on-prem and Tidepool ingest side by side for 7 days.",
        "Compare reading counts per gauge every morning; a gap over 0.5% stops the run.",
        "Sign-off: Priya Raman (Tidepool) and Lena Fischer (data contracts).",
    ):
        doc.add_paragraph(line, style="List Bullet")
    buf = io.BytesIO()
    doc.save(buf)
    files = [
        (4, "Cirrus storage quote.csv", quote, ["kelp"], [], "Ravi Menon",
         "Cirrus quote for moving raw readings to the cool tier"),
        (2, "Tide-gauge dual-run checklist.docx", buf.getvalue(), ["atlas"],
         ["tidepool"], "Priya Raman", "The checklist for the 7-day dual-run"),
    ]  # fmt: skip
    for ago, name, data, inits, plats, sender, note in files:
        when = today - timedelta(days=ago)
        attach(
            v, data, name, initiatives=inits, platforms=plats, sender=sender,
            note=note, received=when, source="email", commit=False,
            now=datetime.combine(when, time(10, 5)),
        )  # fmt: skip
        result.pages += 1
        refresh_derived(v, v.changed_paths(), today)
        with _git_date(datetime.combine(when, time(10, 5)).astimezone()):
            if v.commit(f"fathom: attached {name} to {', '.join(inits + plats)}"):
                result.commits += 1


def _demo_worklog(v: Any, today: date, result: DemoResult) -> None:
    """A week of worklog lines, typed as the owner would (F-021)."""
    from fathom.core.worklog import add_entry

    lines = [
        (4, time(9, 30), "Went through the cool-tier quote with Ravi in the scope of the initiative Kelp for 45m"),
        (3, time(11, 0), "Checked the dual-run plan with Priya of the project Tidepool for 1h"),
        (3, time(16, 0), "Reviewed the certificate incident actions with Sam of the project Anchor (30m)"),
        (2, time(10, 30), "I have been checking the data contracts topic with Lena in the scope of the initiative Atlas"),
        (1, time(14, 0), "Prepared the steering update for the initiative Atlas for 1h30"),
        (2, time(15, 0), "Talked ADRs with Lena in the guild Architecture guild for 30m"),
        (0, time(9, 15), "Synced with Priya and Lena on the Tidepool cutover for 20m"),
    ]  # fmt: skip
    for ago, at, text in lines:
        now = datetime.combine(today - timedelta(days=ago), at)
        with _git_date(now.astimezone()):
            if add_entry(v, text, now=now, source="demo").commit:
                result.commits += 1


def seed_demo(home: Path, vault: Path, today: date | None = None) -> DemoResult:
    """Create the demo vault at ``vault`` and point the Fathom home ``home`` at it."""
    from fathom.core.derived import refresh_derived
    from fathom.core.vault import Vault

    today = today or date.today()
    home = ensure_home(Path(home).expanduser())
    vault = Path(vault).expanduser().resolve()
    if vault.exists() and (not vault.is_dir() or any(vault.iterdir())):
        raise FileExistsError(
            f"{vault} already exists and is not empty; pick a new folder with --vault"
        )
    env_vault = vault_from_env()
    if env_vault is not None and env_vault.resolve() != vault:
        # Checked before config.yaml changes: it would point at a vault that
        # FATHOM_VAULT hides, and that this run never creates.
        raise ValueError(
            f"FATHOM_VAULT is set to {env_vault}; unset it (or set it to "
            f"{vault}) to use the demo vault"
        )
    set_vault(home, vault)
    if not load_config(home).me:  # also fails early on a broken config.yaml
        from fathom.core.settings import edit_config

        # The demo's owner heads Platform Engineering: "waiting on others"
        # is everyone else's open to-dos.
        edit_config(home, lambda data: data.__setitem__("me", [DEMO_ME]))
    result = DemoResult(vault=vault)
    v = Vault(vault)
    first = datetime.combine(today - timedelta(days=57), time(9, 0)).astimezone()
    with _git_date(first):
        v.init()
    for i, (days_ago, message, files) in enumerate(_pages(today)):
        for rel, text in files.items():
            path = vault / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            result.pages += rel.startswith("wiki/")
        when = datetime.combine(
            today - timedelta(days=days_ago), time(9 + (i * 3) % 8, 17)
        )
        refresh_derived(v, v.changed_paths(), today)
        with _git_date(when.astimezone()):
            if v.commit(message):
                result.commits += 1

    _demo_files(v, today, result)
    _demo_worklog(v, today, result)
    for cap in (vault / "raw" / "meetings").glob("*.capture.md"):
        cap.chmod(0o444)  # sealed captures are read-only, as Capture.seal leaves them
    _seed_home(home, today, result)
    _demo_code(home, v, today, result)
    _conversations(home, today, result)
    return result

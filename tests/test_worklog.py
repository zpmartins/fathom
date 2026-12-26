"""The worklog (core/worklog.py, F-021): written lines and names, activity
entries, filters; web, quick capture, CLI, MCP and the session's turn notes."""

# ruff: noqa: F811
from __future__ import annotations

import json
import os
import subprocess
from datetime import UTC, date, datetime, timedelta

import anyio
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from mcp import Client
from mcp.types import Implementation
from test_mcp_agents import fathom_env  # noqa: F401
from typer.testing import CliRunner

from fathom.core import worklog as wl
from fathom.core.config import load_config
from fathom.core.quick_capture import add_capture
from fathom.core.vault import Vault

FRI = datetime(2026, 12, 11, 15, 20)  # a Friday


def page(vault, folder, stem, title, aliases=(), extra=""):
    p = vault / "wiki" / folder / f"{stem}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    al = f"aliases: [{', '.join(aliases)}]\n" if aliases else ""
    p.write_text(f"---\ntitle: {title}\n{al}{extra}---\n# {title}\n", encoding="utf-8")


def subjects(vault) -> list[str]:
    out = subprocess.run(
        ["git", "log", "--format=%s"],
        cwd=vault,
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.splitlines()


@pytest.fixture
def pages(fathom_env):
    v = fathom_env.vault
    page(v, "people", "ana-silva", "Ana Silva", ["Aninhas"])
    page(v, "people", "ravi-menon", "Ravi Menon")
    page(v, "people", "rui-costa", "Rui Costa")
    page(v, "people", "rui-alves", "Rui Alves")
    page(v, "initiatives", "atlas", "Atlas")
    page(v, "platforms", "atlas-platform", "Atlas")
    page(v, "platforms", "billing", "billing")
    page(v, "platforms", "data", "Data Lake", ["data"])
    subprocess.run(["git", "add", "-A"], cwd=v, check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "pages"],
        cwd=v,
        check=True,
    )
    return wl.Pages(Vault(v))


# -- reading a typed line ------------------------------------------------------------


@pytest.mark.parametrize(
    "typed,text,linked,unknown",
    [
        (
            "I have been checking this topic with Ana",
            "I have been checking this topic with [[Ana Silva|Ana]]",
            ["ana-silva"],
            [],
        ),
        (
            "with Ravi of the project billing",
            "With [[Ravi Menon|Ravi]] of the project [[billing]]",
            ["ravi-menon", "billing"],
            [],
        ),
        (
            "with Ana in the scope of the initiative Atlas",
            "With [[Ana Silva|Ana]] in the scope of the initiative [[atlas|Atlas]]",
            ["ana-silva", "atlas"],
            [],
        ),
        # the same name, the other kind: the word before it decides
        (
            "with Ana of the project Atlas",
            "With [[Ana Silva|Ana]] of the project [[atlas-platform|Atlas]]",
            ["ana-silva", "atlas-platform"],
            [],
        ),
        (
            "Lunch with Aninhas and Ravi Menon",
            "Lunch with [[Ana Silva|Aninhas]] and [[Ravi Menon]]",
            ["ana-silva", "ravi-menon"],
            [],
        ),
        # a first name two people share is not guessed
        ("Call with Rui", "Call with Rui", [], [{"kind": "person", "name": "Rui"}]),
        (
            "Reviewed the plan with João Costa of the project Zephyr",
            "Reviewed the plan with João Costa of the project Zephyr",
            [],
            [
                {"kind": "person", "name": "João Costa"},
                {"kind": "platform", "name": "Zephyr"},
            ],
        ),
        # ordinary words are not names
        (
            "Cleaned up the data and the billing run",
            "Cleaned up the data and the billing run",
            [],
            [],
        ),
        ("Checked the platform data", "Checked the platform [[data]]", ["data"], []),
        ("with the team about the budget", "With the team about the budget", [], []),
        (
            "Wrote the project plan with the team",
            "Wrote the project plan with the team",
            [],
            [],
        ),
        (
            "Met Ana at the meeting in Lisbon",
            "Met [[Ana Silva|Ana]] at the meeting in Lisbon",
            ["ana-silva"],
            [],
        ),
        (
            "iOS release with Ana",
            "iOS release with [[Ana Silva|Ana]]",
            ["ana-silva"],
            [],
        ),
        (
            "talked to [[Ana Silva]] about atlas",
            "Talked to [[Ana Silva]] about atlas",
            ["ana-silva"],
            [],
        ),
        (
            '@"Ravi Menon" and @Ana',
            "[[Ravi Menon]] and [[Ana Silva|Ana]]",
            ["ravi-menon", "ana-silva"],
            [],
        ),
    ],
)
def test_names_become_links(pages, typed, text, linked, unknown):
    d = wl.parse_entry(typed, pages, FRI)
    assert d.text == text
    assert [p.stem for p in d.pages] == linked
    assert d.unknown == unknown


@pytest.mark.parametrize(
    "typed,day,time,minutes,text",
    [
        ("Budget review for 45m", "2026-12-11", "15:20", 45, "Budget review"),
        ("Budget review (1h30)", "2026-12-11", "15:20", 90, "Budget review"),
        ("Budget review for 2 hours", "2026-12-11", "15:20", 120, "Budget review"),
        ("Budget review for 1.5h", "2026-12-11", "15:20", 90, "Budget review"),
        (
            "yesterday budget review at 10:30",
            "2026-12-10",
            "10:30",
            None,
            "Budget review",
        ),
        ("budget review on monday", "2026-12-07", None, None, "Budget review"),
        ("budget review on friday", "2026-12-11", "15:20", None, "Budget review"),
        ("budget review last friday", "2026-12-04", None, None, "Budget review"),
        ("budget review last Tue", "2026-12-08", None, None, "Budget review"),
        ("2026-12-01 budget review", "2026-12-01", None, None, "Budget review"),
        ("09:05 budget review", "2026-12-11", "09:05", None, "Budget review"),
        ("Call at 10.30.", "2026-12-11", "10:30", None, "Call."),
        ("1h30 on the budget", "2026-12-11", "15:20", None, "1h30 on the budget"),
        # words that only look like it stay
        (
            "Waited for the 4.2 release",
            "2026-12-11",
            "15:20",
            None,
            "Waited for the 4.2 release",
        ),
        (
            "Checked yesterday's numbers",
            "2026-12-11",
            "15:20",
            None,
            "Checked yesterday's numbers",
        ),
        ("Plan for 30 people", "2026-12-11", "15:20", None, "Plan for 30 people"),
        (
            "Marker ^w-abcd and ⏱ sign",
            "2026-12-11",
            "15:20",
            None,
            "Marker ^ w-abcd and sign",
        ),
    ],
)
def test_day_time_and_time_spent(pages, typed, day, time, minutes, text):
    d = wl.parse_entry(typed, pages, FRI)
    assert (d.day.isoformat(), d.time, d.minutes, d.text) == (day, time, minutes, text)


def test_no_future_and_no_empty_lines(pages):
    with pytest.raises(ValueError, match="future"):
        wl.parse_entry("plan 2026-12-20", pages, FRI)
    with pytest.raises(ValueError, match="nothing"):
        wl.parse_entry("   ", pages, FRI)


# -- written entries -----------------------------------------------------------------


def test_add_entry_writes_the_day_page_in_time_order_and_commits(fathom_env, pages):
    v = Vault(fathom_env.vault)
    first = wl.add_entry(v, "Checked the project billing with Ana for 45m", now=FRI)
    early = wl.add_entry(v, "at 09:00 standup with Ravi", now=FRI)
    late = wl.add_entry(v, "yesterday sorted the Atlas plan", now=FRI)
    text = (fathom_env.vault / "wiki/worklog/2026-12-11.md").read_text()
    assert "type: worklog" in text
    lines = [ln for ln in text.splitlines() if ln.startswith("- ")]
    assert lines == [
        f"- 09:00 Standup with [[Ravi Menon|Ravi]] ^w-{early.id}",
        f"- 15:20 Checked the project [[billing]] with [[Ana Silva|Ana]] ⏱ 45m ^w-{first.id}",
    ]
    assert late.path == "wiki/worklog/2026-12-10.md"
    assert subjects(fathom_env.vault)[0] == "worklog: Sorted the Atlas plan (web)"
    assert subjects(fathom_env.vault)[2].startswith(
        "worklog: Checked the project billing"
    )
    # the derived graph sees the links
    graph = json.loads((fathom_env.vault / "graph/graph.json").read_text())
    assert any(
        e.get("source", "").endswith("2026-12-11") or "2026-12-11" in str(e)
        for e in graph.get("links", graph.get("edges", []))
    )

    entries = wl.written_entries(v, wl.Pages(v), date(2026, 12, 10), date(2026, 12, 11))
    assert [(e.at.isoformat(), e.minutes, e.timed) for e in entries] == [
        ("2026-12-10T23:59:59", None, False),
        ("2026-12-11T09:00:00", None, True),
        ("2026-12-11T15:20:00", 45, True),
    ]
    assert [p.stem for p in entries[2].pages] == ["billing", "ana-silva"]

    wl.remove_entry(v, date(2026, 12, 11), early.id)
    assert early.id not in (fathom_env.vault / "wiki/worklog/2026-12-11.md").read_text()
    with pytest.raises(KeyError):
        wl.remove_entry(v, date(2026, 12, 11), early.id)
    with pytest.raises(ValueError):
        wl.remove_entry(v, date(2026, 12, 11), "../x")


def test_hand_written_lines_are_read_too(fathom_env, pages):
    v = Vault(fathom_env.vault)
    p = fathom_env.vault / "wiki/worklog/2026-12-09.md"
    p.parent.mkdir(parents=True)
    p.write_text(
        "---\ntype: worklog\n---\n# x\n\n- Wrote the spec with [[Ana Silva]] ⏱ 1h\n"
        "- 7:05 early call\n- \n",
        encoding="utf-8",
    )
    entries = wl.written_entries(v, wl.Pages(v), date(2026, 12, 9), date(2026, 12, 9))
    assert [(e.text, e.minutes, e.timed) for e in entries] == [
        ("Wrote the spec with [[Ana Silva]]", 60, False),
        ("early call", None, True),
    ]


def test_the_owners_own_edits_keep_their_commit(fathom_env, pages):
    (fathom_env.vault / "wiki/people/ana-silva.md").write_text(
        "---\ntitle: Ana Silva\n---\nedited\n"
    )
    wl.add_entry(Vault(fathom_env.vault), "with Ana", now=FRI)
    assert subjects(fathom_env.vault)[:2] == ["worklog: With Ana (web)", "owner edits"]


# -- activity entries ----------------------------------------------------------------


def commit(vault, message, files, when):
    for rel, text in files.items():
        p = vault / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    env = {
        **os.environ,
        "GIT_AUTHOR_DATE": when.isoformat(),
        "GIT_COMMITTER_DATE": when.isoformat(),
    }
    subprocess.run(["git", "add", "-A"], cwd=vault, check=True, env=env)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", message],
        cwd=vault,
        check=True,
        env=env,
    )
    return subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=vault,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def test_activity_entries_from_commits_turns_and_approvals(fathom_env, pages):
    v, home = fathom_env.vault, fathom_env.home
    at = lambda h, m=0: datetime(2026, 12, 10, h, m).astimezone()
    commit(
        v,
        "owner edits",
        {"wiki/people/ana-silva.md": "---\ntitle: Ana Silva\n---\nnew\n"},
        at(9),
    )
    commit(
        v,
        "fathom: meeting capture Atlas sync",
        {
            "raw/meetings/2026-12-10-atlas.capture.md": "---\ntype: capture\nattendees: [Ravi Menon]\n---\n"
        },
        at(10),
    )
    commit(
        v,
        "fathom: captured to-do (web): Send Ravi the budget",
        {"wiki/inbox.md": "x\n"},
        at(10, 30),
    )
    commit(
        v,
        "fathom: attached quote.csv to atlas",
        {
            "wiki/sources/quote.md": "---\ntype: source\nkind: file\ninitiatives: ['[[atlas]]']\n"
            "people: ['[[Ravi Menon]]']\n---\n"
        },
        at(11),
    )
    sha = commit(
        v,
        "fathom: What is new on Atlas? (paused)",
        {
            "wiki/meetings/2026-12-10-atlas.md": "---\ntype: meeting\nattendees: ['[[Ana Silva]]']\n"
            "initiatives: ['[[atlas]]']\n---\n"
        },
        at(12),
    )
    resumed = commit(
        v, "fathom: What is new on Atlas?", {"wiki/concepts/new.md": "x\n"}, at(12, 5)
    )
    commit(
        v,
        "fathom: Old request from before the turn notes",
        {"wiki/concepts/old.md": "x\n"},
        at(13),
    )
    commit(v, "worklog: hidden", {"wiki/worklog/2026-12-10.md": "x\n"}, at(14))
    routine = commit(v, "fathom: Routine prompt", {"wiki/concepts/r.md": "x\n"}, at(15))

    def ts(d: datetime) -> str:
        return d.astimezone(UTC).isoformat()

    turns = [
        {
            "ts": ts(at(12)),
            "thread": "t1",
            "request": "What is new on Atlas?",
            "outcome": "waiting",
            "commit": sha[:7],
        },
        {
            "ts": ts(at(12, 5)),
            "thread": "t1",
            "request": "What is new on Atlas?",
            "outcome": "done",
            "commit": resumed,
            "resumed": True,
        },
        {
            "ts": ts(at(15)),
            "thread": "routine-daily-brief-2026-12-10",
            "request": "Routine prompt",
            "outcome": "done",
            "commit": routine,
        },
        {
            "ts": ts(at(16)),
            "thread": "t2",
            "request": "Who is Ravi?",
            "outcome": "done",
            "commit": None,
        },
    ]
    (home / "turns.jsonl").write_text(
        "\n".join(json.dumps(t) for t in turns) + "\nnot json\n"
    )
    audit = [
        {"ts": ts(at(12, 3)), "agent": "orchestrator", "source": "mcp:mail", "tool": "send_mail",
         "args": {"to": "ravi@x", "subject": "Atlas budget"}, "decision": "approved", "approver": "owner"},
        {"ts": ts(at(12, 4)), "agent": "orchestrator", "source": "core", "tool": "read_file",
         "args": {}, "decision": "allow", "approver": "policy"},
    ]  # fmt: skip
    (home / "audit.jsonl").write_text("\n".join(json.dumps(a) for a in audit) + "\n")

    p = wl.Pages(Vault(v))
    entries = wl.worklog(
        Vault(v), home, date(2026, 12, 10), date(2026, 12, 10), pages=p
    )
    got = [
        (
            e.at.strftime("%H:%M"),
            e.kind,
            wl._LINK_RE.sub(lambda x: x["a"] or x["t"], e.text),
        )
        for e in entries
    ]
    assert got == [
        ("09:00", "edit", "Edited Ana Silva"),
        ("10:00", "meeting", "Meeting: Atlas sync"),
        ("10:30", "capture", "Captured a to-do: Send Ravi the budget"),
        ("11:00", "file", "Received quote.csv for Atlas from Ravi Menon"),
        (
            "12:00",
            "chat",
            "Asked Fathom: What is new on Atlas? · changed 2026-12-10-atlas, new",
        ),
        ("12:03", "approval", "Approved send_mail (mcp:mail): Atlas budget"),
        (
            "13:00",
            "chat",
            "Asked Fathom: Old request from before the turn notes · changed old",
        ),
        ("16:00", "chat", "Asked Fathom: Who is Ravi?"),
    ]
    by_time = {e.at.strftime("%H:%M"): e for e in entries}
    assert by_time["10:00"].about("person") == ["ravi-menon"]
    assert by_time["11:00"].about("initiative") == ["atlas"]
    assert by_time["12:00"].about("initiative") == ["atlas"]
    assert by_time["12:00"].about("person") == ["ana-silva"]
    assert by_time["12:00"].thread == "t1"

    # filters
    only = wl.worklog(
        Vault(v),
        home,
        date(2026, 12, 10),
        date(2026, 12, 10),
        wl.Filter(initiative="atlas"),
    )
    assert [e.at.strftime("%H:%M") for e in only] == [
        "10:00",
        "11:00",
        "12:00",
        "12:03",
    ]
    only = wl.worklog(
        Vault(v),
        home,
        date(2026, 12, 10),
        date(2026, 12, 10),
        wl.Filter(person="ravi-menon"),
    )
    assert [e.at.strftime("%H:%M") for e in only] == [
        "10:00",
        "10:30",
        "11:00",
        "16:00",
    ]
    assert (
        wl.worklog(
            Vault(v), home, date(2026, 12, 10), date(2026, 12, 10), activity=False
        )
        == []
    )
    with pytest.raises(ValueError):
        wl.worklog(Vault(v), home, date(2026, 12, 10), date(2026, 12, 9))
    with pytest.raises(ValueError):
        wl.worklog(Vault(v), home, date(2026, 1, 1), date(2026, 12, 9))


def test_record_turn_never_raises_and_is_private(tmp_path):
    wl.record_turn(tmp_path, "t", "  a\nrequest  ", "done", "abc")
    wl.record_turn(tmp_path / "missing", "t", "x", "done", None)  # no folder: no error
    line = json.loads((tmp_path / "turns.jsonl").read_text())
    assert (line["request"], line["commit"]) == ("a request", "abc")
    assert (tmp_path / "turns.jsonl").stat().st_mode & 0o777 == 0o600


def test_a_chat_turn_is_noted_with_its_commit(fathom_env, pages):
    env = fathom_env
    env.model.script.append(AIMessage("Hello."))
    s = env.open()
    r = s.send("thread-1", "Say hello with sk-secret")
    line = json.loads((env.home / "turns.jsonl").read_text().splitlines()[-1])
    assert line["thread"] == "thread-1" and line["outcome"] == "done"
    assert line["commit"] == r.commit
    today = date.today()
    entries = wl.worklog(Vault(env.vault), env.home, today, today)
    assert any(e.kind == "chat" and "Say hello" in e.text for e in entries)


# -- web, capture, CLI, MCP ----------------------------------------------------------


def test_web_worklog(fathom_env, pages):
    from fathom.web.app import create_app

    env = fathom_env
    with TestClient(create_app(env.home, "tok-1234567890ab")) as c:
        c.headers["Authorization"] = "Bearer tok-1234567890ab"
        r = c.post(
            "/api/worklog/preview",
            json={"text": "with Ana of the project Zephyr for 1h"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["minutes"] == 60
        assert [x["stem"] for x in r.json()["linked"]] == ["ana-silva"]
        assert r.json()["unknown"] == [{"kind": "platform", "name": "Zephyr"}]
        assert not (env.vault / "wiki/worklog").exists()  # a preview writes nothing

        r = c.post(
            "/api/worklog",
            json={"text": "Checked the project billing with Ana for 45m"},
        )
        assert r.status_code == 200, r.text
        logged = r.json()
        assert logged["parts"][1] == {
            "text": "billing",
            "path": "wiki/platforms/billing.md",
            "type": "platform",
        }

        r = c.get("/api/worklog", params={"person": "ana-silva", "show": "written"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert [e["id"] for e in body["entries"]] == [logged["id"]]
        assert body["entries"][0]["people"] == ["ana-silva"]
        assert body["days"][-1]["minutes"] == 45
        assert (
            c.get(
                "/api/worklog", params={"person": "ravi-menon", "show": "written"}
            ).json()["entries"]
            == []
        )
        week = c.get("/api/worklog", params={"days": 7}).json()
        assert len(week["days"]) == 7
        assert c.get("/api/worklog", params={"days": 400}).status_code == 400
        assert c.get("/api/worklog", params={"start": "x"}).status_code == 400
        assert c.get("/api/worklog", params={"person": "../etc"}).status_code == 400
        assert c.get("/api/worklog", params={"show": "nope"}).status_code == 400
        assert (
            c.post("/api/worklog", json={"text": "plan 2999-01-01"}).status_code == 400
        )

        pages_json = c.get("/api/worklog/pages").json()
        assert [p["stem"] for p in pages_json["platforms"]] == [
            "atlas-platform",
            "billing",
            "data",
        ]

        day = logged["day"]
        assert c.delete(f"/api/worklog/{day}/{logged['id']}").status_code == 200
        assert c.delete(f"/api/worklog/{day}/{logged['id']}").status_code == 404
        assert c.delete(f"/api/worklog/{day}/x").status_code == 400
        assert c.delete(f"/api/worklog/nope/{logged['id']}").status_code == 400

        # quick capture: a "log:" line, or kind log
        r = c.post("/api/capture", json={"text": "log: lunch with Ravi"})
        assert r.status_code == 200, r.text
        assert r.json()["kind"] == "log" and r.json()["text"] == "Lunch with Ravi"
        assert r.json()["log"]["linked"][0]["stem"] == "ravi-menon"
        r = c.post("/api/capture", json={"text": "notes with Ana", "kind": "log"})
        assert r.json()["kind"] == "log"
        assert (env.vault / "wiki/inbox.md").exists() is False


def test_capture_log_prefix_and_busy(fathom_env, pages):
    v = Vault(fathom_env.vault)
    cap = add_capture(v, "worklog - call with Ana", now=FRI)
    assert cap.kind == "log" and cap.logged is not None
    assert cap.logged.path == "wiki/worklog/2026-12-11.md"
    assert subjects(fathom_env.vault)[0].startswith("worklog: Call with Ana")


def test_cli_log_and_worklog(fathom_env, pages):
    from fathom.cli.app import app

    r = CliRunner().invoke(
        app,
        ["log", "checked", "the", "project", "billing", "with", "Ana", "for", "30m"],
    )
    assert r.exit_code == 0, r.output
    assert "Logged for" in r.output and "30m" in r.output
    r = CliRunner().invoke(
        app, ["log", "with", "Zed", "of", "the", "project", "Zephyr"]
    )
    assert "no platform page called 'Zephyr'" in r.output
    r = CliRunner().invoke(app, ["capture", "--log", "standup with Ravi"])
    assert r.exit_code == 0 and "Logged for" in r.output
    r = CliRunner().invoke(app, ["worklog", "--written", "--person", "Ana"])
    assert r.exit_code == 0, r.output
    assert (
        "Checked the project billing with Ana" in r.output
        and "standup" not in r.output.lower()
    )
    r = CliRunner().invoke(app, ["worklog", "--week", "--platform", "billing"])
    assert r.exit_code == 0 and "billing" in r.output
    assert CliRunner().invoke(app, ["worklog", "--person", "Nobody"]).exit_code == 1
    assert CliRunner().invoke(app, ["worklog", "--day", "nope"]).exit_code == 1
    assert CliRunner().invoke(app, ["capture", "--log", "--note", "x"]).exit_code == 1
    day = (date.today() - timedelta(days=200)).isoformat()
    r = CliRunner().invoke(app, ["worklog", "--day", day])
    assert r.output.strip() == "Nothing logged."


def test_mcp_capture_log(fathom_env, pages):
    from fathom.core.mcp_server import build_server

    env = fathom_env
    (env.home / "approvals.yaml").write_text(
        "default: ask\nrules:\n  - {source: fathom-mcp, tool: capture, decision: allow}\n",
        encoding="utf-8",
    )
    cfg = load_config(env.home).model_copy(
        update={"mcp_server": {"expose": ["read", "capture"]}}
    )

    async def go(args):
        server = build_server(env.home, cfg)
        try:
            async with Client(
                server, client_info=Implementation(name="claude-desktop", version="1")
            ) as s:
                res = await s.call_tool("capture", args)
                return "\n".join(c.text for c in res.content)
        finally:
            server.reader.close()

    text = anyio.run(go, {"text": "Reviewed billing with Ana", "kind": "log"})
    assert text.startswith("Logged for ") and "Reviewed billing with Ana" in text
    assert subjects(env.vault)[0].startswith("worklog: Reviewed billing with Ana (mcp:")
    text = anyio.run(go, {"text": "log: plan 2999-01-01"})
    assert text.startswith("Not added:")


def test_lint_does_not_call_day_pages_orphans(fathom_env, pages):
    from fathom.core.tools import make_core_tools

    v = Vault(fathom_env.vault)
    wl.add_entry(v, "with Ana", now=FRI)
    tools = make_core_tools(v, None)
    out = tools["lint_scan"].invoke({})
    orphans = out.split("## Orphan")[1].split("##")[0] if "## Orphan" in out else out
    assert "2026-12-11" not in orphans


def test_a_linked_worklog_folder_is_not_followed(fathom_env, pages, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "2026-12-11.md").write_text("- 10:00 not mine ^w-aaaa\n")
    (fathom_env.vault / "wiki/worklog").symlink_to(outside)
    v = Vault(fathom_env.vault)
    with pytest.raises(ValueError, match="link"):
        wl.add_entry(v, "with Ana", now=FRI)
    assert (
        wl.written_entries(v, wl.Pages(v), date(2026, 12, 11), date(2026, 12, 11)) == []
    )
    assert (outside / "2026-12-11.md").read_text() == "- 10:00 not mine ^w-aaaa\n"

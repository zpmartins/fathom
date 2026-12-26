"""The weekly "what changed" digest: from git history, CLI, web, schedule. Offline."""

# ruff: noqa: F811
from __future__ import annotations

import os
import subprocess
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import fathom_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import digest, notify
from fathom.core.config import DigestCfg, load_config
from fathom.core.digest import build_digest, render_markdown, save_digest, summary_line
from fathom.core.scheduler import build_scheduler, sync_jobs
from fathom.core.vault import Vault
from fathom.web.app import create_app

TODAY = date.today()
TOKEN = "test-token-123456"
runner = CliRunner()


def commit(v: Vault, days_ago: int, files: dict[str, str | None], msg: str) -> None:
    for rel, text in files.items():
        p = v.root / rel
        if text is None:
            p.unlink()
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    stamp = f"{(TODAY - timedelta(days=days_ago)).isoformat()}T12:00:00"
    saved = {k: os.environ.get(k) for k in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE")}
    os.environ["GIT_AUTHOR_DATE"] = os.environ["GIT_COMMITTER_DATE"] = stamp
    try:
        v.commit(msg)
    finally:
        for k, val in saved.items():
            if val is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = val


def initiative(status: str, tasks: list[str]) -> str:
    return (
        f"---\ntype: initiative\ntitle: Cloud move\nstatus: {status}\n---\n"
        "# Cloud move\n\n## Tasks\n\n" + "\n".join(tasks) + "\n"
    )


def task(tid: str, done: bool, due: date | None = None, who: str = "Ana") -> str:
    d = f" 📅 {due.isoformat()}" if due else ""
    mark = "x" if done else " "
    return f"- [{mark}] Task {tid} 👤 [[{who}]]{d} #initiative/cloud ^a-{tid}00"


def seed(v: Vault) -> None:
    """Old history (before the week), then a week of changes."""
    commit(
        v,
        20,
        {
            "wiki/initiatives/cloud.md": initiative(
                "green",
                [task("t1", False), task("t2", False), task("t3", True)],
            ),
            "wiki/people/ana.md": "---\ntype: person\ntitle: Ana Silva\n---\n# Ana\n",
            "wiki/concepts/old.md": "# old\n",
        },
        "fathom: setup",
    )
    commit(
        v,
        3,
        {
            "wiki/initiatives/cloud.md": initiative(
                "amber",
                [
                    task("t1", True),
                    task("t2", False, TODAY - timedelta(days=1)),
                    task("t3", True),
                    task("t4", False, TODAY + timedelta(days=3)),
                ],
            ),
            "wiki/meetings/steering.md": "---\ntype: meeting\ntitle: Steering\n---\n",
            "wiki/index.md": "# index\n",  # generated pages are left out
        },
        "fathom: steering notes",
    )
    commit(
        v,
        2,
        {"wiki/people/ana.md": "---\ntitle: Ana Silva\n---\n# Ana!\n"},
        "owner edits",
    )
    commit(v, 1, {"wiki/concepts/old.md": None}, "fathom: tidy")


@pytest.fixture
def vault(tmp_path):
    v = Vault(tmp_path / "vault")
    v.init()
    seed(v)
    return v


def test_digest_of_the_week(vault):
    d = build_digest(vault)
    assert d["start"] == (TODAY - timedelta(days=6)).isoformat()
    assert d["commits"] == 3 and d["by_kind"] == {"fathom": 2, "owner": 1}
    t = d["tasks"]
    assert [x["id"] for x in t["done"]] == ["t100"]
    assert [x["id"] for x in t["new"]] == ["t400"]
    assert [x["id"] for x in t["overdue"]] == ["t200"]
    assert [x["id"] for x in t["due_soon"]] == ["t400"]
    assert t["open"] == 2 and t["done"][0]["owner"] == "Ana"
    assert d["statuses"] == [
        {
            "path": "wiki/initiatives/cloud.md",
            "title": "Cloud move",
            "kind": "initiative",
            "before": "green",
            "after": "amber",
        }
    ]
    assert [p["path"] for p in d["pages"]["new"]] == ["wiki/meetings/steering.md"]
    assert [m["title"] for m in d["meetings"]] == ["Steering"]
    assert [(p["path"], p["changes"]) for p in d["pages"]["updated"]] == [
        ("wiki/initiatives/cloud.md", 1),
        ("wiki/people/ana.md", 1),
    ]
    assert d["pages"]["removed"] == ["wiki/concepts/old.md"]

    md = render_markdown(d)
    assert md.startswith("---\ntype: analysis\n")
    assert "3 changes (2 by Fathom, 1 owner edit). 2 tasks open." in md
    assert "## Tasks done (1)" in md and "Task t1 (Ana), in [[cloud]]" in md
    assert "- [[cloud]]: green → amber" in md
    assert "## Meetings\n\n- [[steering]]" in md
    assert summary_line(d).startswith("3 changes, 1 tasks done")


def test_an_earlier_week_and_an_empty_one(vault):
    d = build_digest(vault, TODAY - timedelta(days=10), 7)
    assert d["commits"] == 0 and d["tasks"]["done"] == []
    assert "Nothing changed" in render_markdown(d)
    d = build_digest(vault, TODAY - timedelta(days=2), 2)  # days 3 and 2 ago
    assert d["commits"] == 2 and [x["id"] for x in d["tasks"]["done"]] == ["t100"]
    # a future end is today; days are capped
    assert build_digest(vault, TODAY + timedelta(days=5), 99)["days"] == digest.MAX_DAYS


def test_owner_edits_from_the_web_count_as_owner(vault):
    commit(
        vault,
        0,
        {"wiki/people/ana.md": "# Ana, edited\n"},
        "owner edit: wiki/people/ana.md",
    )
    assert build_digest(vault)["by_kind"]["owner"] == 2


def test_a_past_week_sees_pages_as_they_were(vault):
    commit(vault, 0, {"wiki/meetings/steering.md": None}, "fathom: drop steering")
    past = build_digest(vault, TODAY - timedelta(days=1), 6)
    assert [m["title"] for m in past["meetings"]] == ["Steering"]
    assert build_digest(vault)["meetings"] == []  # deleted today
    # titles come from the end of the period, not from today
    commit(
        vault,
        0,
        {
            "wiki/initiatives/cloud.md": initiative("amber", []).replace(
                "Cloud move", "Sky"
            )
        },
        "fathom: rename",
    )
    past = build_digest(vault, TODAY - timedelta(days=1), 6)
    assert past["statuses"][0]["title"] == "Cloud move"


def test_save_commits_a_page_left_out_of_the_next_digest(vault):
    (vault.root / "wiki/people/ana.md").write_text("owner change\n", encoding="utf-8")
    d = build_digest(vault)
    path, sha = save_digest(vault, d)
    assert path == f"wiki/digests/{TODAY.isoformat()}.md" and sha
    log = subprocess.run(
        ["git", "log", "--format=%s", "-2"],
        cwd=vault.root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert log == [f"digest: {d['start']} to {d['end']}", "owner edits"]
    again = build_digest(vault)
    assert again["by_kind"].get("digest") == 1
    assert again["commits"] == d["commits"] + 1  # the owner edit, not the digest
    assert all(not p["path"].startswith("wiki/digests/") for p in again["pages"]["new"])


def test_cli(fathom_env):
    env = fathom_env
    seed(Vault(env.vault))
    r = runner.invoke(app, ["digest"])
    assert r.exit_code == 0, r.output
    assert r.output.startswith("# What changed")
    assert not (env.vault / "wiki/digests").exists()
    r = runner.invoke(app, ["digest", "--save", "--days", "3"])
    assert r.exit_code == 0 and "Saved wiki/digests/" in r.output
    r = runner.invoke(app, ["digest", "--end", "yesterday"])
    assert r.exit_code == 1 and "YYYY-MM-DD" in r.output


def test_web(fathom_env):
    env = fathom_env
    seed(Vault(env.vault))
    with TestClient(create_app(env.home, TOKEN)) as c:
        assert c.get("/api/digest").status_code == 401
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        d = c.get("/api/digest").json()
        assert d["commits"] == 3 and d["tasks"]["overdue"][0]["id"] == "t200"
        assert c.get("/api/digest", params={"end": "x"}).status_code == 422
        r = c.post("/api/digest", json={"days": 7})
        assert r.status_code == 200 and r.json()["path"].startswith("wiki/digests/")
        assert (env.vault / r.json()["path"]).is_file()
        assert c.post("/api/digest", json={"days": 0}).status_code == 422
        # while a turn runs, saving says so instead of waiting for it
        state = c.app.state.web
        with state.turn_lock.turn():
            r = c.post("/api/digest", json={"days": 7})
            assert r.status_code == 409 and "working on a turn" in r.json()["detail"]


def test_schedule_saves_and_notifies(fathom_env, monkeypatch):
    env = fathom_env
    seed(Vault(env.vault))
    cfg = env.home / "config.yaml"
    sched = build_scheduler(env.home, lambda name: None)
    sched.start(paused=True)
    try:
        assert sched.get_job(digest.JOB_ID) is None  # off by default
        cfg.write_text(
            cfg.read_text() + "digest:\n  enabled: true\n  schedule: '30 7 * * 1'\n",
            encoding="utf-8",
        )
        sync_jobs(sched, env.home, lambda name: None)
        job = sched.get_job(digest.JOB_ID)
        assert job is not None and job.next_run_time.weekday() == 0
        assert (job.next_run_time.hour, job.next_run_time.minute) == (7, 30)
    finally:
        sched.shutdown(wait=False)

    sent: list[tuple] = []
    monkeypatch.setattr(
        notify, "send", lambda *a, **k: sent.append((a, k)) or notify.Sent(True, "")
    )
    digest.scheduled_digest(env.home)
    # whole days up to yesterday: the next run starts where this one ended
    yesterday = TODAY - timedelta(days=1)
    assert (env.vault / f"wiki/digests/{yesterday.isoformat()}.md").is_file()
    (args, kw) = sent[0]
    assert args[1:] == (digest.NOTICE_NAME, "digest") and kw["force"] is True
    assert kw["text"].startswith("weekly digest saved: 3 changes")
    assert load_config(env.home).digest.days == 7


def test_scheduled_failure_notifies_and_never_raises(fathom_env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")

    sent: list[tuple] = []
    monkeypatch.setattr(digest, "build_digest", boom)
    monkeypatch.setattr(
        notify, "send", lambda *a, **k: sent.append((a, k)) or notify.Sent(True, "")
    )
    digest.scheduled_digest(fathom_env.home)  # logged, no exception
    (args, kw) = sent[0]
    assert args[1:] == (digest.NOTICE_NAME, "error") and "failed" in kw["text"]
    assert "force" not in kw  # notify.when decides


def test_config_validation():
    with pytest.raises(ValueError):
        DigestCfg(schedule="nope")
    with pytest.raises(ValueError):
        DigestCfg(days=0)


def test_notice_text_is_masked(fathom_env, monkeypatch):
    from fathom.core.secrets import set_secret

    secret = "sk-live-abcdef123456"
    set_secret(fathom_env.home, "ANTHROPIC_API_KEY", secret)
    cfg = fathom_env.home / "config.yaml"
    cfg.write_text(
        cfg.read_text() + "notify:\n  url: https://ntfy.example/x\n", encoding="utf-8"
    )
    posted: list[bytes] = []

    class Resp:
        status_code = 200
        is_redirect = False

    monkeypatch.setattr(
        notify.httpx, "post", lambda url, content, **k: posted.append(content) or Resp()
    )
    sent = notify.send(
        fathom_env.home, digest.NOTICE_NAME, "digest", force=True, text=f"x {secret}"
    )
    assert sent.ok and secret.encode() not in posted[0] and b"Fathom: x" in posted[0]

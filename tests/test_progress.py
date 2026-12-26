"""Progress history for the dashboards (F-006): counts and statuses from git."""

from __future__ import annotations

import os
from datetime import date, timedelta

import pytest

from fathom.core.progress import progress_history
from fathom.core.status_pages import dashboard_data
from fathom.core.vault import Vault

TODAY = date(2026, 12, 9)


def _page(status: str, tasks: list[str], phase: str = "active") -> str:
    return (
        "---\ntype: initiative\ntitle: Cloud move\n"
        f"status: {status}\nstatus_reason: x\nstatus_date: 2026-12-01\n"
        f"phase: {phase}\ngoal: Move\n"
        "milestones:\n  - {name: Cutover, date: 2027-01-15}\n  - {name: Pilot, date: 2026-11-01}\n"
        "platforms: ['[[crm]]']\n---\n# Cloud move\n\n## Status\n\nok\n\n## Tasks\n\n"
        + "\n".join(tasks)
        + "\n"
    )


def _task(tid: str, done: bool, platform: str | None = "crm") -> str:
    tag = " #platform/" + platform if platform else ""
    return f"- [{'x' if done else ' '}] Task {tid} #initiative/cloud{tag} ^a-{tid}00"


def _commit(v: Vault, days_ago: int, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = v.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    stamp = f"{(TODAY - timedelta(days=days_ago)).isoformat()}T12:00:00+00:00"
    saved = {k: os.environ.get(k) for k in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE")}
    os.environ["GIT_AUTHOR_DATE"] = os.environ["GIT_COMMITTER_DATE"] = stamp
    try:
        v.commit(f"day -{days_ago}")
    finally:
        for k, val in saved.items():
            if val is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = val


@pytest.fixture
def vault(tmp_path):
    v = Vault(tmp_path / "vault")
    v.init()
    crm = "---\ntype: platform\ntitle: CRM\nstatus: green\nstatus_reason: x\nstatus_date: 2026-12-01\ngoal: y\n---\n# CRM\n"
    _commit(
        v,
        20,
        {
            "wiki/platforms/crm.md": crm,
            "wiki/initiatives/cloud.md": _page("green", [_task("a1", False)]),
        },
    )
    _commit(
        v,
        10,
        {
            "wiki/initiatives/cloud.md": _page(
                "amber", [_task("a1", True), _task("a2", False)]
            ),
            # a task elsewhere, tagged only with the platform
            "wiki/meetings/m.md": "# M\n\n- [ ] Follow up #platform/crm ^a-mm01\n",
        },
    )
    return v


def test_counts_and_statuses_follow_the_git_history(vault):
    h = progress_history(vault, TODAY, days=30)
    assert len(h["dates"]) == 30 and h["dates"][-1] == TODAY.isoformat()
    cloud = h["initiatives"]["cloud"]
    i20, i10 = h["dates"].index("2026-11-19"), h["dates"].index("2026-11-29")
    assert cloud["counts"][i20 - 1] is None  # before the first commit
    assert cloud["counts"][i20] == [0, 1]
    assert cloud["counts"][i10 - 1] == [0, 1]  # a day with no commit repeats
    assert cloud["counts"][i10] == [1, 2]
    assert cloud["status"][i20] == "green" and cloud["status"][-1] == "amber"
    # platforms count every task tagged with them; overall only initiative tasks
    assert h["platforms"]["crm"]["counts"][-1] == [1, 3]
    assert h["overall"][-1] == [1, 2]


def test_today_reads_the_working_tree(vault):
    p = vault.root / "wiki/initiatives/cloud.md"
    p.write_text(
        _page("red", [_task("a1", True), _task("a2", True), _task("a3", False, None)])
    )
    h = progress_history(vault, TODAY, days=7)
    assert h["initiatives"]["cloud"]["counts"][-1] == [2, 3]
    assert h["initiatives"]["cloud"]["counts"][-2] == [1, 2]
    assert h["initiatives"]["cloud"]["status"][-1] == "red"


def test_a_vault_without_commits_has_only_today(tmp_path):
    v = Vault(tmp_path / "v")
    v.init()
    (v.root / "wiki/initiatives").mkdir(parents=True, exist_ok=True)
    (v.root / "wiki/initiatives/cloud.md").write_text(
        _page("green", [_task("a1", True)])
    )
    h = progress_history(v, TODAY, days=7)
    counts = h["initiatives"]["cloud"]["counts"]
    assert counts[:-1] == [None] * 6 and counts[-1] == [1, 1]


def test_dashboard_data_lists_milestones_and_can_include_closed(vault):
    _commit(
        vault,
        1,
        {"wiki/initiatives/cloud.md": _page("green", [_task("a1", True)], "closed")},
    )
    assert dashboard_data(vault, TODAY)["initiatives"] == []
    (init,) = dashboard_data(vault, TODAY, include_closed=True)["initiatives"]
    assert init["milestones"] == [
        {"name": "Pilot", "date": "2026-11-01"},
        {"name": "Cutover", "date": "2027-01-15"},
    ]


def test_odd_file_names_and_commented_statuses_stay_in_the_history(vault):
    _commit(
        vault,
        5,
        {
            "wiki/meetings/2026-12-01-café: review.md": (
                "# M\n\n" + _task("c1", True) + "\n"
            ),
            "wiki/initiatives/cloud.md": _page(
                "amber", [_task("a1", True), _task("a2", False)]
            ).replace("status: amber", "status: red  # agreed with Marta"),
        },
    )
    h = progress_history(vault, TODAY, days=7)
    cloud = h["initiatives"]["cloud"]
    i = h["dates"].index("2026-12-04")  # five days ago, read from git
    assert cloud["counts"][i - 1] == [1, 2] and cloud["counts"][i] == [2, 3]
    assert cloud["status"][i] == "red"


def test_platform_tasks_and_datetime_milestones_in_dashboard_data(vault):
    page = _page("green", [_task("a1", True)]).replace(
        "{name: Cutover, date: 2027-01-15}",
        "{name: Cutover, date: 2027-01-15 10:00:00}",
    )
    (vault.root / "wiki/initiatives/cloud.md").write_text(page)
    data = dashboard_data(vault, TODAY)
    assert data["initiatives"][0]["milestones"][-1]["date"] == "2027-01-15"
    (crm,) = data["platforms"]
    assert [t["id"] for t in crm["tasks"]["open"]] == ["mm01"]
    assert [t["id"] for t in crm["tasks"]["done"]] == ["a100"]

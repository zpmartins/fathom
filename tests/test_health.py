"""Wiki health (F-024): measures, history from git, CLI and web. Offline."""

# ruff: noqa: F811
from __future__ import annotations

import json
import os
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import fathom_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core.health import STALE_DAYS, link_report, measure, render, wiki_health
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault
from fathom.web.app import create_app

TODAY = date.today()
TOKEN = "test-token-123456"
runner = CliRunner()


def page(fm: str, body: str) -> str:
    return f"---\n{fm}\n---\n{body}\n"


def write(v: Vault, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = v.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


def commit_on(v: Vault, days_ago: int, files: dict[str, str], msg: str) -> None:
    write(v, files)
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


OLD = (TODAY - timedelta(days=STALE_DAYS + 5)).isoformat()
RECENT = (TODAY - timedelta(days=3)).isoformat()

TEXTS = {
    "wiki/index.md": "# Index\n- [[Ana Silva]]\n- [[atlas]]\n- [[q-report]]\n",
    "wiki/log.md": "# Log\n",
    "wiki/people/ana-silva.md": page(
        "type: person\ntitle: Ana Silva", "Leads [[atlas]]. See [[q-report]]."
    ),
    "wiki/people/bo.md": page("type: person\ntitle: Bo", "Works with [[Ana Silva]]."),
    "wiki/initiatives/atlas.md": page(
        f"type: initiative\ntitle: Atlas\nstatus: green\nstatus_date: {RECENT}\n"
        "sources: ['[[q-report]]']",
        "Owned by [[ana-silva]]; uses [[Nowhere]].",
    ),
    "wiki/initiatives/old.md": page(
        f"type: initiative\ntitle: Old one\nstatus: red\nupdated: {OLD}", "Stuck."
    ),
    "wiki/initiatives/done.md": page(
        f"type: initiative\ntitle: Done\nphase: closed\nupdated: {OLD}", "[[q-report]]"
    ),
    "wiki/sources/q-report.md": page("type: source\ntitle: Q report", "[[atlas]]"),
    "wiki/meetings/2026-01-01-sync.md": page("type: meeting", "[[Bo]] [[atlas]]"),
    "wiki/worklog/2026-01-02.md": page("type: worklog", "Did things."),
}


def test_measures():
    h = measure(TEXTS, ["raw/docs/q.md"], TODAY)
    # subjects: ana (cites q-report), bo (no), atlas (sources), old (no), done (yes)
    assert h.shares["citations"] == (3, 5)
    assert h.by_folder == {"initiatives": (2, 3), "people": (1, 2)}
    assert h.uncited == ["bo", "old"]
    # old is stale; the closed initiative is not counted; atlas is fresh
    assert h.shares["fresh"] == (1, 2)
    assert h.stale == [("old", OLD)]
    # orphans: nothing links to them; worklog days never count
    assert h.links.orphans == ["2026-01-01-sync", "done", "old"]
    assert h.links.not_in_index == ["2026-01-01-sync", "bo", "done", "old"]
    assert h.links.broken == [("Nowhere", "atlas")]
    assert h.shares["links"][1] - h.shares["links"][0] == 1
    assert 0 < h.score < 100
    j = h.as_json()
    assert [m["key"] for m in j["measures"]] == [
        "citations",
        "linked",
        "indexed",
        "links",
        "fresh",
        "facts",
    ]
    assert j["measures"][0]["percent"] == 60
    assert "Pages with no source (2)" in render(h)


def test_links_resolve_by_title_and_raw_stem():
    texts = {
        "wiki/a.md": page("title: Alpha Page", "[[B Title]] [[raw-note]] [[gone]]"),
        "wiki/b.md": page("title: B Title", "[[Alpha Page]]"),
    }
    r = link_report(texts, ["raw-note"])
    assert r.broken == [("gone", "a")] and r.broken_links == 1 and r.links == 4
    assert r.orphans == []


def test_accented_names_are_linked_and_indexed():
    texts = {
        "wiki/index.md": "- [[José]]\n",
        "wiki/people/josé.md": page("title: José", "Hi."),
        "wiki/other.md": page("title: Other", "[[jose]] [[Café note]]"),
        "wiki/sources/café-note.md": page("title: Café note", "[[other]]"),
    }
    r = link_report(texts, [])
    assert "josé" not in r.orphans and "josé" not in r.not_in_index
    assert r.broken == []
    h = measure(texts, ["raw/docs/résumé.md"], TODAY)
    assert "other" not in h.uncited  # cites the source page by its accented title


def test_empty_wiki_has_no_score():
    h = measure({}, [], TODAY)
    assert h.score is None and h.percent("citations") is None


def test_lint_scan_uses_the_same_rules(tmp_path):
    v = Vault(tmp_path / "v")
    v.init()
    write(v, TEXTS)
    out = make_core_tools(v)["lint_scan"].invoke({})
    orphans = out.split("## Orphans")[1].split("## Not in index")[0]
    assert "[[old]]" in orphans and "[[ana-silva]]" not in orphans
    broken = out.split("## Broken links")[1].split("## Notes")[0]
    # [[Ana Silva]] resolves by title; only the real dead link is reported
    assert "[[Nowhere]] (in [[atlas]])" in broken and "Ana Silva" not in broken


@pytest.fixture
def vault(tmp_path):
    v = Vault(tmp_path / "vault")
    v.init()
    commit_on(
        v,
        20,
        {"wiki/people/bo.md": page("type: person\ntitle: Bo", "Nothing cited.")},
        "fathom: bo",
    )
    commit_on(v, 2, TEXTS, "fathom: more")
    return v


def test_history_from_git(vault):
    h = wiki_health(vault, weeks=4, today=TODAY)
    hist = h.history
    assert hist[-1]["date"] == TODAY.isoformat() and hist[-1]["score"] == h.score
    # two weeks ago: only bo, uncited
    two = next(p for p in hist if p["date"] == (TODAY - timedelta(days=14)).isoformat())
    assert two["citations"] == 0
    # three and four weeks ago are before the first commit: left out
    assert len(hist) == 3
    # an uncommitted edit counts at once
    write(vault, {"wiki/people/bo.md": page("type: person\ntitle: Bo", "[[q-report]]")})
    assert wiki_health(vault, weeks=0, today=TODAY).shares["citations"] == (4, 5)


def test_freshness_falls_while_nothing_is_committed(tmp_path):
    v = Vault(tmp_path / "quiet")
    v.init()
    updated = (TODAY - timedelta(days=21 + STALE_DAYS - 3)).isoformat()
    commit_on(
        v,
        21,
        {
            "wiki/concepts/c.md": page(
                f"type: concept\nupdated: {updated}\nsources: [x]", ""
            )
        },
        "fathom: c",
    )
    hist = wiki_health(v, weeks=3, today=TODAY).history
    # three weeks ago the concept was fresh; a week later it is stale, with no commit
    assert [p["fresh"] for p in hist] == [100, 0, 0, 0]


def test_weeks_are_capped(vault):
    assert len(wiki_health(vault, weeks=500, today=TODAY).history) <= 53


def test_cli(fathom_env):
    env = fathom_env
    write(Vault(env.vault), TEXTS)
    r = runner.invoke(app, ["health", "--weeks", "0"])
    assert r.exit_code == 0, r.output
    assert "Wiki health on" in r.output and "Pages that cite a source: 60%" in r.output
    r = runner.invoke(app, ["health", "--json", "--weeks", "1"])
    data = json.loads(r.output)
    assert data["measures"][0]["good"] == 3 and data["eval"] is None


def test_web(fathom_env):
    env = fathom_env
    write(Vault(env.vault), TEXTS)
    with TestClient(create_app(env.home, TOKEN)) as c:
        assert c.get("/api/wiki-health").status_code == 401
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        d = c.get("/api/wiki-health", params={"weeks": 2}).json()
        assert d["uncited"] == ["bo", "old"] and d["eval"] is None
        assert d["broken"] == [{"target": "Nowhere", "page": "atlas"}]
        assert c.get("/api/wiki-health", params={"weeks": 99}).status_code == 422

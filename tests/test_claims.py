"""Facts with provenance and time (F-025): claim lines, checks, "as of". Offline."""

# ruff: noqa: F811
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import fathom_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import agent_kit
from fathom.core.claims import (
    STALE_DAYS,
    check_claims,
    claims_as_of,
    claims_report,
    find_page,
    parse_claim,
    parse_claims,
    render_claims,
    render_findings,
)
from fathom.core.health import measure
from fathom.core.registry import _CORE_TOOL_MAP
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault
from fathom.web.app import create_app

TODAY = date(2026, 12, 15)
TOKEN = "test-token-123456"
runner = CliRunner()


def day(n: int) -> str:
    return (TODAY - timedelta(days=n)).isoformat()


def page(fm: str, body: str) -> str:
    return f"---\n{fm}\n---\n{body}\n"


TEXTS = {
    "wiki/index.md": "# Index\n- [[tidepool]]\n- [[kelp]]\n",
    "wiki/platforms/tidepool.md": page(
        "type: platform\ntitle: Tidepool",
        "# Tidepool\n\n## Facts\n\n"
        f"- Storage spend is 34% over budget [[review]] 📅 {day(4)} ^c-tp34\n"
        f"- ~~Storage spend is 20% over budget~~ [[invoice]] 📅 {day(40)} "
        "(superseded by c-tp34) ^c-tp20\n"
        f"- Ingest latency is 2.1 min at p95 📅 {day(4)} ^c-tplt\n"
        f"- Raw readings stay in hot storage for a year [[invoice]] 📅 {day(200)} ^c-tprt\n"
        "- The team owns [[Kafka]] ingest [[invoice]] ^c-tpnd\n"
        "- [ ] Compaction job ^a-x1\n",
    ),
    "wiki/initiatives/kelp.md": page(
        "type: initiative\ntitle: Kelp",
        "# Kelp\n\n"
        f"- Tidepool storage spend is 30% over budget [[invoice]] [[tidepool]] 📅 {day(10)} ^c-kp30\n"
        f"- Old figure ~~gone~~ 📅 {day(5)} (superseded by c-nope) ^c-kpbr\n",
    ),
    "wiki/sources/invoice.md": page(
        f"type: source\ntitle: Cirrus invoice\ncreated: {day(250)}",
        "Storage rose. Relevant to [[tidepool]] and [[kelp]].",
    ),
    "wiki/meetings/review.md": page(
        f"type: meeting\ntitle: Kelp cost review\ndate: {day(4)}",
        "Raw readings older than 90 days move to cold storage. [[tidepool]] [[kelp]]",
    ),
    "wiki/concepts/kafka.md": page("type: concept\ntitle: Kafka", "Streams."),
}


def test_parse_a_claim():
    c = parse_claim(
        f"- Spend is 34% over [[a|the invoice]] [[b]] 📅 {day(1)} ^c-ab12", "p.md", 3
    )
    assert c is not None
    assert (c.id, c.page, c.line_no, c.text) == ("ab12", "p.md", 3, "Spend is 34% over")
    assert c.sources == ["a", "b"] and c.as_of == TODAY - timedelta(days=1)
    assert c.current and c.superseded_by is None and c.stem == "p"
    # a link inside the sentence reads as its label; the trailing ones are sources
    c = parse_claim("- [[Lena Fischer|Lena]] leads it [[src]] 📅 2026-01-02 ^c-ab13")
    assert c.text == "Lena leads it" and c.sources == ["Lena Fischer", "src"]
    old = parse_claim(
        "- ~~Spend is 20% over~~ [[a]] 📅 2026-01-02 (superseded by c-ab12) ^c-ab11"
    )
    assert old.text == "Spend is 20% over" and old.superseded
    assert old.superseded_by == "ab12" and not old.current
    assert old.as_json()["superseded_by"] == "ab12"


def test_what_is_not_a_claim():
    assert parse_claim("- [ ] a task ^c-ab12") is None
    assert parse_claim("- [x] done ^c-ab12") is None
    assert parse_claim("- a to-do ^a-ab12") is None
    assert parse_claim("plain ^c-ab12") is None
    assert parse_claim("- id too short ^c-ab") is None
    bad_date = parse_claim("- Fact [[s]] 📅 2026-13-45 ^c-ab12")
    assert bad_date is not None and bad_date.as_of is None
    assert [c.id for c in parse_claims(TEXTS["wiki/platforms/tidepool.md"])] == [
        "tp34",
        "tp20",
        "tplt",
        "tprt",
        "tpnd",
    ]


def kinds(findings) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for f in findings:
        out.setdefault(f.kind, set()).add(f.claim.id)
    return out


def test_checks():
    report = check_claims(TEXTS, {"cirrus-raw"}, TODAY)
    assert len(report.claims) == 7 and report.page is None
    k = kinds(report.findings)
    # no source: no link at all; a link to a concept is not a source
    assert k["no-source"] == {"tplt"}
    assert k["no-date"] == {"tpnd"}
    assert k["old"] == {"tprt"} and STALE_DAYS < 200
    # the review (4 days ago) links tidepool and talks of raw readings in storage
    assert k["newer-source"] == {"tprt"}
    # kelp's 30% and tidepool's 34% are the same fact about tidepool
    assert k["conflict"] == {"kp30"} or k["conflict"] == {"tp34"}
    conflict = next(f for f in report.findings if f.kind == "conflict")
    assert {conflict.claim.id, conflict.other.id} == {"kp30", "tp34"}
    assert k["broken-supersede"] == {"kpbr"}
    # superseded facts are history: never flagged for source, date or age
    assert "tp20" not in set().union(*k.values())
    assert "duplicate-id" not in k
    text = render_findings(report.findings)
    assert "## Facts with no source (1)" in text and "c-tplt" in text


def test_a_raw_file_is_a_source_and_ids_must_be_unique():
    texts = {
        "wiki/a.md": f"- One fact [[cirrus-raw]] 📅 {day(1)} ^c-dup1\n",
        "wiki/b.md": f"- Other fact [[cirrus-raw]] 📅 {day(1)} ^c-dup1\n",
    }
    found = check_claims(texts, {"cirrus-raw"}, TODAY).findings
    assert kinds(found) == {"duplicate-id": {"dup1"}}
    assert "a:1, b:1" in found[0].note


def test_raw_files_by_name_fences_and_blocks_are_not_facts():
    texts = {
        "wiki/a.md": (
            f"- Spend is 34% over [[invoice.pdf]] 📅 {day(1)} ^c-pdf1\n"
            f"- Spend per buoy is 2 cents [[invoice]] 📅 {day(1)} ^c-pdf2\n"
            "```\n- Example [[x]] 📅 2020-01-01 ^c-exm1\n```\n"
            "~~~~\n- Example [[x]] 📅 2020-01-01 ^c-exm2\n~~~~\n"
            "<!-- graph:start -->\n- Made [[x]] 📅 2020-01-01 ^c-gen1\n"
            "<!-- graph:end -->\n"
            f"- After the blocks [[invoice.pdf]] 📅 {day(1)} ^c-aft1\n"
        ),
    }
    report = check_claims(texts, {"invoice.pdf"}, TODAY)
    assert [c.id for c in report.claims] == ["pdf1", "pdf2", "aft1"]
    assert report.findings == []


def test_a_source_edited_later_is_not_newer():
    texts = {
        "wiki/platforms/p.md": f"- Raw readings stay hot for a year [[old-report]] 📅 {day(60)} ^c-rr01\n",
        "wiki/sources/old-report.md": page(
            f"type: source\ntitle: Old report\ndate: {day(90)}\ncreated: {day(10)}"
            f"\nupdated: {day(1)}",
            "Raw readings stay hot. [[p]]",
        ),
        "wiki/sources/edited.md": page(
            f"type: source\ntitle: Edited\ncreated: {day(70)}\nupdated: {day(1)}",
            "Raw readings stay hot storage year. [[p]]",
        ),
    }
    assert check_claims(texts, set(), TODAY).findings == []


def test_one_page():
    report = check_claims(TEXTS, set(), TODAY, page="Kelp")
    assert report.page == "wiki/initiatives/kelp.md"
    assert {c.id for c in report.on_page()} == {"kp30", "kpbr"}
    # the conflict with tidepool's fact is about kelp's page too
    assert kinds(report.findings) == {
        "conflict": {"kp30"},
        "broken-supersede": {"kpbr"},
    }
    assert check_claims(TEXTS, set(), TODAY, page="[[tidepool]]").page.endswith(
        "tidepool.md"
    )
    assert find_page(TEXTS, "wiki/sources/invoice.md") == "wiki/sources/invoice.md"
    assert find_page(TEXTS, "Cirrus invoice") == "wiki/sources/invoice.md"
    with pytest.raises(KeyError):
        check_claims(TEXTS, set(), TODAY, page="nowhere")


def test_as_of():
    claims = check_claims(TEXTS, set(), TODAY).claims
    ids = lambda d: [c.id for c in claims_as_of(claims, d)]
    # 30 days ago: the 20% figure held; the 34% one did not exist yet
    month = ids(TODAY - timedelta(days=30))
    assert "tp20" in month and "tp34" not in month and "tprt" in month
    now = ids(TODAY)
    assert "tp34" in now and "tp20" not in now
    # undated facts and a struck fact with a missing successor are left out
    assert "tpnd" not in now and "kpbr" not in now
    assert ids(TODAY - timedelta(days=400)) == []
    out = render_claims(claims_as_of(claims, TODAY - timedelta(days=30)))
    assert "## [[tidepool]]" in out and "(superseded)" in out
    assert render_claims([]) == "No facts."


def test_health_counts_facts_only_when_there_are_some():
    h = measure(TEXTS, [], TODAY)
    # current facts: tp34, tplt, tprt, tpnd, kp30; tplt has no source, tpnd no date
    assert h.shares["facts"] == (3, 5)
    assert {f.claim.id for f in h.facts} >= {"tplt", "tpnd"}
    data = h.as_json()
    assert data["facts"] and data["more"]["facts"] == 0
    assert any(m["key"] == "facts" for m in data["measures"])
    plain = {k: v for k, v in TEXTS.items() if "^c-" not in v}
    h2 = measure(plain, [], TODAY)
    assert h2.shares["facts"] == (0, 0) and h2.percent("facts") is None
    # a measure with nothing to count is not in the score
    without = measure(plain, [], TODAY).score
    assert without == round(
        100
        * sum(g / t for k, (g, t) in h2.shares.items() if t)
        / sum(1 for _, t in h2.shares.values() if t)
    )


def write(v: Vault, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = v.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


def test_tools(tmp_path):
    v = Vault(tmp_path / "v")
    v.init()
    write(v, TEXTS)
    tools = make_core_tools(v)
    out = tools["claims_check"].invoke({})
    assert "Facts with no source" in out and "c-tplt" in out
    one = tools["claims_check"].invoke({"page": "/vault/wiki/initiatives/kelp.md"})
    assert "c-kpbr" in one and "c-tplt" not in one
    assert tools["claims_check"].invoke({"page": "nowhere"}).startswith("Error:")
    held = tools["claims_as_of"].invoke({"day": day(30), "page": "[[tidepool]]"})
    assert "c-tp20" in held and "c-tp34" not in held and "kelp" not in held
    assert tools["claims_as_of"].invoke({"day": "soon"}).startswith("Error:")
    assert claims_report(v, today=TODAY).page is None
    assert _CORE_TOOL_MAP["claims"] == ("claims_check", "claims_as_of")


def test_agent_kit_offers_claims_for_facts_questions(tmp_path):
    draft = agent_kit.draft_from_words(
        tmp_path, "Each week check the wiki for contradictions and stale facts"
    )
    assert "claims" in draft["tools"]


def test_cli(fathom_env):
    env = fathom_env
    write(Vault(env.vault), TEXTS)
    r = runner.invoke(app, ["claims"])
    assert r.exit_code == 0, r.output
    assert "## [[tidepool]]" in r.output and "c-tp34" in r.output
    r = runner.invoke(app, ["claims", "--check"])
    assert r.exit_code == 1 and "Facts with no date" in r.output
    r = runner.invoke(app, ["claims", "--page", "tidepool", "--as-of", day(30)])
    assert r.exit_code == 0 and "c-tp20" in r.output and "kelp" not in r.output
    r = runner.invoke(app, ["claims", "--json", "--page", "kelp"])
    assert r.exit_code == 0
    data = json.loads(r.output)
    assert {c["id"] for c in data["claims"]} == {"kp30", "kpbr"}
    assert {f["kind"] for f in data["findings"]} == {"conflict", "broken-supersede"}
    assert runner.invoke(app, ["claims", "--as-of", "nope"]).exit_code == 2
    assert runner.invoke(app, ["claims", "--page", "nowhere"]).exit_code == 2
    r = runner.invoke(app, ["claims", "--check", "--json"])
    assert r.exit_code == 1 and json.loads(r.output)["findings"]
    r = runner.invoke(app, ["claims", "--check", "--as-of", day(1)])
    assert r.exit_code == 2


def test_web(fathom_env):
    env = fathom_env
    write(Vault(env.vault), TEXTS)
    with TestClient(create_app(env.home, TOKEN)) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        d = c.get("/api/wiki-health", params={"weeks": 0}).json()
        facts = next(m for m in d["measures"] if m["key"] == "facts")
        assert facts["total"] >= 5
        assert {f["kind"] for f in d["facts"]} >= {"no-source", "conflict"}


def test_demo_has_facts(tmp_path, monkeypatch):
    from fathom.core.demo import seed_demo

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("FATHOM_VAULT", raising=False)
    vault = tmp_path / "demo"
    seed_demo(tmp_path / "home", vault)
    report = claims_report(Vault(vault))
    ids = {c.id for c in report.claims}
    assert {"tp34", "tp20", "kp30"} <= ids
    k = kinds(report.findings)
    assert "conflict" in k and "no-source" in k and "old" in k
    assert "tp34" in {c.id for c in claims_as_of(report.claims, date.today())}

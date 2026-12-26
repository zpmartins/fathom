"""The evaluation set (F-024): question files, scoring, runs and the CLI. Offline."""

from __future__ import annotations

import json

import pytest
from fakes import ScriptedChatModel
from langchain_core.messages import AIMessage
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import models
from fathom.core.evals import (
    DEMO_SET,
    PROMPT,
    EvalError,
    Question,
    latest_run,
    load_questions,
    run_eval,
    save_run,
    score_answer,
)
from fathom.core.vault import Vault

runner = CliRunner()

PAGES = {
    "tidepool": "---\ntitle: Tidepool\n---\nTech lead: Lena Fischer. Storage is over budget.",
    "atlas-steering": "Cutover slipped because the schema changed; dual-run decided.",
}


def q(**kw) -> Question:
    base = {"id": "q", "category": "extraction", "question": "Who leads Tidepool?"}
    return Question(**{**base, **kw})


def test_score_a_good_answer():
    r = score_answer(
        q(expect=["Lena Fischer"], cite=["tidepool"]),
        "Lena Fischer is the tech lead of Tidepool [[Tidepool]].",
        PAGES,
    )
    assert r["passed"], r
    assert r["checks"] == {
        "terms": True,
        "citations": True,
        "cites_something": True,
        "citations_exist": True,
        "citations_on_topic": True,
    }


def test_score_finds_each_problem():
    r = score_answer(
        q(expect=["Lena Fischer"], cite=["tidepool"]),
        "Priya leads it [[atlas-steering]]. Also see [[made-up]].",
        PAGES,
    )
    assert not r["passed"]
    assert r["missing_terms"] == ["Lena Fischer"]
    assert r["missing_citations"] == ["tidepool"]
    assert r["unknown_citations"] == ["made-up"]
    # "Priya leads it" shares no word with the cited page
    assert r["off_topic_citations"] == ["atlas-steering"]


def test_a_citation_may_be_a_path():
    answer = "Lena Fischer leads [[wiki/platforms/tidepool.md]]."
    r = score_answer(q(cite=["tidepool"]), answer, PAGES)
    assert r["checks"]["citations"] and r["checks"]["citations_exist"]


def test_a_page_may_be_cited_by_its_title():
    pages = {
        "2026-12-09-atlas-steering": "---\ntitle: Atlas steering\n---\nThe schema slipped."
    }
    names = {
        "2026-12-09-atlas-steering": "2026-12-09-atlas-steering",
        "atlas steering": "2026-12-09-atlas-steering",
    }
    answer = "The cutover slipped on the schema [[Atlas steering]]."
    for cite in (["2026-12-09-atlas-steering"], ["Atlas steering"]):
        r = score_answer(q(cite=cite), answer, pages, names)
        assert r["passed"], r
    r = score_answer(
        q(cite=["Atlas steering"]),
        "Slipped on the schema [[2026-12-09-atlas-steering]].",
        pages,
        names,
    )
    assert r["passed"], r


def test_score_folds_accents_and_case():
    r = score_answer(
        q(expect=["Tomás Reyes"]), "tomas reyes owns it [[tidepool]]", PAGES
    )
    assert r["checks"]["terms"]


def test_abstention():
    ok = score_answer(q(abstain=True), "The wiki has nothing on that.", PAGES)
    bad = score_answer(q(abstain=True), "It is 3 million euros.", PAGES)
    assert ok["passed"] and not bad["passed"]
    assert "terms" not in ok["checks"]


def write(tmp_path, text: str):
    p = tmp_path / "evals.yaml"
    p.write_text(text, encoding="utf-8")
    return p


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("{}", "non-empty list"),
        ("- 3\n", "expected a mapping"),
        ("- {category: nope, question: x, expect: [a]}\n", "category must be one of"),
        ("- {category: temporal, expect: [a]}\n", "question is required"),
        ("- {category: temporal, question: x}\n", "give expect or cite"),
        ("- {category: temporal, question: x, expect: {a: 1}}\n", "list of strings"),
        (
            "- {id: a, category: temporal, question: x, expect: [y]}\n" * 2,
            "duplicate id",
        ),
        ("- [unclosed\n", "evals.yaml"),
    ],
)
def test_bad_question_files(tmp_path, text, error):
    with pytest.raises(EvalError, match=error):
        load_questions(write(tmp_path, text))


def test_missing_file(tmp_path):
    with pytest.raises(EvalError, match="no question file"):
        load_questions(tmp_path / "nope.yaml")


def test_demo_set_is_valid_and_covers_every_category():
    qs = load_questions(DEMO_SET)
    assert {x.category for x in qs} == {
        "extraction",
        "multi-session",
        "temporal",
        "knowledge-update",
        "abstention",
    }
    assert all(x.abstain for x in qs if x.category == "abstention")


def test_run_save_and_latest(tmp_path):
    v = Vault(tmp_path / "v")
    v.init()
    (v.root / "wiki/platforms").mkdir(parents=True, exist_ok=True)
    (v.root / "wiki/platforms/tidepool.md").write_text(
        PAGES["tidepool"], encoding="utf-8"
    )
    asked: list[str] = []

    def ask(text: str):
        asked.append(text)
        if "budget" in text:
            return "", "waiting for you"
        return "Lena Fischer leads Tidepool [[Tidepool]].", None

    qs = [
        q(id="a", expect=["Lena Fischer"], cite=["tidepool"]),
        q(id="b", category="abstention", question="What budget?", abstain=True),
    ]
    run = run_eval(v, qs, ask, file="x.yaml")
    assert asked[0] == PROMPT.format(question="Who leads Tidepool?")
    assert run.passed == 1 and run.results[1]["stopped"] == "waiting for you"
    home = tmp_path / "home"
    assert latest_run(home) is None
    path = save_run(home, run)
    second = save_run(home, run)
    assert path != second and second.exists()
    last = latest_run(home)
    assert last["passed"] == 1 and last["total"] == 2
    assert last["failed"] == [
        {"id": "b", "category": "abstention", "question": "What budget?"}
    ]
    assert [c["category"] for c in last["by_category"]] == ["extraction", "abstention"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    vault = tmp_path / "vault"
    home.mkdir()
    (home / "config.yaml").write_text(
        f"vault: {vault}\n"
        "models:\n  main: {provider: anthropic, model: x, api_key_env: ANTHROPIC_KEY}\n"
        "orchestrator:\n  model: main\n  agents_dirs: []\n",
        encoding="utf-8",
    )
    Vault(vault).init()
    (vault / "wiki/platforms").mkdir(parents=True, exist_ok=True)
    (vault / "wiki/platforms/tidepool.md").write_text(
        PAGES["tidepool"], encoding="utf-8"
    )
    model = ScriptedChatModel()
    monkeypatch.setenv("FATHOM_HOME", str(home))
    monkeypatch.delenv("ANTHROPIC_KEY", raising=False)
    monkeypatch.setattr(models, "MODEL_OVERRIDE", lambda name: model)
    return home, model


def test_cli_check_and_errors(env):
    r = runner.invoke(app, ["eval", "--check"])
    assert r.exit_code == 1 and "no question file" in r.output
    r = runner.invoke(app, ["eval", "--demo", "--check"])
    assert r.exit_code == 0 and "9 questions, all valid" in r.output
    r = runner.invoke(app, ["eval", "--demo", "--only", "nope", "--check"])
    assert r.exit_code == 1 and "unknown question id: nope" in r.output


def test_cli_runs_the_questions(env):
    home, model = env
    (home / "evals.yaml").write_text(
        "- {id: lead, category: extraction, question: 'Who leads Tidepool?', "
        "expect: [Lena Fischer], cite: [tidepool]}\n"
        "- {id: none, category: abstention, question: 'What is the 2028 budget?'}\n",
        encoding="utf-8",
    )
    model.script = [
        AIMessage("Lena Fischer is the tech lead [[tidepool]]."),
        AIMessage("It is 4 million."),
    ]
    r = runner.invoke(app, ["eval"])
    assert r.exit_code == 1, r.output  # a failed question: a script can tell
    assert "pass  lead [extraction]" in r.output
    assert "FAIL  none [abstention] (abstained)" in r.output
    assert "Passed 1 of 2" in r.output
    saved = list((home / "evals").glob("*.json"))
    assert len(saved) == 1
    data = json.loads(saved[0].read_text())
    assert data["passed"] == 1 and data["results"][0]["answer"].startswith("Lena")
    r = runner.invoke(app, ["health", "--weeks", "0"])
    assert "Last evaluation" in r.output and "passed 1 of 2" in r.output
    model.script = [AIMessage("Lena Fischer is the tech lead [[tidepool]].")]
    r = runner.invoke(app, ["eval", "--only", "lead"])
    assert r.exit_code == 0, r.output

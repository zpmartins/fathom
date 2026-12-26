"""Functional and technical analysis of repositories (F-027). Offline."""

# ruff: noqa: F811
from __future__ import annotations

import json
import re
import subprocess
from collections import Counter

import pytest
from fastapi.testclient import TestClient
from test_code import (
    FILES,
    git,
    masked,
    rc,
    vault,  # noqa: F401
    write,
)
from test_code import repo as _repo  # noqa: F401
from test_mcp_agents import fathom_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import code
from fathom.core import code_analysis as ca
from fathom.core.config import load_config
from fathom.core.health import link_report
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault
from fathom.web.app import create_app

runner = CliRunner()
TOKEN = "test-token-123456"

PLATFORM = """---
type: platform
title: Billing
technologies: [FastAPI, Stripe, Kafka]
connects_to: []
---
# Billing

Design: [[billing-design]].
"""

DESIGN = """---
type: source
title: Billing design
---
# Billing design

- BIL-7: charge a card for each invoice.
- BIL-9: invoices as PDF.
- BIL-12: refunds by email.
- The API: `GET /invoices` lists invoices; `POST /invoices/:id` updates one.
"""


@pytest.fixture
def repo(_repo):
    """The F-026 billing repository, with two more commits."""
    r = _repo
    write(
        r,
        {
            "src/billing/payments/charge.py": FILES["src/billing/payments/charge.py"]
            + "\n\ndef refund():\n    pass\n",
            "api/openapi.yaml": (
                "openapi: 3.0.0\npaths:\n  /invoices:\n    get: {}\n"
                "  /invoices/{invoice_id}:\n    post: {}\n"
                "  /refunds/{refund_id}:\n    get: {}\n"
            ),
        },
    )
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "fix rounding", author="Joao Reis", days_ago=10)
    write(
        r,
        {
            "src/billing/invoices/model.py": FILES["src/billing/invoices/model.py"]
            + "\n\ndef pdf():\n    pass\n",
            "src/billing/payments/charge.py": FILES["src/billing/payments/charge.py"]
            + "\n\ndef refund():\n    return 1\n",
            "tests/test_model.py": "from billing.invoices.model import Invoice\n",
        },
    )
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "BIL-9 invoice pdf", days_ago=5)
    return r


def seed_wiki(v: Vault) -> None:
    write(
        v.root,
        {
            "wiki/platforms/billing.md": PLATFORM,
            "wiki/sources/billing-design.md": DESIGN,
            "wiki/people/ana-silva.md": "---\ntype: person\ntitle: Ana Silva\n---\n# Ana\n",
        },
    )
    v.commit("wiki")


# -- pure functions ------------------------------------------------------------


def test_dependency_specs():
    py = ca.dependency_specs(
        "pyproject.toml",
        '[project]\ndependencies = ["fastapi>=0.1", "stripe[async]==7", "x; python_version<\'3\'"]\n'
        '[tool.poetry.dependencies]\npython = "^3.11"\nrich = {version = "^13"}\n',
    )
    assert py == {"fastapi": ">=0.1", "stripe": "==7", "x": "", "rich": "^13"}
    assert ca.dependency_specs("requirements.txt", "a==1\n# c\n-e .\nb\n") == {
        "a": "==1",
        "b": "",
    }
    assert ca.dependency_specs(
        "web/package.json", '{"dependencies": {"react": "^18"}}'
    ) == {"react": "^18"}
    assert ca.dependency_specs(
        "go.mod", "module x\nrequire (\n\tgithub.com/a/b v1.2.3\n)\n"
    ) == {"github.com/a/b": "v1.2.3"}
    assert ca.dependency_specs("Cargo.toml", '[dependencies]\nserde = "1"\n') == {
        "serde": "1"
    }
    pom = (
        "<project><dependency><artifactId>guava</artifactId><version>33</version>"
        "</dependency></project>"
    )
    assert ca.dependency_specs("pom.xml", pom) == {"guava": "33"}
    assert ca.dependency_specs("pyproject.toml", "not = [toml") == {}
    # repository text is inert here too
    assert "[[" not in json.dumps(
        ca.dependency_specs("requirements.txt", "[[evil]]==1\n")
    )


def test_bus_factor_and_cycles():
    assert ca.bus_factor(Counter()) == 0
    assert ca.bus_factor(Counter({"a": 9, "b": 1})) == 1
    assert ca.bus_factor(Counter({"a": 5, "b": 5})) == 2
    assert ca.bus_factor(Counter({"a": 3, "b": 3, "c": 3})) == 2
    graph = {"a": {"b"}, "b": {"c"}, "c": {"a"}, "d": {"a", "x"}, "e": set()}
    assert ca.cycles(graph) == [["a", "b", "c"]]
    assert ca.cycles({"a": {"b"}, "b": set()}) == []


def test_paths_match_with_any_parameter_style():
    docs = ca._norm_path("see `POST /invoices/:id` and GET /refunds/{rid}/lines")
    assert ca._norm_path("/invoices/{invoice_id}") in docs
    assert ca._norm_path("/refunds/{refund_id}/lines") in docs
    assert ca._norm_path("/refunds") in docs  # a prefix is documented too
    assert ca._norm_path("/payments/{x}") not in docs


# -- the analysis of a synced repository ------------------------------------------


def test_sync_writes_the_analysis(tmp_path, repo, vault):
    seed_wiki(vault)
    home = tmp_path / "home"
    res = code.sync_repo(home, vault, "billing", rc(repo), mask=masked)
    assert res.analysis
    rel = "wiki/code/billing/billing-analysis.md"
    assert rel in res.written and rel in res.explain
    text = (vault.root / rel).read_text()
    assert "type: code-analysis" in text and "## Reading it" in text
    assert "<!-- code-analysis:start -->" in text and "## Findings" in text
    assert (
        "Analysis: [[billing-analysis]]"
        in (vault.root / "wiki/code/billing/billing-repo.md").read_text()
    )
    assert not vault.is_dirty()

    snap = code.load_state(home, "billing")["analysis"]
    assert snap["version"] == ca.SNAPSHOT_VERSION
    assert snap["dependencies"]["Python"]["fastapi"] == ">=0.1"
    assert snap["cycles"] == [["src/billing/invoices", "src/billing/payments"]]
    assert snap["tests"] == ["tests"]
    # tests/test_model.py imports invoices; nothing imports payments
    assert "src/billing/invoices" not in snap["untested"]
    assert "src/billing/payments" in snap["untested"]
    hot = {h["file"]: h for h in snap["hotspots"]}
    assert set(hot) == {
        "src/billing/payments/charge.py",
        "src/billing/invoices/model.py",
    }  # changed 3 and 2 times; the rest once
    assert hot["src/billing/payments/charge.py"]["commits"] == 3
    assert hot["src/billing/payments/charge.py"]["authors"] == 2
    assert snap["hotspots"][0]["file"] == "src/billing/payments/charge.py"
    know = {k["module"]: k for k in snap["knowledge"]}
    assert know["src/billing/payments"]["bus_factor"] == 1
    assert know["src/billing/payments"]["share"] == round(2 / 3, 2)
    assert know["src/billing/invoices"]["share"] == 1.0
    assert (
        know["src/billing/invoices"]["risk"]
        and not know["src/billing/payments"]["risk"]
    )
    assert "tests" not in know
    assert snap["keyless"] == {
        "commits": 1,
        "total": 3,
        "modules": {"src/billing/payments": 1},
    }
    assert snap["work_items"]["BIL-9"]["modules"] == [
        "src/billing/invoices",
        "src/billing/payments",
        "tests",
    ]

    r = ca.report(home, vault.root, "billing", rc(repo), {"billing": rc(repo)})
    f = r["functional"]
    assert "billing-design" in f["corpus"] and "billing" in f["corpus"]
    assert [x["key"] for x in f["no_code"]] == ["BIL-12"]
    assert f["no_code"][0]["pages"] == ["billing-design"]
    assert [u["operation"] for u in f["undocumented"]] == ["GET /refunds/{refund_id}"]
    assert f["documented"] == 2  # GET /invoices and POST /invoices/{invoice_id}
    assert [t["key"] for t in f["trace"]] == ["BIL-9", "BIL-7"]
    assert f["trace"][0]["pages"] == ["billing-design"]
    assert f["keyless_commits"] == 1 and f["commits"] == 3
    assert f["keyless_modules"] == []  # payments also changed for BIL-7 and BIL-9
    d = r["drift"]
    assert d["technologies_missing"] == ["Kafka"]  # FastAPI and Stripe are used
    assert not ca._tech_found(
        "Go", {"languages": {}, "dependencies": {"P": {"django": ""}}}
    )
    assert d["cycles"] == snap["cycles"]
    assert r["people"] == {"Ana Silva": "ana-silva"}

    block = ca.render(r)
    assert "BIL-12: named in [[billing-design]]" in block
    assert "`GET /refunds/{refund_id}`" in block
    assert "Kafka is listed on [[billing]]" in block
    assert (
        "Import cycle: [[billing-mod-src-billing-invoices|src/billing/invoices]]"
        in block
    )
    assert "[[ana-silva]] (100%)" in block
    # table cells hold no [[a|b]] alias: its pipe would split the cell
    for line in block.splitlines():
        if line.startswith("|"):
            assert not re.search(r"\[\[[^\]]*\|", line), line
    assert "TOPSECRET" not in text


def test_analysis_follows_the_wiki(tmp_path, repo, vault):
    seed_wiki(vault)
    home = tmp_path / "home"
    code.sync_repo(home, vault, "billing", rc(repo), mask=masked)
    # nothing new: a second sync and an analysis change nothing
    again = code.sync_repo(home, vault, "billing", rc(repo), mask=masked)
    assert again.unchanged and again.commit is None and not again.analysis
    r, commit = ca.analyse_repo(home, vault, "billing", rc(repo), {"billing": rc(repo)})
    assert commit is None and r["functional"]["no_code"][0]["key"] == "BIL-12"
    # the owner documents refunds and names a new work item: no commit needed
    write(
        vault.root,
        {
            "wiki/sources/refunds.md": (
                "---\ntype: source\nplatforms: ['[[billing]]']\n---\n"
                "# Refunds\n\nBIL-15: `GET /refunds/{id}` returns one refund.\n"
            )
        },
    )
    vault.commit("refunds")
    res = code.sync_repo(home, vault, "billing", rc(repo), mask=masked)
    assert res.unchanged and res.analysis and res.commit
    text = (vault.root / "wiki/code/billing/billing-analysis.md").read_text()
    assert "BIL-15: named in [[refunds]]" in text
    assert "`GET /refunds/{refund_id}`" not in text
    assert "code-analysis | billing at" in (vault.root / "wiki/log.md").read_text()
    assert not vault.is_dirty()


def test_owner_reading_is_kept_and_a_broken_block_rolls_back(tmp_path, repo, vault):
    seed_wiki(vault)
    home = tmp_path / "home"
    code.sync_repo(home, vault, "billing", rc(repo), mask=masked)
    page = vault.root / "wiki/code/billing/billing-analysis.md"
    page.write_text(
        page.read_text().replace(
            "(Not read yet: the code-analyst agent or you write what matters here.)",
            "Payments is the risk: one cycle, no tests.",
        )
    )
    vault.commit("my reading")
    write(vault.root, {"wiki/sources/more.md": "# More\n\nBIL-20 for [[billing]].\n"})
    vault.commit("more")
    _, commit = ca.analyse_repo(home, vault, "billing", rc(repo), {"billing": rc(repo)})
    assert commit
    text = page.read_text()
    assert "Payments is the risk" in text and "BIL-20" in text

    page.write_text(text.replace("<!-- code-analysis:end -->", ""))
    vault.commit("broken")
    write(vault.root, {"wiki/sources/more.md": "# More\n\nBIL-21 for [[billing]].\n"})
    vault.commit("more again")
    log = (vault.root / "wiki/log.md").read_text()
    with pytest.raises(code.CodeError):
        ca.analyse_repo(home, vault, "billing", rc(repo), {"billing": rc(repo)})
    assert (vault.root / "wiki/log.md").read_text() == log
    assert not vault.is_dirty()


def test_an_old_sync_is_read_again(tmp_path, repo, vault):
    seed_wiki(vault)
    home = tmp_path / "home"
    code.sync_repo(home, vault, "billing", rc(repo), mask=masked)
    state = code.load_state(home, "billing")
    del state["analysis"]  # as F-026 left it
    code._save_state(home, "billing", state)
    with pytest.raises(code.CodeError, match="--full"):
        ca.report(home, vault.root, "billing", rc(repo), {"billing": rc(repo)})
    res = code.sync_repo(home, vault, "billing", rc(repo), mask=masked)
    assert not res.unchanged
    assert code.load_state(home, "billing")["analysis"]["sha"] == res.sha


def test_across_repositories(tmp_path, repo, vault):
    seed_wiki(vault)
    write(
        vault.root,
        {
            "wiki/platforms/ledger.md": "---\ntype: platform\nconnects_to: []\n---\n# L\n"
        },
    )
    vault.commit("ledger")
    other = tmp_path / "ledger"
    other.mkdir()
    git(other, "init", "-q", "-b", "main")
    write(
        other,
        {
            "pyproject.toml": (
                '[project]\nname = "ledger"\n'
                'dependencies = ["Billing>=2", "fastapi==0.110", "pydantic"]\n'
            ),
            "src/ledger/book.py": "def post():\n    pass\n",
        },
    )
    git(other, "add", "-A")
    git(other, "commit", "-q", "-m", "LED-1 first")
    home = tmp_path / "home"
    repos = {"billing": rc(repo), "ledger": rc(other, platform="ledger")}
    code.sync_repo(home, vault, "billing", repos["billing"], all_repos=repos)
    code.sync_repo(home, vault, "ledger", repos["ledger"], all_repos=repos)
    r = ca.report(home, vault.root, "ledger", repos["ledger"], repos)
    assert r["drift"]["unmapped"] == [
        {"repository": "billing", "package": "billing", "platform": "billing"}
    ]
    shared = {row["name"]: row for row in r["dependencies"]}
    assert shared["fastapi"]["specs"] == {"billing": ">=0.1", "ledger": "==0.110"}
    assert shared["fastapi"]["differs"] is True
    assert shared["pydantic"]["differs"] is False
    # the map says so: no drift
    write(
        vault.root,
        {
            "wiki/platforms/ledger.md": (
                "---\ntype: platform\nconnects_to: ['[[billing]]']\n---\n# L\n"
            )
        },
    )
    r = ca.report(home, vault.root, "ledger", repos["ledger"], repos)
    assert r["drift"]["unmapped"] == []
    # billing's own report lists the shared library too
    rb = ca.report(home, vault.root, "billing", repos["billing"], repos)
    assert "fastapi" in {row["name"] for row in rb["dependencies"]}


def test_no_platform_no_specification(tmp_path, repo, vault):
    home = tmp_path / "home"
    code.sync_repo(home, vault, "billing", rc(repo, platform=None), mask=masked)
    text = (vault.root / "wiki/code/billing/billing-analysis.md").read_text()
    assert "No platform is bound" in text
    assert "platforms:" not in text.split("---")[1]


def test_health_needs_no_index_line_for_the_analysis(tmp_path, repo, vault):
    seed_wiki(vault)
    code.sync_repo(tmp_path / "home", vault, "billing", rc(repo), mask=masked)
    texts = {
        p.relative_to(vault.root).as_posix(): p.read_text()
        for p in (vault.root / "wiki").rglob("*.md")
    }
    assert "billing-analysis" not in link_report(texts, []).not_in_index


# -- tool, CLI and API -------------------------------------------------------------


def _bound(env, repo):
    seed_wiki(Vault(env.vault))
    code.bind_repo(env.home, "billing", repo, platform="billing")
    code.sync_all(env.home, load_config(env.home))


def test_tool(fathom_env, repo):
    env = fathom_env
    tools = make_core_tools(Vault(env.vault), home=env.home)
    assert tools["code_analysis"].invoke({"repo": "nope"}).startswith("Error")
    _bound(env, repo)
    out = tools["code_analysis"].invoke({"repo": "billing"})
    assert out.startswith("# billing: analysis") and "BIL-12" in out


def test_cli(fathom_env, repo):
    env = fathom_env
    assert runner.invoke(app, ["code", "analyse"]).exit_code == 1  # none bound
    _bound(env, repo)
    r = runner.invoke(app, ["code", "analyse"])
    assert r.exit_code == 0, r.output
    assert (
        "billing: 1 work items with no commit" in r.output and "(unchanged)" in r.output
    )
    r = runner.invoke(app, ["code", "analyze", "--json"])
    data = json.loads(r.output)
    assert data["reports"][0]["functional"]["no_code"][0]["key"] == "BIL-12"
    assert runner.invoke(app, ["code", "analyse", "ghost"]).exit_code == 1


def test_api(fathom_env, repo):
    env = fathom_env
    _bound(env, repo)
    with TestClient(create_app(env.home, TOKEN)) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        rows = c.get("/api/code/analysis", params={"platform": "billing"}).json()[
            "repos"
        ]
        assert [x["repository"] for x in rows] == ["billing"]
        assert rows[0]["path"] == "wiki/code/billing/billing-analysis.md"
        assert rows[0]["report"]["functional"]["no_code"][0]["key"] == "BIL-12"
        assert c.get("/api/code/analysis", params={"platform": "x"}).json() == {
            "repos": []
        }
        head = ["git", "-C", str(env.vault), "rev-parse", "HEAD"]
        before = subprocess.run(head, check=True, capture_output=True, text=True).stdout
        assert c.get("/api/code/analysis").status_code == 200
        after = subprocess.run(head, check=True, capture_output=True, text=True).stdout
        assert before == after  # read-only
        assert (
            c.get("/api/code/analysis", headers={"Authorization": ""}).status_code
            == 401
        )

"""Graph- and time-aware ranking of search results (F-031). Offline, no model."""

from __future__ import annotations

from datetime import date

import pytest
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core.config import load_config
from fathom.core.search.keyword import PageHit, keyword_search
from fathom.core.search.rerank import (
    RankCfg,
    freshness,
    rank_cfg,
    ranked_keyword_search,
    rerank,
)
from fathom.core.vault import Vault

runner = CliRunner()
TODAY = date(2026, 12, 15)


def page(kind: str, title: str, body: str, day: str) -> str:
    return (
        f"---\ntype: {kind}\ntitle: {title}\nupdated: {day}\n---\n# {title}\n\n{body}\n"
    )


# "ledger" is on billing, on the two pages around it, and in passing on an
# unrelated page. "stripe" (linked from both, no "ledger") sits in the middle.
PAGES = {
    "wiki/platforms/billing.md": page(
        "platform", "Billing", "The ledger. See [[stripe]] and [[ana]].", "2026-12-10"
    ),
    "wiki/people/ana.md": page(
        "person",
        "Ana",
        "Owns the ledger with [[billing]] and [[stripe]].",
        "2026-06-01",
    ),
    "wiki/concepts/stripe.md": page(
        "concept",
        "Stripe",
        "Payments provider for [[billing]] and [[ana]].",
        "2026-11-01",
    ),
    "wiki/concepts/ledger-history.md": page(
        "concept",
        "Ledger history",
        "The ledger in 2019, before [[billing]].",
        "2019-01-01",
    ),
    "wiki/concepts/garden.md": page(
        "concept", "Garden", "A ledger of plants. See [[roses]].", "2026-12-14"
    ),
    "wiki/concepts/roses.md": page(
        "concept", "Roses", "In the [[garden]].", "2026-12-14"
    ),
}


@pytest.fixture
def vault(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.yaml").write_text(
        f"vault: {tmp_path / 'vault'}\n"
        "models:\n  main: {provider: anthropic, model: x}\n"
        "orchestrator:\n  model: main\n"
        "search:\n  embedding_profile: null\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("FATHOM_HOME", str(home))
    monkeypatch.delenv("FATHOM_VAULT", raising=False)
    v = Vault(tmp_path / "vault")
    v.init()
    for rel, text in PAGES.items():
        p = v.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    v.commit("seed")
    return v


def stems(hits: list[PageHit]) -> list[str]:
    return [h.stem for h in hits]


def test_the_graph_lifts_linked_pages_and_adds_their_centre(vault):
    found = keyword_search(vault, "ledger", 50)
    assert set(stems(found)) == {"billing", "ana", "ledger-history", "garden"}
    ranked = rerank(vault, found, 10, cfg=RankCfg(0.5, 0.0, 90), today=TODAY)
    order = stems(ranked)
    # the cluster around billing comes before the page that only says the word
    assert order.index("billing") < order.index("garden")
    assert order.index("ana") < order.index("garden")
    # stripe matched nothing but the hits link to it: added, after them, with why
    stripe = next(h for h in ranked if h.stem == "stripe")
    assert stripe.snippet.startswith("linked to [[")
    assert order.index("stripe") > order.index("billing")


def test_words_only_and_no_expansion_with_a_filter(vault):
    found = keyword_search(vault, "ledger", 50)
    plain = rerank(vault, found, 10, cfg=RankCfg(0.0, 0.0, 90), today=TODAY)
    assert stems(plain) == stems(found)
    filtered = rerank(vault, found, 10, cfg=RankCfg(0.5, 0.0, 90), expand=False)
    assert "stripe" not in stems(filtered)


def test_until_and_recent(vault):
    found = keyword_search(vault, "ledger", 50)
    old = rerank(vault, found, 10, until="2020-01-01", today=TODAY)
    assert stems(old) == ["ledger-history"]
    newest = rerank(
        vault, found, 10, cfg=RankCfg(0.0, 0.0, 30), recent=True, today=TODAY
    )
    assert stems(newest)[0] == "garden"  # dated the day before
    assert stems(newest)[-1] == "ledger-history"


def test_freshness_halves():
    assert freshness(TODAY, TODAY, 90) == 1.0
    assert freshness(date(2026, 9, 16), TODAY, 90) == pytest.approx(0.5)
    assert freshness(None, TODAY, 90) == 0.0


def test_settings_and_keyword_path(vault):
    cfg = load_config(vault.root.parent / "home")
    assert rank_cfg(cfg) == RankCfg(0.3, 0.1, 90)
    hits = ranked_keyword_search(vault, "ledger", 3, until="2026-12-31")
    assert len(hits) == 3
    assert "stripe" not in stems(
        ranked_keyword_search(vault, "ledger", 10, type="concept")
    )


def test_a_broken_graph_file_is_rebuilt(vault):
    (vault.root / "graph").mkdir(exist_ok=True)
    (vault.root / "graph" / "graph.json").write_text("{broken")
    found = keyword_search(vault, "ledger", 50)
    assert "stripe" in stems(rerank(vault, found, 10, cfg=RankCfg(0.5, 0.0, 90)))


def test_cli_until_and_recent(vault):
    r = runner.invoke(app, ["search", "ledger", "--until", "2020-01-01"])
    assert r.exit_code == 0, r.output
    assert "[[ledger-history]]" in r.output and "[[garden]]" not in r.output
    r = runner.invoke(app, ["search", "ledger", "--recent", "--limit", "1"])
    assert r.exit_code == 0, r.output
    assert "[[garden]]" in r.output or "[[billing]]" in r.output

from __future__ import annotations

import shutil

import pytest
from fakes import KeywordEmbeddings

from fathom.core import models
from fathom.core.search.indexer import Indexer, open_indexer
from fathom.core.search.keyword import keyword_search
from fathom.core.search.store import SqliteVecStore
from fathom.core.vault import Vault

PAGES = {
    "wiki/funding-reduction.md": (
        "---\ntype: decision\ntitle: Funding reduction\ninitiatives: ['[[Atlas]]']\n"
        "date: 2026-03-10\n---\n# Funding reduction\n\nFunding reduction for Atlas.\n\n"
        "## Impact\n\nTeam shrinks.\n"
    ),
    "wiki/ana-silva.md": (
        "---\ntype: person\ntitle: Ana Silva\ndate: 2026-01-05\n---\n"
        "# Ana Silva\n\nPlatform lead, hiring owner.\n"
    ),
    "wiki/atlas.md": (
        "---\ntype: initiative\ntitle: Atlas\ndate: 2026-02-01\n---\n"
        "# Atlas\n\nAtlas project overview and risk list.\n"
    ),
    "wiki/kickoff.md": (
        "---\ntype: meeting\ntitle: Kickoff\nattendees: ['[[João Costa]]']\n"
        "initiatives: ['[[Atlas]]']\ndate: 2026-04-02\n---\n# Kickoff\n\n"
        "Meeting about hiring headcount.\n"
    ),
    "wiki/risk-log.md": (
        "---\ntype: page\ntitle: Risk log\ndate: 2025-06-01\n---\n# Risk log\n\n"
        "Worry about the cost.\n"
    ),
    "wiki/log.md": "# Log\n\n## [2026-01-01] init | x\nnothing\n",
    "raw/email/2026-05-01-note.md": "---\ntitle: Note\n---\nmeeting note\n",
}


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    for rel, text in PAGES.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return Vault(root)


@pytest.fixture
def fake():
    return KeywordEmbeddings()


def make(vault, fake, model_id="m@", **kw):
    store = SqliteVecStore(vault.root / ".index" / "index.sqlite")
    return Indexer(vault, store, fake, model_id, **kw)


@pytest.fixture
def idx(vault, fake):
    i = make(vault, fake)
    rep = i.sync()
    assert rep.error is None and rep.rebuilt
    return i


def test_sync_skips_log_and_indexes_raw(idx):
    paths = set(idx.store.stored())
    assert "wiki/log.md" not in paths
    assert "raw/email/2026-05-01-note.md" in paths
    assert len(paths) == 6


def test_resync_is_noop(idx, fake):
    fake.calls.clear()
    rep = idx.sync()
    assert (rep.files_indexed, rep.chunks_embedded, rep.rebuilt) == (0, 0, False)
    assert fake.calls == []


def test_no_change_sync_makes_zero_embed_calls(idx, fake, monkeypatch):
    queries = []
    monkeypatch.setattr(fake, "embed_query", lambda t: queries.append(t) or [0.0])
    fake.calls.clear()
    idx.sync()
    assert fake.calls == [] and queries == []


def test_metadata_only_edit_reindexes_without_embedding(vault, idx, fake):
    p = vault.root / "wiki/risk-log.md"
    assert not idx.search("cost", initiative="zeta").hits
    p.write_text(
        p.read_text().replace(
            "date: 2025-06-01", "date: 2025-06-01\ninitiatives: ['[[Zeta]]']"
        )
    )
    fake.calls.clear()
    rep = idx.sync()
    assert rep.files_indexed == 1 and rep.chunks_embedded == 0
    assert fake.calls == []
    assert {h.stem for h in idx.search("cost", initiative="zeta").hits} == {"risk-log"}


def test_reindex_from_scratch_gives_same_results(vault, fake, idx):
    r1 = idx.search("budget")
    idx.store.close()
    shutil.rmtree(vault.root / ".index")
    new = make(vault, fake)
    assert new.sync().error is None
    r2 = new.search("budget")
    assert [h.path for h in r1.hits] == [h.path for h in r2.hits]
    assert r1.hits and r1.mode == "hybrid"


def test_synonym_query_found_where_keyword_misses(vault, idx):
    res = idx.search("budget cut")
    assert res.mode == "hybrid"
    assert res.hits[0].stem == "funding-reduction"
    assert keyword_search(vault, "budget cut", 10) == []


def test_edit_one_page_reembeds_only_its_changed_chunks(vault, idx, fake):
    p = vault.root / "wiki/funding-reduction.md"
    p.write_text(p.read_text().replace("Team shrinks.", "Team shrinks a lot."))
    fake.calls.clear()
    rep = idx.sync()
    texts = [t for batch in fake.calls for t in batch]
    assert rep.files_indexed == 1 and rep.chunks_embedded == 1
    assert texts and all("Team shrinks a lot" in t for t in texts)
    assert not any("Funding reduction for Atlas" in t for t in texts)


def test_deleted_and_renamed_page_removed_from_index(vault, idx):
    (vault.root / "wiki/atlas.md").unlink()
    (vault.root / "wiki/ana-silva.md").rename(vault.root / "wiki/ana.md")
    rep = idx.sync()
    assert rep.files_removed == 2
    paths = set(idx.store.stored())
    assert "wiki/atlas.md" not in paths and "wiki/ana-silva.md" not in paths
    assert "wiki/ana.md" in paths


def test_model_change_triggers_rebuild(vault, fake, idx):
    idx.store.close()
    other = make(vault, fake, model_id="b@")
    rep = other.sync()
    assert rep.rebuilt and other.store.meta()["model_id"] == "b@"


def test_dim_change_triggers_rebuild(vault, fake, idx):
    class Wide(KeywordEmbeddings):
        def _vec(self, text):
            return [*super()._vec(text), 0.5]

    idx.store.close()
    other = make(vault, Wide())
    assert other.sync().rebuilt is False  # nothing to embed: no probe
    page = vault.root / "wiki/atlas.md"
    page.write_text(page.read_text() + "\nMore about risk.\n")
    rep = other.sync()
    assert rep.error is None and rep.rebuilt
    assert other.store.meta()["dim"] == str(len(KeywordEmbeddings.GROUPS) + 2)
    assert other.search("budget").mode == "hybrid"


def test_full_rebuild_flag(idx):
    assert idx.sync(full=True).rebuilt


def test_filters(idx):
    assert {h.stem for h in idx.search("hiring", type="meeting").hits} == {"kickoff"}
    assert {h.stem for h in idx.search("atlas", initiative="atlas").hits} == {
        "atlas",
        "funding-reduction",
        "kickoff",
    }
    assert {h.stem for h in idx.search("hiring", person="Joao").hits} == {"kickoff"}
    got = {h.stem for h in idx.search("budget risk", since="2026-01-01").hits}
    assert "risk-log" not in got and got
    assert {h.path for h in idx.search("meeting", layer="raw").hits} == {
        "raw/email/2026-05-01-note.md"
    }


def test_odd_queries_do_not_error(idx):
    for q in ['"', "*", "NEAR", "-", "a OR b", "o'neil", "João", "'; drop table x; --"]:
        idx.search(q)


def test_unreachable_embeddings_fall_back(vault, fake):
    fake.fail = True
    i = make(vault, fake)
    rep = i.sync()
    assert rep.error and rep.error.startswith("embedding")
    assert "\n" not in rep.error
    assert i.store.count() == 0
    res = i.search("funding")
    assert res.mode == "keyword" and "keyword" in res.note
    assert res.hits


def test_query_embedding_failure_falls_back(idx, fake):
    fake.fail = True
    res = idx.search("budget")
    assert res.mode == "keyword"
    assert res.note.startswith("embedding failed:") and "keyword" in res.note


def test_no_embedding_profile_falls_back(vault):
    store = SqliteVecStore(vault.root / ".index" / "index.sqlite")
    i = Indexer(vault, store, None, None, config_error="no profile 'x'")
    rep = i.sync()
    assert rep.error and rep.error.startswith("embedding")
    res = i.search("funding")
    assert res.mode == "keyword" and "no profile 'x'" in res.note
    assert res.hits[0].stem == "funding-reduction"


def test_empty_index_note(vault, fake):
    res = make(vault, fake).search("budget")
    assert res.mode == "keyword" and "index is empty" in res.note


def test_stale_model_index_falls_back(vault, fake, idx):
    idx.store.close()
    other = make(vault, fake, model_id="b@")
    assert other.search("budget").mode == "keyword"


def test_related_excludes_self_and_ranks_similar(idx):
    res = idx.related("wiki/funding-reduction.md")
    stems = [h.stem for h in res.hits]
    assert "funding-reduction" not in stems and stems
    by_stem = idx.related("funding-reduction")
    assert [h.path for h in by_stem.hits] == [h.path for h in res.hits]
    assert len(stems) == len(set(stems))
    assert idx.related("nope").hits == [] and idx.related("nope").note


def test_near_duplicates_threshold(vault, fake):
    for n in ("a", "b"):
        (vault.root / f"wiki/dup-{n}.md").write_text(
            "---\ntype: decision\n---\nbudget cut reduction\n"
        )
    i = make(vault, fake)
    i.sync()
    pairs = i.near_duplicates("decision", 0.95)
    assert ("dup-a", "dup-b") in [(a, b) for a, b, _ in pairs]
    assert all(s >= 0.95 for _, _, s in pairs)
    assert i.near_duplicates("decision", 1.01) == []
    assert i.near_duplicates("person", 0.5) == []


def test_open_indexer_config_error(vault, tmp_path, monkeypatch):
    monkeypatch.setattr(models, "EMBEDDINGS_OVERRIDE", None)
    from fathom.core.config import FathomConfig
    from fathom.core.secrets import Secrets

    i = open_indexer(FathomConfig(), vault, Secrets(tmp_path))
    assert i.embeddings is None
    assert i.search("funding").mode == "keyword"


def test_open_indexer_survives_store_failure(vault, tmp_path, monkeypatch):
    import fathom.core.search.store as store_mod
    from fathom.core.config import FathomConfig
    from fathom.core.secrets import Secrets

    def boom(self, db_path):
        raise OSError("cannot create .index")

    monkeypatch.setattr(models, "EMBEDDINGS_OVERRIDE", lambda name: KeywordEmbeddings())
    monkeypatch.setattr(store_mod.SqliteVecStore, "__init__", boom)
    cfg = FathomConfig()
    cfg.search.embedding_profile = "embedding"
    i = open_indexer(cfg, vault, Secrets(tmp_path))
    res = i.search("funding")
    assert res.mode == "keyword" and res.hits
    assert "index unavailable" in res.note and "cannot create .index" in res.note
    rep = i.sync()
    assert rep.error and rep.error.startswith("index unavailable")
    assert i.related("funding-reduction").hits == []
    assert i.near_duplicates("decision") == []


def test_search_platform_filter(vault, fake):
    for name, extra in (("a", "platforms: ['[[Billing]]']"), ("b", "")):
        (vault.root / f"wiki/{name}.md").write_text(
            f"---\ntype: page\ntitle: {name}\n{extra}\n---\n# {name}\n\nxylophone\n"
        )
    i = make(vault, fake)
    i.sync()
    assert {h.stem for h in i.search("xylophone", platform="billing").hits} == {"a"}
    kw = keyword_search(vault, "xylophone", 10, platform="Billing")
    assert {h.stem for h in kw} == {"a"}


def test_old_schema_index_rebuilds(vault, fake):
    import sqlite3

    i = make(vault, fake)
    i.sync()
    i.store.close()
    db = sqlite3.connect(vault.root / ".index" / "index.sqlite")
    db.execute("update meta set value = '1' where key = 'schema'")
    db.commit()
    db.close()
    j = make(vault, fake)
    assert j.search("budget").mode == "keyword"
    rep = j.sync()
    assert rep.rebuilt and rep.error is None
    assert j.search("budget").mode == "hybrid"


def test_filters_resolve_title_links_to_stems(vault, fake):
    pages = {
        "wiki/initiatives/cloud-migration.md": (
            "---\ntype: initiative\ntitle: Cloud migration\n---\n# Cloud migration\n\nzebra\n"
        ),
        "wiki/platforms/billing.md": (
            "---\ntype: platform\ntitle: Billing Core\n---\n# Billing Core\n\nzebra\n"
        ),
        "wiki/meet.md": (
            "---\ntype: meeting\ntitle: Meet\ninitiatives: ['[[Cloud migration]]']\n"
            "platforms: ['[[Billing Core]]']\n---\n# Meet\n\nzebra\n"
        ),
        "wiki/other.md": "---\ntype: page\ntitle: Other\n---\n# Other\n\nzebra\n",
    }
    for rel, text in pages.items():
        p = vault.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    i = make(vault, fake)
    i.sync()
    want_i = {"cloud-migration", "meet"}
    want_p = {"billing", "meet"}
    for name in ("cloud-migration", "Cloud migration", "[[cloud-migration]]"):
        assert {h.stem for h in i.search("zebra", initiative=name).hits} == want_i
        kw = keyword_search(vault, "zebra", 10, initiative=name)
        assert {h.stem for h in kw} == want_i
    for name in ("billing", "Billing Core"):
        assert {h.stem for h in i.search("zebra", platform=name).hits} == want_p
        kw = keyword_search(vault, "zebra", 10, platform=name)
        assert {h.stem for h in kw} == want_p

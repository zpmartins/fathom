from __future__ import annotations

from fathom.core.search.chunks import Chunk
from fathom.core.search.store import SCHEMA_VERSION, SqliteVecStore, unpack


def mk(path: str, n: int, text: str, **kw) -> Chunk:
    return Chunk(
        key=f"{path}#{n}",
        path=path,
        layer="wiki",
        type="page",
        title=kw.get("title", "T"),
        heading="",
        text=text,
        initiatives=kw.get("initiatives", ()),
        platforms=kw.get("platforms", ()),
        people=kw.get("people", ()),
        date="2026-01-01",
        hash=f"h-{path}-{n}-{text}",
    )


def new_store(tmp_path, dim=4):
    s = SqliteVecStore(tmp_path / ".index" / "index.sqlite")
    s.reset("m@", dim)
    return s


def test_reset_and_meta(tmp_path):
    s = SqliteVecStore(tmp_path / ".index" / "index.sqlite")
    assert s.meta() == {}
    s.reset("m@", 4)
    assert s.meta() == {"model_id": "m@", "dim": "4", "schema": SCHEMA_VERSION}
    s.close()


def test_replace_path_is_atomic_and_replaces(tmp_path):
    s = new_store(tmp_path)
    s.replace_path(
        "wiki/a.md",
        [mk("wiki/a.md", 0, "one"), mk("wiki/a.md", 1, "two")],
        [[1, 0, 0, 0], [0, 1, 0, 0]],
    )
    assert s.count() == 2
    s.replace_path("wiki/a.md", [mk("wiki/a.md", 0, "three")], [[0, 0, 1, 0]])
    assert s.count() == 1
    assert s.keyword("one", 5) == []


def test_keyword_accent_insensitive(tmp_path):
    s = new_store(tmp_path)
    c = mk("wiki/a.md", 0, "João cut the budget", initiatives=("p",), people=("joao",))
    s.replace_path("wiki/a.md", [c], [[1, 0, 0, 0]])
    hits = s.keyword("joao", 5)
    assert [h.chunk for h in hits] == [c]
    assert hits[0].score > 0


def test_keyword_hostile_queries_do_not_raise(tmp_path):
    s = new_store(tmp_path)
    s.replace_path("wiki/a.md", [mk("wiki/a.md", 0, "o'neil a b")], [[1, 0, 0, 0]])
    for q in ['"', "*", "NEAR(a b)", "a - b", "o'neil", ")(", ""]:
        assert isinstance(s.keyword(q, 5), list)


def test_paths_with_quotes(tmp_path):
    s = new_store(tmp_path)
    p = "wiki/people/o'neil.md"
    s.replace_path(p, [mk(p, 0, "x")], [[1, 0, 0, 0]])
    assert s.count() == 1
    s.delete_paths([p])
    assert s.count() == 0
    assert s.keyword("x", 5) == []


def test_nearest_cosine_and_exclude(tmp_path):
    s = new_store(tmp_path)
    for p, v in [
        ("wiki/a.md", [1, 0, 0, 0]),
        ("wiki/b.md", [0.9, 0.1, 0, 0]),
        ("wiki/c.md", [0, 1, 0, 0]),
    ]:
        s.replace_path(p, [mk(p, 0, p), mk(p, 1, p + "2")], [v, v])
    hits = s.nearest([1, 0, 0, 0], 2, exclude_path="wiki/a.md")
    assert len(hits) == 2
    assert all(h.chunk.path != "wiki/a.md" for h in hits)
    assert hits[0].chunk.path == "wiki/b.md"
    assert hits[0].score >= hits[1].score
    top = s.nearest([1, 0, 0, 0], 1)
    assert top[0].chunk.path == "wiki/a.md"
    assert abs(top[0].score - 1) < 1e-6


def test_stored_returns_vectors_by_hash(tmp_path):
    s = new_store(tmp_path)
    c = mk("wiki/a.md", 0, "hello")
    s.replace_path("wiki/a.md", [c], [[0.5, 0.25, 0, 1]])
    blob = s.stored()["wiki/a.md"][c.hash]
    assert isinstance(blob, bytes)
    assert unpack(blob) == [0.5, 0.25, 0, 1]
    assert s.page_vectors("wiki/a.md") == [[0.5, 0.25, 0, 1]]
    assert s.page_vectors("wiki/none.md") == []


def test_tuples_roundtrip_and_reopen(tmp_path):
    s = new_store(tmp_path)
    c = mk(
        "wiki/a.md",
        0,
        "alpha",
        initiatives=("p1", "p2"),
        platforms=("b",),
        people=("ana",),
    )
    s.replace_path("wiki/a.md", [c], [[1, 0, 0, 0]])
    s.close()
    s2 = SqliteVecStore(tmp_path / ".index" / "index.sqlite")
    assert s2.meta()["dim"] == "4"
    assert s2.nearest([1, 0, 0, 0], 1)[0].chunk == c


def test_keyword_folds_eszett_ligature_and_case(tmp_path):
    s = new_store(tmp_path)
    c = mk("wiki/a.md", 0, "João Straße ﬁsh")
    s.replace_path("wiki/a.md", [c], [[1, 0, 0, 0]])
    for q in ["joao", "JOAO", "Straße", "strasse", "ﬁsh", "fish"]:
        assert [h.chunk for h in s.keyword(q, 5)] == [c], q

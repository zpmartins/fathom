from fathom.core.search.chunks import chunk_document
from fathom.core.text import fold, link_name, split_page, wikilinks


def test_split_by_headings_and_fences():
    chunks = chunk_document("wiki/x.md", "# A\nx\n```\n# not\n```\n## B\ny", 2000)
    assert [c.heading for c in chunks] == ["A", "B"]
    assert "# not" in chunks[0].text
    assert "# not" not in chunks[1].text


def test_long_section_split_under_cap():
    body = "\n\n".join("word " * 50 for _ in range(20)) + "\n" + "z" * 3000
    chunks = chunk_document("wiki/long.md", "# H\n" + body, 2000)
    assert len(chunks) > 1
    for c in chunks:
        assert len(c.text) <= 2000 + len(c.title) + len(c.heading) + 2


def test_metadata_from_frontmatter():
    fm = (
        "---\ntype: person\ninitiatives: ['[[Cloud Migration]]']\n"
        "platforms: [{platform: '[[Billing]]', contacts: []}, '[[CRM]]', {x: 1}, 3]\n"
        "attendees: ['[[João Costa]]']\ndate: 2026-01-02\n---\n# T\nbody"
    )
    (c,) = chunk_document("wiki/m.md", fm, 2000)
    assert c.initiatives == ("cloud migration",)
    assert c.platforms == ("billing", "crm")
    assert c.people == ("joao costa",)
    assert c.date == "2026-01-02"
    assert c.type == "person"
    assert c.key == "wiki/m.md#0"


def test_layer_and_type_defaults():
    (r,) = chunk_document("raw/docs/a.md", "hello", 2000)
    assert (r.layer, r.type, r.title) == ("raw", "source", "a")
    (w,) = chunk_document("wiki/x.md", "hello", 2000)
    assert (w.layer, w.type) == ("wiki", "page")


def test_no_body_yields_title_chunk():
    chunks = chunk_document("wiki/empty.md", "---\ntitle: Empty One\n---\n", 2000)
    assert len(chunks) == 1
    assert chunks[0].text == "Empty One"


def test_hash_stable_and_content_sensitive():
    a = "# A\nalpha one\n## B\nbeta two"
    b = "# A\nalpha one\n## B\nbeta three"
    h1 = [c.hash for c in chunk_document("wiki/h.md", a, 2000)]
    assert h1 == [c.hash for c in chunk_document("wiki/h.md", a, 2000)]
    h2 = [c.hash for c in chunk_document("wiki/h.md", b, 2000)]
    assert h1[0] == h2[0] and h1[1] != h2[1]


def test_text_helpers():
    assert fold("João") == "joao"
    assert wikilinks("[[x]] [[y|z]] [[ w#h ]]") == ["x", "y", "w"]
    assert link_name("[[Ana Silva]]") == "ana silva"
    assert split_page("---\na: 1\n---\nbody") == ({"a": 1}, "body")
    assert split_page("---\n: [bad\n---\nbody")[0] == {}


def test_platform_page_counts_itself():
    (c,) = chunk_document(
        "wiki/platforms/billing.md", "---\ntype: platform\n---\nx", 2000
    )
    assert "billing" in c.platforms
    (i,) = chunk_document(
        "wiki/initiatives/cloud-migration.md",
        "---\ntype: initiative\nplatforms: ['[[Billing]]']\n---\nx",
        2000,
    )
    assert i.initiatives == ("cloud-migration",) and i.platforms == ("billing",)

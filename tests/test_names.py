"""The owner's own naming styles (core/names.py, F-050): the files, the web
routes, and the worklog and capture reading a style's words. Offline."""

# ruff: noqa: F811
from __future__ import annotations

from datetime import date
from importlib import resources

import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import fathom_env  # noqa: F401
from test_worklog import page, pages  # noqa: F401

from fathom.core import names
from fathom.core import worklog as wl
from fathom.core.quick_capture import parse_capture
from fathom.core.vault import Vault
from fathom.web.app import create_app

TOKEN = "test-token-123456"
SPACE = """\
# made for the lunar team
title: Space
base: nautical
initiative: Mission  # singular
initiatives: Missions
platform: Space station
status:
  red: Mayday
"""


def put(home, name: str, text: str):
    p = home / "names" / name
    p.parent.mkdir(exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


@pytest.fixture
def client(fathom_env):
    with TestClient(create_app(fathom_env.home, TOKEN)) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        yield c


# -- the files -------------------------------------------------------------------------


@pytest.mark.parametrize("style", names.BUILTIN)
def test_built_in_styles_are_complete_files_in_the_same_format(style):
    path = resources.files("fathom.resources") / "names" / f"{style}.yaml"
    got = names.parse(names._load_yaml(path.read_text(encoding="utf-8")), style)
    assert got.title and got.hint and got.picture in names.PICTURES
    assert got.ignored == []
    for key, group in names._known().items():
        word = got.words[key]
        if group is not None:
            assert isinstance(word, dict) and set(word) == group


def test_an_own_style_holds_only_the_words_it_changes(tmp_path):
    put(tmp_path, "space.yaml", SPACE)
    (style,), errors = names.list_own(tmp_path)
    assert errors == []
    assert (style.id, style.title, style.base, style.picture) == (
        "space",
        "Space",
        "nautical",
        None,
    )
    assert style.words == {
        "initiative": "Mission",
        "initiatives": "Missions",
        "platform": "Space station",
        "status": {"red": "Mayday"},
    }


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("title: [", "not a valid YAML file (line"),
        ("- a\n- b\n", "a style is a list of"),
        ("initiative: Mission\n", "needs a title"),
        ("title: X\nbase: space\n", "base must be one of"),
        ("title: X\npicture: http://x/y.png\n", "picture must be one of"),
        ("title: X\ntask: 12\n", "task must be text"),
        ("title: X\ntask: " + "a" * 41 + "\n", "task is too long"),
        ('title: X\ntask: "a\\nb"\n', "on one line"),
        ("title: X\nstatus: Fine\n", "status must be a group of words"),
        ("title: X\nstatus:\n  red: [a]\n", "status.red must be text"),
        ("title: X\ntitle: Y\n", "not a valid YAML file"),
        ("# " + "x" * 65_000 + "\ntitle: X\n", "too large"),
    ],
)
def test_a_file_that_does_not_work_is_named_with_the_reason(tmp_path, text, why):
    put(tmp_path, "bad.yaml", text)
    put(tmp_path, "good.yaml", "title: Good\n")
    styles, errors = names.list_own(tmp_path)
    assert [s.id for s in styles] == ["good"]  # one bad file never hides the others
    assert errors[0]["file"] == "bad.yaml" and why in errors[0]["error"]


def test_file_names_fathom_cannot_use_are_reported(tmp_path):
    for name in ("plain.yaml", "My Style.yaml", "other.yml", ".hidden.yaml", "a.txt"):
        put(tmp_path, name, "title: X\n")
    put(tmp_path, "latin.yaml", "").write_bytes(b"title: caf\xe9\n")
    styles, errors = names.list_own(tmp_path)
    assert styles == []
    assert {e["file"]: e["error"].split(";")[0].split(":")[0] for e in errors} == {
        "My Style.yaml": "rename the file",
        "latin.yaml": "the file is not text (UTF-8)",
        "other.yml": "rename the file",
        "plain.yaml": "this name belongs to a built-in style",
    }


def test_unknown_keys_are_left_out_and_named(tmp_path):
    put(tmp_path, "x.yaml", "title: X\nintiative: Typo\nstatus:\n  blue: B\n")
    (style,), _ = names.list_own(tmp_path)
    assert style.words == {} and style.ignored == ["intiative", "status.blue"]


def test_yes_no_and_on_are_words(tmp_path):
    made = names.create(tmp_path, {"title": "No", "waiting": "On", "task": "Yes"})
    assert made.words == {"waiting": "On", "task": "Yes"}
    (again,), errors = names.list_own(tmp_path)
    assert errors == [] and (again.title, again.words) == ("No", made.words)


def test_new_styles_get_a_free_file_name(tmp_path):
    ids = [
        names.create(tmp_path, {"title": t}).id
        for t in ("Space", "Space", "Plain", "2nd try", "日本", "!!!", "x" * 40)
    ]
    assert ids[:4] == ["space", "space-2", "plain-2", "style-2nd-try"]
    assert len(set(ids)) == len(ids)
    styles, errors = names.list_own(tmp_path)
    assert errors == [] and {s.id for s in styles} == set(ids)


def test_saving_keeps_comments_and_unknown_keys(tmp_path):
    path = put(tmp_path, "space.yaml", SPACE + "from_the_future: kept\n")
    names.save(
        tmp_path,
        "space",
        {
            "title": "Space",
            "base": "plain",
            "initiative": "Quest",
            "phase": {"active": "Go"},
        },
    )
    text = path.read_text(encoding="utf-8")
    assert "# made for the lunar team" in text and "# singular" in text
    assert "from_the_future: kept" in text
    (style,), _ = names.list_own(tmp_path)
    assert style.base == "plain"
    assert style.words == {"initiative": "Quest", "phase": {"active": "Go"}}


def test_a_broken_file_is_not_written_over(tmp_path):
    path = put(tmp_path, "x.yaml", "title: [")
    with pytest.raises(names.NamesError):
        names.save(tmp_path, "x", {"title": "X"})
    assert path.read_text(encoding="utf-8") == "title: ["


# -- the web routes --------------------------------------------------------------------


def test_add_change_export_import_and_delete(fathom_env, client):
    assert client.get("/api/names").json()["styles"] == []
    r = client.post(
        "/api/names",
        json={"title": "Space", "base": "plain", "words": {"platform": "Station"}},
    )
    assert r.status_code == 200, r.text
    assert r.json()["id"] == "space" and r.json()["picture"] is None

    r = client.put(
        "/api/names/space",
        json={"title": "Space 2", "picture": "fleet-map", "words": {"task": "Step"}},
    )
    assert r.json()["words"] == {"task": "Step"}
    file = client.get("/api/names/space/file").json()
    assert file["name"] == "space.yaml" and "title: Space 2" in file["text"]

    r = client.post("/api/names/import", json={"text": SPACE})
    assert r.json()["id"] == "space-2"
    kept = (fathom_env.home / "names" / "space-2.yaml").read_text(encoding="utf-8")
    assert kept == SPACE  # as its author wrote it

    assert client.delete("/api/names/space").json() == {"deleted": "space"}
    assert [s["id"] for s in client.get("/api/names").json()["styles"]] == ["space-2"]


def test_refusals_say_why(fathom_env, client):
    r = client.post("/api/names", json={"title": " ", "words": {"title": "Sneaky"}})
    assert r.status_code == 422 and "needs a title" in r.text
    r = client.post("/api/names/import", json={"text": "title: ["})
    assert r.status_code == 422 and "not a valid YAML" in r.text
    outside = fathom_env.home / "secret.yaml"
    outside.write_text("title: X\n", encoding="utf-8")
    for bad in ("plain", "nope", "..secret", "Space"):
        assert client.delete(f"/api/names/{bad}").status_code == 404
        assert client.get(f"/api/names/{bad}/file").status_code == 404
        r = client.put(f"/api/names/{bad}", json={"title": "X"})
        assert r.status_code == 404
    for bad in ("../secret", "/etc/hosts", "a/../../secret"):
        with pytest.raises(names.NoSuchStyle):
            names.delete(fathom_env.home, bad)
    assert outside.exists()
    assert not (fathom_env.home / "names").exists()


def test_the_routes_need_the_token(fathom_env):
    with TestClient(create_app(fathom_env.home, TOKEN)) as c:
        assert c.get("/api/names").status_code == 401
        assert c.post("/api/names", json={"title": "X"}).status_code == 401


# -- the worklog and quick capture -----------------------------------------------------


def cued(line: str, vault) -> list[str]:
    return [r.type for r in wl.link_names(line, wl.Pages(Vault(vault))).cued]


def test_an_own_word_says_what_kind_of_page_a_name_is(fathom_env, pages):
    v = fathom_env.vault
    line = "fixed the space station billing"
    assert cued(line, v) == []
    put(fathom_env.home, "space.yaml", SPACE)
    assert cued(line, v) == ["platform"]
    assert cued("reviewed Mission Atlas", v) == ["initiative"]  # both kinds: Atlas
    assert cued("reviewed the ship Atlas", v) == ["platform"]  # built-in words stay
    c = parse_capture(
        "todo: restart the space station billing", Vault(v), date(2026, 12, 11)
    )
    assert c.tags == ["#platform/billing"]


def test_an_own_word_wins_over_a_built_in_style_but_does_not_hide_it(fathom_env, pages):
    # "project" is a platform in the plain style and an initiative in this one
    put(fathom_env.home, "ours.yaml", "title: Ours\ninitiative: Project\n")
    v = fathom_env.vault
    assert cued("reviewed the project Atlas", v) == ["initiative"]
    assert cued("fixed the project billing", v) == ["platform"]
    got = wl.link_names("started the project Zephyr", wl.Pages(Vault(v)))
    assert got.unknown == [{"kind": "initiative", "name": "Zephyr"}]


@pytest.mark.parametrize("style", names.BUILTIN)
def test_the_worklog_knows_every_built_in_style_s_words(style):
    text = (resources.files("fathom.resources") / "names" / f"{style}.yaml").read_text(
        encoding="utf-8"
    )
    words = names.parse(names._load_yaml(text), style).words
    for kind, keys in names._CUE_WORDS.items():
        for key in keys:
            word = words[key]
            assert isinstance(word, str) and word.lower() in wl._CUES[kind]


def test_filler_words_and_broken_files_change_nothing(fathom_env, pages):
    v = fathom_env.vault
    put(fathom_env.home, "odd.yaml", "title: Odd\nplatform: The\ninitiative: With\n")
    put(fathom_env.home, "bad.yaml", "title: [")
    assert cued("fixed the billing with Ana", v) == ["person"]

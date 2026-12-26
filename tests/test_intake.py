"""Wider intake and forgetting (F-032): web clips, image descriptions, slides
from a page and the gardener's archive. Offline: a local HTTP server, httpx
mock transports and the scripted fake chat model; no live model."""

from __future__ import annotations

import http.server
import subprocess
import threading
from datetime import date

import httpx
import pytest
from fakes import ScriptedChatModel
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import gardener, images
from fathom.core.clipper import (
    ClipError,
    check_url,
    clip,
    readable,
    to_source,
)
from fathom.core.config import load_config
from fathom.core.health import wiki_health
from fathom.core.search.keyword import PageHit
from fathom.core.search.rerank import RankCfg, rerank
from fathom.core.slides import MAX_LINES, page_slides
from fathom.core.vault import Vault
from fathom.web.app import create_app

runner = CliRunner()
TOKEN = "test-token-123456"
TODAY = date(2026, 12, 15)
ARTICLE = """<!doctype html><html><head><title>Cell-based architecture &amp; you</title>
<script>alert("x")</script><style>p{color:red}</style></head>
<body><nav><a href="/">Home</a> <a href="/blog">Blog</a></nav>
<header>Site banner</header>
<article><h1>Cell-based architecture</h1>
<p>Cells limit the <b>blast radius</b> of a failure.</p>
<h2>Why</h2><ul><li>Isolation</li><li>Smaller deploys</li></ul>
<p>See [[billing]] <!-- status:start --> and more.</p></article>
<footer>Copyright</footer></body></html>"""


def public(host: str) -> list[str]:
    return {"pub.example": ["93.184.216.34"], "intra.example": ["10.0.0.5"]}[host]


# -- the clipper ------------------------------------------------------------------


def test_readable_keeps_the_article_and_drops_the_chrome():
    title, text = readable(ARTICLE)
    assert title == "Cell-based architecture & you"
    assert "blast radius" in text and "### Why" in text
    assert "- Isolation" in text and "- Smaller deploys" in text
    for gone in ("alert", "color:red", "Home", "Site banner", "Copyright"):
        assert gone not in text


def test_a_source_cannot_pose_as_a_wiki_page():
    _, md = to_source("https://pub.example/a", "text/html", ARTICLE.encode(), TODAY)
    assert md.startswith("---\ntype: web-clip\n")
    assert 'source: "https://pub.example/a"' in md and "clipped: 2026-12-15" in md
    assert "[[billing]]" not in md and "<!-- status:start -->" not in md
    with pytest.raises(ClipError, match="does not clip"):
        to_source("https://pub.example/a", "application/zip", b"PK", TODAY)
    with pytest.raises(ClipError, match="no text"):
        to_source("https://pub.example/a", "text/html", b"<html></html>", TODAY)


def test_check_url_refuses_other_schemes_credentials_and_private_hosts():
    assert check_url("https://pub.example/x", resolve=public)
    for bad in ("ftp://pub.example/x", "file:///etc/passwd", "javascript:alert(1)", ""):
        with pytest.raises(ClipError, match="http"):
            check_url(bad, resolve=public)
    with pytest.raises(ClipError, match="password"):
        check_url("https://u:p@pub.example/", resolve=public)
    for host in ("http://127.0.0.1/", "http://[::1]/", "http://169.254.169.254/"):
        with pytest.raises(ClipError, match="private network"):
            check_url(host, resolve=public)
    with pytest.raises(ClipError, match="private network"):
        check_url("http://intra.example/", resolve=public)
    assert check_url("http://intra.example/", allow_private=True, resolve=public)


def test_a_redirect_to_a_private_host_is_refused(tmp_path):
    def handler(req: httpx.Request) -> httpx.Response:
        if req.headers["host"] == "pub.example":
            return httpx.Response(302, headers={"location": "http://intra.example/"})
        return httpx.Response(200, text="secret intranet page")

    v = Vault(tmp_path / "v")
    v.init()
    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as client,
        pytest.raises(ClipError, match="private network"),
    ):
        clip(v, "https://pub.example/", client=client, resolve=public)
    assert not (v.root / "raw/web").exists()


def test_the_fetch_connects_to_the_address_that_was_checked(tmp_path):
    """DNS rebinding: a name that answers a public address for the check and
    a private one a moment later. The name is looked up once per hop and the
    request goes to the checked address, asking for the page by its name."""
    answers = iter([["93.184.216.34"], ["127.0.0.1"], ["127.0.0.1"]])
    lookups: list[str] = []

    def rebinding(host: str) -> list[str]:
        lookups.append(host)
        return next(answers)

    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, html=ARTICLE)

    v = Vault(tmp_path / "v")
    v.init()
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        got = clip(v, "https://pub.example/a?b=1", client=client, resolve=rebinding)
    assert lookups == ["pub.example"]
    (req,) = seen
    assert req.url.host == "93.184.216.34"
    assert req.url.path == "/a" and req.url.query == b"b=1"
    assert req.headers["host"] == "pub.example"
    assert req.extensions["sni_hostname"] == "pub.example"
    assert got.url == "https://pub.example/a?b=1"  # the name, not the address


def test_pinned_request_keeps_ports_ipv6_and_ip_literals():
    from fathom.core.clipper import pinned_request

    url, headers, ext = pinned_request("http://pub.example:8080/x", "2606:2800::1")
    assert url == "http://[2606:2800::1]:8080/x"
    assert headers == {"Host": "pub.example:8080"} and ext == {}
    assert pinned_request("https://93.184.216.34/x", None) == (
        "https://93.184.216.34/x",
        {},
        {},
    )


def test_each_redirect_hop_is_pinned_again(tmp_path):
    def resolve(host: str) -> list[str]:
        return {"pub.example": ["93.184.216.34"], "other.example": ["1.1.1.1"]}[host]

    seen: list[tuple[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.url.host, req.headers["host"]))
        if req.headers["host"] == "pub.example":
            return httpx.Response(302, headers={"location": "https://other.example/p"})
        return httpx.Response(200, html=ARTICLE)

    v = Vault(tmp_path / "v")
    v.init()
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        got = clip(v, "https://pub.example/", client=client, resolve=resolve)
    assert seen == [("93.184.216.34", "pub.example"), ("1.1.1.1", "other.example")]
    assert got.url == "https://other.example/p"


def test_size_and_status_are_checked(tmp_path):
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/big":
            return httpx.Response(200, content=b"x" * (5 * 1024 * 1024 + 1))
        return httpx.Response(404)

    v = Vault(tmp_path / "v")
    v.init()
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ClipError, match="5 MB"):
            clip(v, "https://pub.example/big", client=client, resolve=public)
        with pytest.raises(ClipError, match="404"):
            clip(v, "https://pub.example/gone", client=client, resolve=public)


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/moved":
            self.send_response(301)
            self.send_header("Location", "/article")
            self.end_headers()
            return
        body = ARTICLE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def site():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    vault_dir = tmp_path / "vault"
    (home / "config.yaml").write_text(
        f"vault: {vault_dir}\n"
        "models:\n  main: {provider: anthropic, model: x}\n"
        "orchestrator:\n  model: main\n"
        "search:\n  embedding_profile: null\n"
        "clip:\n  allow_private: true\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("FATHOM_HOME", str(home))
    monkeypatch.delenv("FATHOM_VAULT", raising=False)
    Vault(vault_dir).init()
    return home


def vault_of(home) -> Vault:
    return Vault(load_config(home).vault)


def test_clip_saves_a_source_in_one_commit(home, site):
    v = vault_of(home)
    got = clip(v, site + "/moved", today=TODAY, allow_private=True)
    assert got.path == "raw/web/2026-12-15-cell-based-architecture-you.md"
    assert got.url == site + "/article" and got.commit
    text = (v.root / got.path).read_text()
    assert "blast radius" in text and f'source: "{site}/article"' in text
    log = subprocess.run(
        ["git", "log", "-1", "--format=%s", "--name-only"],
        check=True,
        cwd=v.root,
        capture_output=True,
        text=True,
    ).stdout
    assert log.startswith("fathom: clipped Cell-based") and got.path in log
    again = clip(v, site + "/article", today=TODAY, allow_private=True)
    assert again.path.endswith("-you-2.md")
    with pytest.raises(ClipError, match="private network"):
        clip(v, site + "/article", today=TODAY)


def test_a_page_holding_a_secret_is_not_saved(home, site):
    v = vault_of(home)
    with pytest.raises(ClipError, match="secret"):
        clip(v, site + "/article", allow_private=True, secret_values=["blast radius"])
    assert not list((v.root / "raw").rglob("*.md"))


def test_cli_clip(home, site):
    r = runner.invoke(app, ["clip", site + "/article", "--no-ingest"])
    assert r.exit_code == 0, r.output
    assert "saved raw/web/" in r.output and "Cell-based architecture" in r.output
    r = runner.invoke(app, ["clip", "ftp://x/y", "--no-ingest"])
    assert r.exit_code == 1 and "http" in r.output


def test_web_clip_and_slides(home, site):
    v = vault_of(home)
    (v.root / "wiki/concepts").mkdir(parents=True, exist_ok=True)
    (v.root / "wiki/concepts/cells.md").write_text(PAGE)
    with TestClient(create_app(home, TOKEN)) as c:
        h = {"Authorization": f"Bearer {TOKEN}"}
        r = c.post("/api/clip", headers=h, json={"url": site + "/article"})
        assert r.status_code == 200, r.text
        assert r.json()["path"].startswith("raw/web/")
        r = c.post("/api/clip", headers=h, json={"url": "ftp://pub.example/x"})
        assert r.status_code == 400
        for bad in ("raw/web/../../x.md", "wiki/index.md", "raw/web/a/b.md"):
            r = c.post("/api/clip/file", headers=h, json={"path": bad})
            assert r.status_code == 400, bad
        r = c.post("/api/clip/file", headers=h, json={"path": "raw/web/none.md"})
        assert r.status_code == 404
        r = c.get("/api/slides?path=wiki/concepts/cells.md", headers=h)
        assert r.status_code == 200
        assert r.json()["name"] == "cells-slides.md"
        assert r.json()["deck"].startswith("---\nmarp: true")
        assert c.get("/api/slides?path=raw/web/x.md", headers=h).status_code == 400
        r = c.get("/api/slides?path=wiki/../config.md", headers=h)
        assert r.status_code in (400, 404)


# -- image descriptions -------------------------------------------------------------


SEEN: list = []


class _Seen(ScriptedChatModel):
    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        SEEN.append(messages)
        return super()._generate(messages, stop, run_manager, **kwargs)


def test_describe_sends_the_image_and_saves_a_description(tmp_path):
    img = tmp_path / "raw" / "docs" / "whiteboard.png"
    img.parent.mkdir(parents=True)
    img.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    model = _Seen(script=[AIMessage("A whiteboard. It says [[Atlas]] Q3.")])
    SEEN.clear()
    out = images.describe_file(model, img, "main", TODAY)
    assert out.name == "whiteboard.png.md"
    msg = SEEN[0][0]
    kinds = [b["type"] for b in msg.content]
    assert kinds == ["text", "image"]
    assert msg.content[1]["mime_type"] == "image/png" and msg.content[1]["base64"]
    text = out.read_text()
    assert "type: image-description" in text and 'image: "whiteboard.png"' in text
    assert "It says" in text and "[[Atlas]]" not in text  # defanged
    assert images.describe_file(model, img, "main", TODAY).name == "whiteboard.png-2.md"


def test_describe_refuses_what_it_cannot_read(tmp_path):
    big = tmp_path / "big.jpg"
    big.write_bytes(b"x" * (images.MAX_IMAGE_BYTES + 1))
    with pytest.raises(images.ImageError, match="5 MB"):
        images.describe_file(ScriptedChatModel(), big, "main")
    doc = tmp_path / "a.txt"
    doc.write_text("x")
    with pytest.raises(images.ImageError, match="not images"):
        images.describe_file(ScriptedChatModel(), doc, "main")
    empty = tmp_path / "e.png"
    empty.write_bytes(b"png")
    with pytest.raises(images.ImageError, match="no description"):
        images.describe_file(ScriptedChatModel(script=[AIMessage("")]), empty, "main")
    assert images.is_image(empty) and not images.is_image(doc)


def test_cli_ingest_describes_an_image_first(home, tmp_path, monkeypatch):
    from fathom.cli import app as cli
    from fathom.core import models

    img = tmp_path / "board.png"
    img.write_bytes(b"\x89PNG fake")
    monkeypatch.setattr(
        models,
        "MODEL_OVERRIDE",
        lambda name: ScriptedChatModel(script=[AIMessage("A board.")]),
    )
    turns = []
    monkeypatch.setattr(cli, "run_turn", lambda s, c, t, text: turns.append(text))
    r = runner.invoke(app, ["ingest", str(img)])
    assert r.exit_code == 0, r.output
    assert "described it in /vault/raw/docs/board.png.md" in r.output
    assert turns == ["ingest /vault/raw/docs/board.png.md"]
    v = vault_of(home)
    assert "A board." in (v.root / "raw/docs/board.png.md").read_text()
    # with describing off, the image itself is ingested
    cfg = home / "config.yaml"
    cfg.write_text(cfg.read_text() + "images:\n  describe: false\n")
    turns.clear()
    r = runner.invoke(app, ["ingest", str(img)])
    assert r.exit_code == 0, r.output
    assert len(turns) == 1 and turns[0].endswith(".png")


# -- slides ---------------------------------------------------------------------------

PAGE = (
    """---
type: concept
title: Cells
updated: 2026-12-01
---
# Cells

Cells limit the blast radius of a failure in [[billing]].

Second paragraph of the lead.

## Why

- Isolation
- Smaller deploys, see [[deploys|the deploy guide]]

### Costs

More infrastructure.

<!-- status:start -->
| a | b |
|---|---|
| 1 | 2 |
<!-- status:end -->

## Long list

"""
    + "\n".join(f"- item {i}" for i in range(30))
    + "\n"
)


def test_slides_cover_falls_back_to_the_goal_and_status_date():
    deck = page_slides(
        "---\ntitle: Atlas\ntype: initiative\nstatus: amber\n"
        "status_date: 2026-12-10\ngoal: Retire the cluster\n---\n## Status\n\nAmber.\n",
        "wiki/initiatives/atlas.md",
    )
    cover = deck.split("\n\n---\n\n")[0]
    assert cover.endswith(
        "# Atlas\ninitiative · amber · 2026-12-10\n\nRetire the cluster"
    )


def test_page_slides():
    deck = page_slides(PAGE, "wiki/concepts/cells.md")
    assert deck.startswith(
        '---\nmarp: true\ntheme: default\npaginate: true\ntitle: "Cells"'
    )
    slides = deck.split("\n\n---\n\n")
    assert slides[0].endswith(
        "# Cells\nconcept · 2026-12-01\n\nCells limit the blast radius of a failure in billing."
    )
    assert slides[1].startswith("## Overview\n\nSecond paragraph")
    why = slides[2]
    assert why.startswith("## Why") and "the deploy guide" in why and "**Costs**" in why
    assert "| 1 | 2 |" in why and "<!--" not in deck and "[[" not in deck
    long = [s for s in slides if s.startswith("## Long list")]
    assert len(long) == 3 and long[1].startswith("## Long list (2)")
    assert all(len(s.split("\n")) <= MAX_LINES + 2 for s in long)
    assert slides[-1].strip() == "From the Fathom page `wiki/concepts/cells.md`"


def test_cli_slides(home, tmp_path):
    v = vault_of(home)
    (v.root / "wiki/concepts").mkdir(parents=True, exist_ok=True)
    (v.root / "wiki/concepts/cells.md").write_text(PAGE)
    r = runner.invoke(app, ["slides", "Cells"])
    assert r.exit_code == 0, r.output and r.output.startswith("---\nmarp: true")
    out = tmp_path / "deck.md"
    r = runner.invoke(app, ["slides", "wiki/concepts/cells.md", "-o", str(out)])
    assert r.exit_code == 0, r.output
    assert out.read_text().startswith("---\nmarp: true") and "slides" in r.output
    r = runner.invoke(app, ["slides", "nothing-here"])
    assert r.exit_code == 1 and "no wiki page" in r.output


# -- forgetting: the gardener's archive -------------------------------------------------

OLD = "---\ntype: {k}\ntitle: {t}\ndate: {d}\n---\n# {t}\n\n{b}\n"


@pytest.fixture
def old_vault(home):
    v = vault_of(home)
    pages = {
        "wiki/index.md": "# Index\n\n- [[billing]]\n",
        "wiki/meetings/2024-01-10-kickoff.md": OLD.format(
            k="meeting", t="Kickoff 2024", d="2024-01-10", b="About [[billing]]."
        ),
        "wiki/meetings/2024-02-01-review.md": OLD.format(
            k="meeting", t="Review 2024", d="2024-02-01", b="Old, but still linked."
        ),
        "wiki/meetings/2024-03-01-todo.md": OLD.format(
            k="meeting", t="Todo 2024", d="2024-03-01", b="- [ ] Ana sends the plan"
        ),
        "wiki/sources/2024-old-memo.md": OLD.format(
            k="source", t="Old memo", d="2023-05-05", b="Linked only from old pages."
        ),
        "wiki/meetings/2024-04-01-old.md": OLD.format(
            k="meeting", t="Old link", d="2024-04-01", b="See [[2024-old-memo]]."
        ),
        "wiki/people/ana.md": OLD.format(
            k="person", t="Ana", d="2023-01-01", b="Ana, long ago."
        ),
        "wiki/platforms/billing.md": OLD.format(
            k="platform", t="Billing", d="2026-12-01", b="See [[2024-02-01-review]]."
        ),
        "wiki/meetings/2026-12-01-recent.md": OLD.format(
            k="meeting", t="Recent", d="2026-12-01", b="Fresh."
        ),
    }
    for rel, text in pages.items():
        p = v.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    v.commit("seed")
    return v


def test_archive_proposes_old_unused_records_only(home, old_vault):
    s = gardener.propose(old_vault, TODAY, archive_after_days=365)
    archive = [c for c in s.changes if c.kind == "archive"]
    assert [c.path for c in archive] == [
        "wiki/sources/2024-old-memo.md",
        "wiki/meetings/2024-01-10-kickoff.md",
        "wiki/meetings/2024-04-01-old.md",
    ]
    assert "+archived: 2026-12-15" in archive[0].diff
    assert "last dated 2023-05-05" in archive[0].reason
    indexed = {c.op["stem"] for c in s.changes if c.kind == "index"}
    assert "2024-old-memo" not in indexed and "2024-03-01-todo" in indexed
    assert not [
        c for c in gardener.propose(old_vault, TODAY).changes if c.kind == "archive"
    ]


def test_accepting_an_archive_marks_the_page_and_health_stops_counting_it(
    home, old_vault
):
    before = wiki_health(old_vault, today=TODAY).links.orphans
    assert "2024-01-10-kickoff" in before or "2024-04-01-old" in before
    s = gardener.run(home, old_vault, TODAY, archive_after_days=365)
    keep = [c.key for c in s.changes if c.kind != "archive"]
    done = gardener.answer(home, old_vault, s.id, True, skip=keep, today=TODAY)
    assert done.commit
    text = (old_vault.root / "wiki/meetings/2024-04-01-old.md").read_text()
    assert text.startswith(
        "---\ntype: meeting\ntitle: Old link\ndate: 2024-04-01\narchived: 2026-12-15\n---"
    )
    after = wiki_health(old_vault, today=TODAY).links.orphans
    assert "2024-04-01-old" not in after
    # archived once: never proposed again; removing the line brings it back
    again = gardener.propose(old_vault, TODAY, archive_after_days=365)
    assert not [c for c in again.changes if c.kind == "archive"]
    assert gardener.mark_archived(text, "2026-12-16") is None
    assert gardener.mark_archived("# no frontmatter\n", "2026-12-16") is None


def test_archived_pages_rank_lower_and_are_never_added(home, old_vault):
    v = old_vault
    hits = [
        PageHit(path="wiki/meetings/2026-12-01-recent.md", stem="2026-12-01-recent",
                type="meeting", title="Recent", snippet="", score=1.0),
        PageHit(path="wiki/platforms/billing.md", stem="billing", type="platform",
                title="Billing", snippet="", score=0.9),
    ]  # fmt: skip
    cfg = RankCfg(graph_weight=0.0, recency_weight=0.0)
    before = {h.stem: h.score for h in rerank(v, hits, 5, cfg=cfg, today=TODAY)}
    p = v.root / "wiki/meetings/2026-12-01-recent.md"
    p.write_text(
        p.read_text().replace(
            "date: 2026-12-01", "date: 2026-12-01\narchived: 2026-12-15"
        )
    )
    after = {h.stem: h.score for h in rerank(v, hits, 5, cfg=cfg, today=TODAY)}
    assert after["2026-12-01-recent"] == pytest.approx(before["2026-12-01-recent"] / 2)
    assert after["billing"] == before["billing"]
    # the linked review page is added; an archived neighbour would not be
    r = v.root / "wiki/meetings/2024-02-01-review.md"
    out = rerank(v, hits[1:], 5, cfg=RankCfg(), today=TODAY)
    assert "2024-02-01-review" in [h.stem for h in out]
    r.write_text(
        r.read_text().replace(
            "date: 2024-02-01", "date: 2024-02-01\narchived: 2026-12-15"
        )
    )
    out = rerank(v, hits[1:], 5, cfg=RankCfg(), today=TODAY)
    assert "2024-02-01-review" not in [h.stem for h in out]


def test_archive_is_configurable(home):
    assert load_config(home).gardener.archive_after_days == 365
    assert gardener.archive_days(load_config(home)) == 365
    cfg = home / "config.yaml"
    cfg.write_text(cfg.read_text() + "gardener:\n  archive_after_days: 0\n")
    assert gardener.archive_days(load_config(home)) == 0


def test_no_pin_when_a_proxy_fetches_the_page(monkeypatch):
    from fathom.core import clipper

    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.corp.example:3128")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    assert clipper._proxied("https://pub.example/")
    monkeypatch.setenv("NO_PROXY", "pub.example")
    assert not clipper._proxied("https://pub.example/")
    monkeypatch.delenv("HTTPS_PROXY")
    monkeypatch.delenv("https_proxy", raising=False)
    monkeypatch.delenv("ALL_PROXY", raising=False)
    monkeypatch.delenv("all_proxy", raising=False)
    assert not clipper._proxied("https://pub.example/")


def test_the_next_checked_address_is_tried_when_one_cannot_connect(tmp_path):
    """An IPv6 address first on a network with no IPv6: the IPv4 one works."""
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.url.host)
        if ":" in req.url.host:
            raise httpx.ConnectError("no route", request=req)
        return httpx.Response(200, html=ARTICLE)

    def dual(host: str) -> list[str]:
        return ["2606:2800:220:1::1", "93.184.216.34"]

    v = Vault(tmp_path / "v")
    v.init()
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        clip(v, "https://pub.example/", client=client, resolve=dual)
    assert seen == ["2606:2800:220:1::1", "93.184.216.34"]


def test_an_international_name_is_sent_in_its_idna_form(tmp_path):
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, html=ARTICLE)

    v = Vault(tmp_path / "v")
    v.init()
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        clip(v, "https://bücher.example/", client=client, resolve=lambda h: ["93.184.216.34"])
    assert seen[0].headers["host"] == "xn--bcher-kva.example"
    assert seen[0].extensions["sni_hostname"] == "xn--bcher-kva.example"


def test_allow_private_behind_a_proxy_looks_nothing_up(monkeypatch):
    from fathom.core import clipper

    def no_dns(host: str) -> list[str]:
        raise OSError("no DNS here")

    assert clipper._checked("https://intra.example/", True, no_dns, proxied=True) == (
        "https://intra.example/",
        [],
    )
    with pytest.raises(ClipError, match="cannot find"):
        clipper._checked("https://intra.example/", False, no_dns, proxied=True)

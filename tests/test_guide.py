"""The user guide must not drift from the CLI, the links, or the block names."""

from __future__ import annotations

import re
from pathlib import Path

import typer.main

from fathom.cli.app import app

ROOT = Path(__file__).resolve().parent.parent
GUIDE = ROOT / "docs" / "guide"
PAGES = [
    "README",
    "connections",
    "getting-started",
    "how-it-fits-together",
    "choose-a-model",
    "commands",
    "daily-use",
    "mcp-tool-settings",
    "outside-content",
    "setup-check",
    "troubleshooting",
    "visual-tour",
]
TUTORIALS = [
    "README",
    "01-the-ships-log",
    "02-the-galley-meeting",
    "03-charting-the-fleet",
    "04-message-in-a-bottle",
    "05-the-harbour-masters-portal",
    "06-ships-bells",
    "07-who-holds-the-wheel",
    "08-the-knot-guild",
    "a-working-day",
]
BLOCKS = [
    "scope", "meetings", "graph", "profile", "initiatives", "actions",
    "involvement", "portfolio-initiatives", "portfolio-platforms",
]  # fmt: skip
_CMD = re.compile(r"^(?:uv run )?fathom ([a-z][a-z-]*)(?: ([a-z][a-z-]*))?(?=\s|$)")


def _guide_files() -> list[Path]:
    return sorted(GUIDE.glob("*.md")) + sorted((GUIDE / "tutorials").glob("*.md"))


def _snippets(text: str) -> list[str]:
    """Command lines from ```bash blocks and inline backtick spans."""
    out: list[str] = []
    for block in re.findall(r"```bash\n(.*?)```", text, re.DOTALL):
        for line in block.splitlines():
            if line.lstrip().startswith(("docker", "alias")):
                continue  # Docker wrapper lines are not `fathom` commands
            out.append(re.sub(r"\s+#\s.*$", "", line.strip()))
    stripped = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    out += [s.strip() for s in re.findall(r"`([^`\n]+)`", stripped)]
    return out


def test_guide_pages_exist():
    assert [p.stem for p in sorted(GUIDE.glob("*.md"))] == sorted(PAGES)
    assert [p.stem for p in sorted((GUIDE / "tutorials").glob("*.md"))] == sorted(
        TUTORIALS
    )


def test_guide_mermaid_blocks_are_closed():
    for path in _guide_files():
        text = path.read_text(encoding="utf-8")
        assert text.count("```") % 2 == 0, f"{path.name}: unclosed code fence"


def test_guide_commands_exist():
    root = typer.main.get_command(app)
    seen = 0
    for path in [ROOT / "README.md", *_guide_files()]:
        for snippet in _snippets(path.read_text(encoding="utf-8")):
            m = _CMD.match(snippet)
            if not m:
                continue
            seen += 1
            cmd = root.commands.get(m.group(1))
            assert cmd is not None, f"{path.name}: unknown command in `{snippet}`"
            sub = getattr(cmd, "commands", None)
            if sub and m.group(2):
                assert m.group(2) in sub or m.group(2) == "help", (
                    f"{path.name}: unknown subcommand in `{snippet}`"
                )
    assert seen > 20


def test_guide_links_resolve():
    for path in _guide_files():
        text = re.sub(
            r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.DOTALL
        )
        for target in re.findall(r"\]\(([^)\s]+)\)", text):
            if re.match(r"[a-z]+:", target) or target.startswith("#"):
                continue
            file = (path.parent / target.split("#")[0]).resolve()
            assert file.exists(), f"{path.name}: broken link {target}"


def test_guide_mentions_every_generated_block():
    text = (GUIDE / "how-it-fits-together.md").read_text(encoding="utf-8")
    for name in BLOCKS:
        assert f"`{name}`" in text, f"block {name} not named"


def test_guide_documents_docker():
    text = (GUIDE / "getting-started.md").read_text(encoding="utf-8")
    assert "## Run it in Docker" in text
    assert "compose.yaml" in text and "host.docker.internal:11434" in text
    assert "planned for Phase 1C" not in text


def _anchors(path: Path) -> set[str]:
    """The heading anchors GitHub gives a page."""
    text = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.DOTALL)
    heads = re.findall(r"^#+ (.+)$", text, re.MULTILINE)
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in heads}


def test_front_page_links_and_images_resolve():
    readme = ROOT / "README.md"
    text = re.sub(r"```.*?```", "", readme.read_text(encoding="utf-8"), flags=re.DOTALL)
    targets = re.findall(r"\]\(([^)\s]+)\)", text)
    targets += re.findall(r'(?:href|src|srcset)="([^"]+)"', text)
    assert len(targets) > 40
    for target in targets:
        if re.match(r"[a-z]+:", target):
            continue
        name, _, anchor = target.partition("#")
        file = ROOT / name if name else readme
        assert file.exists(), f"README.md: broken link {target}"
        if anchor:
            assert anchor in _anchors(file), f"README.md: no heading for {target}"


def test_front_page_images_come_in_light_and_dark():
    folder = ROOT / "docs" / "images" / "front-page"
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    pictures = sorted(p.name for p in folder.glob("*.png"))
    assert pictures
    for name in pictures:
        assert f"front-page/{name}" in text, f"{name} is not used on the front page"
        twin = (
            name.replace("-light", "-@")
            .replace("-dark", "-light")
            .replace("-@", "-dark")
        )
        assert twin in pictures, f"{name} has no {twin}"


def test_front_page_videos_open_the_player():
    """The player page is on GitHub Pages, so the link test above skips it."""
    docs = ROOT / "docs"
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    page = (docs / "watch" / "index.html").read_text(encoding="utf-8")
    linked = re.findall(r'href="https://[\w.]+/fathom/watch/#([^"]+)"', text)
    videos = {p.stem for p in (docs / "videos").glob("*.mp4")}
    assert videos and set(linked) == videos
    assert set(re.findall(r'\["(\d[\w-]+)",', page)) == videos
    for name in videos:
        assert (docs / "images" / "demo-videos" / f"{name}.jpg").exists()
    assert (docs / ".nojekyll").exists()  # Pages serves docs/ as it is


def test_site_root_opens_the_player():
    """Without docs/index.html the root of the Pages site is a 404."""
    docs = ROOT / "docs"
    page = (docs / "index.html").read_text(encoding="utf-8")
    assert 'http-equiv="refresh" content="0; url=watch/"' in page
    assert '<a href="watch/">' in page  # for a browser that does not follow it
    assert (docs / "watch" / "index.html").exists()


def test_docs_name_demo_videos_as_the_player_does():
    """A link to one video uses its title and length; a count of them is right."""
    page = (ROOT / "docs" / "watch" / "index.html").read_text(encoding="utf-8")
    demos = {
        i: (title, length)
        for i, title, length in re.findall(r'\["(\d[\w-]+)", "([^"]+)", "([\d:]+)"', page)
    }
    words = {5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten"}
    for doc in (ROOT / "docs").rglob("*.md"):
        text = doc.read_text(encoding="utf-8")
        for title, vid, length in re.findall(
            r"\[([^\]]+)\]\(https://[\w.]+/fathom/watch/#([\w-]+)\) \(([\d:]+)\)", text
        ):
            assert demos.get(vid) == (title, length), f"{doc.name}: {vid}"
        for line in text.splitlines():
            if "/fathom/watch/)" in line and (n := re.search(r"\b(\w+) short", line)):
                assert n[1] == words[len(demos)], f"{doc.name}: {line}"

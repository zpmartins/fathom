"""Live meeting capture (Task 10). Offline."""

from __future__ import annotations

import builtins
import os
import socket
import subprocess
import time
from datetime import datetime
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from test_cli import env, invoke  # noqa: F401
from test_session import call, fathom_env, script, tool_messages  # noqa: F401

from fathom.core.capture import Capture, CaptureSealed, open_captures
from fathom.core.session import FathomSession
from fathom.core.vault import Vault

T0 = datetime(2026, 12, 4, 14, 0, 0)


@pytest.fixture
def vault(tmp_path):
    v = Vault(tmp_path / "vault")
    v.init()
    return v


def test_start_creates_capture_file(vault):
    cap = Capture.start(vault, "Weekly: Sync", ["Ana", "João"], now=T0)
    assert cap.path.name == "2026-12-04-weekly-sync.capture.md"
    assert cap.path.parent == vault.root / "raw" / "meetings"
    text = cap.path.read_text(encoding="utf-8")
    assert text == (
        '---\ntype: capture\ntitle: "Weekly: Sync"\ndate: 2026-12-04\n'
        'started: "14:00"\nattendees: ["Ana", "João"]\nstatus: open\n---\n\n'
        "# Weekly: Sync\n\n"
    )
    assert cap.status == "open"
    again = Capture.start(vault, "Weekly: Sync", now=T0)
    assert again.path.name == "2026-12-04-weekly-sync-2.capture.md"


def test_line_format_and_markers(vault):
    cap = Capture.start(vault, "Sync", now=T0)
    line = cap.append("! budget cut 20% @Ana", now=datetime(2026, 12, 4, 14, 5, 12))
    assert line == "- [14:05:12] ! budget cut 20% @Ana"
    assert cap.append("   ", now=T0) == ""
    assert cap.append("two\n  lines\t here", now=T0) == "- [14:00:00] two lines here"
    assert cap.path.read_text(encoding="utf-8").endswith(
        "- [14:05:12] ! budget cut 20% @Ana\n- [14:00:00] two lines here\n"
    )


def test_append_under_50ms(vault):
    cap = Capture.start(vault, "Sync", now=T0)
    worst = 0.0
    for i in range(200):
        t = time.perf_counter()
        cap.append(f"line {i}", now=T0)
        worst = max(worst, time.perf_counter() - t)
    assert worst < 0.05


def test_append_never_calls_network_or_llm(vault, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network used")

    monkeypatch.setattr(socket, "socket", boom)
    cap = Capture.start(vault, "Sync", now=T0)
    for i in range(5):
        cap.append(f"x{i}", now=T0)
    assert cap.path.read_text(encoding="utf-8").count("- [") == 5


def test_seal_keeps_body_and_is_readonly(vault):
    cap = Capture.start(vault, "Sync", now=T0)
    cap.append("a", now=T0)
    before = cap.path.read_text(encoding="utf-8")
    body = before.split("---\n\n", 1)[1]
    assert cap.seal(now=datetime(2026, 12, 4, 15, 30)) is None
    after = cap.path.read_text(encoding="utf-8")
    assert after.endswith(body)
    assert 'status: sealed\nended: "15:30"\n---' in after
    assert cap.status == "sealed"
    assert cap.path.stat().st_mode & 0o777 == 0o444
    with pytest.raises(CaptureSealed):
        cap.append("late")
    with pytest.raises(CaptureSealed):
        cap.seal()
    # a fresh handle sees the seal too
    with pytest.raises(CaptureSealed):
        Capture(cap.path).append("late")


def test_transcript_copied_next_to_capture_and_readonly(vault, tmp_path):
    src = tmp_path / "call.vtt"
    src.write_text("WEBVTT\n", encoding="utf-8")
    cap = Capture.start(vault, "Sync", now=T0)
    dest = cap.seal(src, now=T0)
    assert dest == cap.path.parent / "2026-12-04-sync.transcript.vtt"
    assert dest.read_text(encoding="utf-8") == "WEBVTT\n"
    assert dest.stat().st_mode & 0o777 == 0o444
    assert cap.path.stat().st_mode & 0o777 == 0o444
    assert 'transcript: "2026-12-04-sync.transcript.vtt"' in cap.path.read_text(
        encoding="utf-8"
    )


def test_unsupported_transcript_leaves_capture_open(vault, tmp_path):
    src = tmp_path / "call.pdf"
    src.write_text("x")
    cap = Capture.start(vault, "Sync", now=T0)
    with pytest.raises(ValueError):
        cap.seal(src)
    assert cap.status == "open"
    assert cap.append("still works", now=T0)
    assert os.access(cap.path, os.W_OK)


def test_open_captures_sorted(vault):
    a = Capture.start(vault, "B talk", now=T0)
    b = Capture.start(vault, "A talk", now=T0)
    c = Capture.start(vault, "C talk", now=T0)
    c.seal()
    assert [x.path for x in open_captures(vault)] == [b.path, a.path]


def test_sealed_capture_never_modified(fathom_env):  # noqa: F811
    v = Vault(fathom_env.vault)
    cap = Capture.start(v, "Sync", now=T0)
    cap.append("a", now=T0)
    cap.seal()
    v.commit("fathom: meeting capture Sync")
    before = (cap.path.read_bytes(), cap.path.stat().st_mtime_ns)
    virt = v.virtual_path(cap.path)
    script(
        fathom_env,
        call("write_file", {"file_path": virt, "content": "pwned"}, "w1"),
        call(
            "edit_file", {"file_path": virt, "old_string": "a", "new_string": "b"}, "w2"
        ),
        AIMessage("ok"),
    )
    with FathomSession() as s:
        s.send("t1", "change the capture")
    assert (cap.path.read_bytes(), cap.path.stat().st_mtime_ns) == before
    msgs = {m.tool_call_id: m for m in tool_messages(fathom_env.model)}
    for cid in ("w1", "w2"):
        assert "Blocked by approval policy" in msgs[cid].content
    with pytest.raises(CaptureSealed):
        cap.append("late")


def _git_log(root: Path) -> list[str]:
    out = subprocess.run(
        ["git", "log", "--format=%s"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.splitlines()


def test_cli_eof_keeps_capture_open_and_resume_continues(env):  # noqa: F811
    r = invoke("meeting", "start", "Weekly Sync", "--attendee", "Ana", input="a\nb\n")
    assert r.exit_code == 0, r.output
    cid = next(p.stem for p in (env.vault / "raw" / "meetings").glob("*.capture.md"))
    path = env.vault / "raw" / "meetings" / f"{cid}.md"
    text = path.read_text(encoding="utf-8")
    assert text.count("] a\n") == 1 and text.count("] b\n") == 1
    assert "status: open" in text
    assert f"fathom meeting resume {cid}" in r.output
    listed = invoke("meeting", "list")
    assert cid in listed.output
    r2 = invoke("meeting", "resume", cid, input="c\n\n/end\n")
    assert r2.exit_code == 0, r2.output
    text = path.read_text(encoding="utf-8")
    assert text.count("- [") == 3 and "status: sealed" in text
    assert f"fathom meeting review {cid}" in r2.output
    assert _git_log(env.vault)[0] == "fathom: meeting capture Weekly Sync"
    bad = invoke("meeting", "resume", cid)
    assert bad.exit_code == 1
    # sealed, no wiki/meetings page yet -> still listed
    assert cid in invoke("meeting", "list").output
    (env.vault / "wiki" / "meetings").mkdir(parents=True, exist_ok=True)
    (env.vault / "wiki" / "meetings" / f"{cid.removesuffix('.capture')}.md").write_text(
        "x"
    )
    assert cid not in invoke("meeting", "list").output
    path.chmod(0o644)


def test_cli_end_with_missing_transcript_keeps_loop_going(env):  # noqa: F811
    r = invoke("meeting", "start", "Sync", input="a\n/end /nope/x.vtt\nb\n/quit\n")
    assert r.exit_code == 0, r.output
    cid = next(p.stem for p in (env.vault / "raw" / "meetings").glob("*.capture.md"))
    text = (env.vault / "raw" / "meetings" / f"{cid}.md").read_text(encoding="utf-8")
    assert "status: open" in text and text.count("- [") == 2
    assert "error" in r.output.lower()


def test_cli_keyboard_interrupt_keeps_open(env, monkeypatch):  # noqa: F811
    def raiser(prompt=""):
        raise KeyboardInterrupt

    monkeypatch.setattr(builtins, "input", raiser)
    r = invoke("meeting", "start", "Sync")
    assert r.exit_code == 0
    assert "Capture kept open" in r.output


def test_seal_is_atomic_and_retryable(vault, tmp_path, monkeypatch):
    src = tmp_path / "call.vtt"
    src.write_text("WEBVTT\n", encoding="utf-8")
    cap = Capture.start(vault, "Sync", now=T0)
    cap.append("a", now=T0)
    before = cap.path.read_bytes()
    folder = cap.path.parent
    names = sorted(p.name for p in folder.iterdir())
    real = os.replace
    calls = []

    def boom(a, b):
        calls.append(b)
        if Path(b) == cap.path:
            raise OSError("disk full")
        return real(a, b)

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        cap.seal(src, now=T0)
    assert calls
    monkeypatch.setattr(os, "replace", real)
    assert cap.path.read_bytes() == before
    assert cap.status == "open"
    assert sorted(p.name for p in folder.iterdir()) == names
    assert cap.append("b", now=T0)
    dest = cap.seal(src, now=T0)
    assert dest is not None and dest.exists() and cap.status == "sealed"


def test_cli_list_shows_open_before_sealed(env):  # noqa: F811
    v = Vault(env.vault)
    sealed = Capture.start(v, "Aaa", now=T0)
    sealed.seal()
    op = Capture.start(v, "Zzz", now=T0)
    lines = invoke("meeting", "list").output.split("\n")
    ids = [ln.split()[0] for ln in lines if ln.strip()]
    assert ids == [op.id, sealed.id]


def test_append_through_a_stale_handle_after_the_seal_is_refused(tmp_path):
    """A second handle (another request or process) that read the capture as
    open must not append to it once it is sealed."""
    from fathom.core.capture import Capture, CaptureSealed
    from fathom.core.vault import Vault

    v = Vault(tmp_path / "v")
    v.init()
    first = Capture.start(v, "Sync")
    other = Capture(first.path)
    other.append("typed early")
    first.seal()
    with pytest.raises(CaptureSealed):
        other.append("typed late")
    assert "typed late" not in first.path.read_text(encoding="utf-8")

from __future__ import annotations

from datetime import datetime

import pytest
import test_cli
from langchain_core.messages import AIMessage

from fathom.core.capture import Capture
from fathom.core.meetings import (
    MEETING_SECTIONS,
    Utterance,
    meeting_gaps,
    read_transcript,
)
from fathom.core.registry import builtin_agents_dir, discover_agents
from fathom.core.session import FathomSession
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault

env = test_cli.env
invoke = test_cli.invoke
call = test_cli.call

STEM = "2026-12-04-atlas-steering"
CAP_LINES = [
    "- [10:00:05] Budget cut of 20% proposed",
    "- [10:01:10] @ana says rollout slips",
]


def task(desc: str, cid: str, agent: str = "meetings") -> AIMessage:
    return call("task", {"description": desc, "subagent_type": agent}, cid)


def _w(vault: Vault, rel: str, text: str) -> None:
    p = vault.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture
def vault(tmp_path):
    v = Vault(tmp_path / "vault")
    v.root.mkdir()
    return v


def _capture(vault: Vault, lines=CAP_LINES, seal=True) -> Capture:
    cap = Capture.start(
        vault, "Atlas steering", ["Ana Silva"], now=datetime(2026, 12, 4, 10, 0)
    )
    for line in lines:
        stamp, text = line[3:].split("] ", 1)
        h, m, sec = (int(x) for x in stamp.split(":"))
        cap.append(text, now=datetime(2026, 12, 4, h, m, sec))
    if seal:
        cap.seal()
    return cap


def _page(
    discussion: str,
    actions: str,
    notes: str,
    status="draft",
    capture=f"[[{STEM}.capture]]",
) -> str:
    return (
        f'---\ntype: meeting\ntitle: Atlas steering\ndate: 2026-12-04\nattendees: ["[[Ana Silva]]"]\n'
        f'capture: "{capture}"\nstatus: {status}\n---\n\n'
        f"## Summary\nx\n\n## Decisions\n- y\n\n## Discussion by topic\n{discussion}\n\n"
        f"## Action items\n{actions}\n\n## Open questions\n- none\n\n## My notes\n{notes}\n"
    )


def test_read_vtt_and_teams_txt(tmp_path):
    vtt = tmp_path / "a.vtt"
    vtt.write_text(
        "WEBVTT\n\n1\n00:01:05.000 --> 00:01:09.000\n"
        "<v Ana Silva>concerned the 20% cut delays the rollout</v>\n\n"
        "2\n00:01:10.500 --> 00:01:12.000\n<v João Costa>agreed\nand more</v>\n\n"
        "01:20.000 --> 01:22.000\n<v Ana Silva>short form</v>\n",
        encoding="utf-8",
    )
    assert read_transcript(vtt) == [
        Utterance("Ana Silva", "concerned the 20% cut delays the rollout", "00:01:05"),
        Utterance("João Costa", "agreed and more", "00:01:10"),
        Utterance("Ana Silva", "short form", "00:01:20"),
    ]
    txt = tmp_path / "t.txt"
    txt.write_text(
        "Ana Silva  10:02\nthe cut is too deep\n\nJoão Costa  10:03\nwe disagree\nsecond line\n",
        encoding="utf-8",
    )
    assert read_transcript(txt) == [
        Utterance("Ana Silva", "the cut is too deep", "10:02"),
        Utterance("João Costa", "we disagree second line", "10:03"),
    ]
    plain = tmp_path / "p.txt"
    plain.write_text("Ana: hello\ncontinues here\nRui: bye\n", encoding="utf-8")
    assert read_transcript(plain) == [
        Utterance("Ana", "hello continues here", ""),
        Utterance("Rui", "bye", ""),
    ]
    with pytest.raises(ValueError):
        read_transcript(tmp_path / "x.pdf")


def test_read_docx(tmp_path):
    from docx import Document

    d = Document()
    d.add_paragraph("Ana: from word")
    d.add_paragraph("Rui  09:05")
    d.add_paragraph("reply")
    path = tmp_path / "t.docx"
    d.save(str(path))
    assert read_transcript(path) == [
        Utterance("Ana", "from word", ""),
        Utterance("Rui", "reply", "09:05"),
    ]


def test_read_transcript_tool_restricted(vault):
    _capture(vault)
    (vault.root / "raw/meetings/t.transcript.txt").write_text("Ana: hi\n")
    (vault.root / "secret.txt").write_text("Ana: no\n")
    tool = make_core_tools(vault)["read_transcript"]
    assert tool.invoke({"path": "/vault/raw/meetings/t.transcript.txt"}) == "Ana: hi"
    for bad in (
        "/vault/secret.txt",
        "/vault/raw/meetings/../../secret.txt",
        "/vault/raw/meetings/nope.txt",
    ):
        assert tool.invoke({"path": bad}).startswith("Error:")
    (vault.root / "raw/meetings/t.pdf").write_text("x")
    assert tool.invoke({"path": "/vault/raw/meetings/t.pdf"}).startswith("Error:")


def test_gaps_flag_unattributed_and_undated_actions(vault):
    _capture(vault)
    _w(
        vault,
        f"wiki/meetings/{STEM}.md",
        _page(
            "- [[Ana Silva]]: cut is too deep (inferred)\n- rollout slips (no speaker)\n- [[Rui]]: ok\n- [[Ana Silva]]: sure (confirmed)",
            "- [ ] Send plan\n- [ ] Call 👤 [[Rui]] 📅 2026-12-10\n- [ ] Maybe #unconfirmed",
            "\n".join(CAP_LINES[:1]),
        ),
    )
    gaps = meeting_gaps(vault, STEM)
    text = "\n".join(gaps)
    assert "only inferred" in text and "cut is too deep" in text
    assert "no speaker" in text and "rollout slips" in text
    assert "needs (confirmed)" in text and "[[Rui]]: ok" in text
    assert "Send plan" in text and "owner and due date" in text
    assert "Call" not in text and "Maybe" not in text
    assert "sure (confirmed)" not in text
    assert "@ana says rollout slips" in text  # second capture line missing
    assert meeting_gaps(vault, f"wiki/meetings/{STEM}.md") == gaps
    assert meeting_gaps(vault, f"/vault/wiki/meetings/{STEM}") == gaps
    assert (
        make_core_tools(vault)["meeting_gaps"].invoke({"page": STEM}).splitlines()[0]
        == f"- {gaps[0]}"
    )


def test_gaps_clear_when_unconfirmed_marked(vault):
    _capture(vault)
    _w(
        vault,
        f"wiki/meetings/{STEM}.md",
        _page(
            "- [[Ana Silva]]: cut is too deep (unconfirmed)\n- rollout slips (unconfirmed)",
            "- [ ] Send plan #unconfirmed",
            "\n".join(CAP_LINES),
        ),
    )
    assert meeting_gaps(vault, STEM) == []
    assert make_core_tools(vault)["meeting_gaps"].invoke({"page": STEM}) == "No gaps."
    # final pages may keep (inferred)
    page = vault.root / f"wiki/meetings/{STEM}.md"
    page.write_text(
        page.read_text()
        .replace("(unconfirmed)\n-", "(inferred)\n-", 1)
        .replace("draft", "final")
    )
    assert meeting_gaps(vault, STEM) == []


def test_gaps_require_verbatim_my_notes(vault):
    _capture(vault)
    notes = (
        "- [10:00:05] Budget cut of 20% proposed\n- [10:01:10] ana says rollout slips"
    )
    _w(vault, f"wiki/meetings/{STEM}.md", _page("- x (unconfirmed)", "", notes))
    gaps = meeting_gaps(vault, STEM)
    assert gaps == [f"My notes is missing the capture line verbatim: {CAP_LINES[1]}"]


def test_gaps_structure_and_missing_capture(vault):
    _w(vault, "wiki/meetings/m.md", "---\ntype: note\n---\n\n## Summary\nx\n")
    gaps = "\n".join(meeting_gaps(vault, "m"))
    for needle in ("`type`", "`date`", "`attendees`", "`capture`"):
        assert needle in gaps
    for h in MEETING_SECTIONS[1:]:
        assert f"## {h}" in gaps
    _w(
        vault,
        "wiki/meetings/n.md",
        _page("- a (unconfirmed)", "", "", capture="[[ghost.capture]]"),
    )
    gaps = meeting_gaps(vault, "n")
    assert len(gaps) == 1 and "ghost.capture" in gaps[0]
    assert "does not exist" in meeting_gaps(vault, "zzz")[0]


def test_agent_registered():
    result = discover_agents([builtin_agents_dir()])
    spec = next(s for s in result.agents if s.name == "meetings")
    assert spec.tools == ["files", "search", "meetings", "actions", "contacts"]
    assert "meeting-notes" in spec.skills
    for phase in ("Draft", "Report gaps", "Apply answers", "Compile"):
        assert f"## Phase: {phase}" in spec.prompt


def test_orchestrator_prompt_batches_questions():
    text = (builtin_agents_dir().parent / "orchestrator.md").read_text(encoding="utf-8")
    section = text.split("## Meetings", 1)[1].split("\n## ", 1)[0]
    assert "at most 3" in section and "Accept these notes?" in section


def test_review_open_capture_refused(env):
    cap = _capture(Vault(env.vault), seal=False)
    r = invoke("meeting", "review", cap.id)
    assert r.exit_code == 1 and "seal it first with /end" in r.output
    r = invoke("meeting", "review", "nope")
    assert r.exit_code == 1


def test_review_sends_message_with_transcript(env, monkeypatch):
    v = Vault(env.vault)
    cap = Capture.start(v, "Atlas steering", now=datetime(2026, 12, 4, 10, 0))
    cap.append("hello", now=datetime(2026, 12, 4, 10, 0, 5))
    src = env.tmp / "t.vtt"
    src.write_text("WEBVTT\n")
    cap.seal(src)
    sent = []

    def fake(session, console, thread_id, text):
        sent.append((thread_id, text))

    monkeypatch.setattr("fathom.cli.app.run_turn", fake)
    for given in (cap.id, cap.id.removesuffix(".capture")):
        assert invoke("meeting", "review", given).exit_code == 0
    assert (
        sent[0]
        == sent[1]
        == (
            f"meeting-{cap.id}",
            (
                f"Process the meeting capture /vault/raw/meetings/{cap.id}.md "
                f"(transcript: /vault/raw/meetings/{STEM}.transcript.vtt). "
                "Draft the notes, then run the clarify loop."
            ),
        )
    )


def test_review_pause_and_resume_keeps_answers(env):
    v = Vault(env.vault)
    cap = _capture(v)
    v.commit("capture")
    thread = f"meeting-{cap.id}"
    page_rel = f"/vault/wiki/meetings/{STEM}.md"
    draft = _page(
        "- [[Ana Silva]]: cut is too deep (inferred)\n- rollout slips (no speaker)",
        "- [ ] Send plan",
        "\n".join(CAP_LINES),
    )
    qs1 = [
        "Q1 who said the cut is too deep?",
        "Q2 who said rollout slips?",
        "Q3 owner of Send plan?",
    ]
    q4 = "Q4 due date of Send plan?"
    env.model.script.extend(
        [
            task(f"Process the meeting capture /vault/raw/meetings/{cap.id}.md", "t1"),
            call("write_file", {"file_path": page_rel, "content": draft}, "w1"),
            AIMessage("## Questions\n- Q1\n- Q2\n- Q3\n- Q4"),
            call("ask_user", {"questions": qs1}, "a1"),
            task("Apply answers: Q1 Ana Silva; Q2 unknown; Q3 Rui", "t2"),
            call(
                "edit_file",
                {
                    "file_path": page_rel,
                    "old_string": "cut is too deep (inferred)",
                    "new_string": "cut is too deep (confirmed)",
                },
                "e1",
            ),
            call(
                "edit_file",
                {
                    "file_path": page_rel,
                    "old_string": "- [ ] Send plan",
                    "new_string": "- [ ] Send plan 👤 [[Rui]]",
                },
                "e2",
            ),
            AIMessage("Applied. ## Questions\n- Q4"),
            call("ask_user", {"questions": [q4]}, "a2"),
        ]
    )
    with FathomSession() as s1:
        res = s1.send(thread, "go")
        assert res.interrupt and res.interrupt.payload["questions"] == qs1
        res = s1.resume(thread, {"answers": ["Ana Silva", "unknown", "Rui"]})
        assert res.interrupt and res.interrupt.payload["questions"] == [q4]
    # session closed with q4 pending; the draft already holds the first answers
    page = (env.vault / f"wiki/meetings/{STEM}.md").read_text(encoding="utf-8")
    assert "cut is too deep (confirmed)" in page and "Send plan 👤 [[Rui]]" in page

    env.model.script.extend([AIMessage("Notes are complete.")])
    r = invoke(
        "meeting", "review", cap.id.removesuffix(".capture"), input="2026-12-20\n"
    )
    assert r.exit_code == 0, r.output
    assert q4 in r.output and "Q1 who said" not in r.output
    assert "Notes are complete." in r.output
    with FathomSession() as s3:
        assert s3.pending(thread) is None

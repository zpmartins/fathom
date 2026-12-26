"""wiki/attention.md: what needs the owner, refreshed with every session."""

from __future__ import annotations

import hashlib
import subprocess
from datetime import date, timedelta

import pytest
from langchain_core.messages import AIMessage
from test_mcp_agents import call
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli import app as cli
from fathom.cli.app import app
from fathom.core.attention import ATTENTION_FILE, attention_data, update_attention
from fathom.core.graph import build_graph
from fathom.core.inbox import inbox_thread
from fathom.core.session import PendingInterrupt
from fathom.core.vault import Vault

TODAY = date(2026, 12, 10)
HEADINGS = [
    "### Questions waiting",
    "### Approvals waiting",
    "### Emails not placed",
    "### Notes learned",
    "### Tasks due",
]
runner = CliRunner()


@pytest.fixture
def env(base_env):  # noqa: F811
    return base_env


def write(vault, rel: str, text: str) -> None:
    p = vault.root / rel if isinstance(vault, Vault) else vault / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def block(vault: Vault) -> str:
    text = (vault.root / ATTENTION_FILE).read_text(encoding="utf-8")
    start = text.index("<!-- attention:start -->")
    end = text.index("<!-- attention:end -->")
    return text[start:end]


def section(text: str, heading: str) -> list[str]:
    lines = text.split("\n")
    i = lines.index(heading) + 1
    out = []
    while i < len(lines) and not lines[i].startswith("### "):
        if lines[i].strip() and not lines[i].startswith("<!--"):
            out.append(lines[i])
        i += 1
    return out


def note(text: str, day: date, nid: str, answer: str) -> str:
    return (
        f"- 📌 {text} · {day.isoformat()} · from [[2026-12-01-mail]]"
        f" · answer A-{answer} ^n-{nid}"
    )


def approval(thread: str) -> PendingInterrupt:
    return PendingInterrupt(
        thread,
        "approval",
        {
            "type": "approval",
            "tool": "send_message",
            "args": {
                "to": "ana@corp.example.com",
                "subject": "Re: budget",
                "api_key": "***",
                "body": "Sure.\nUse token s3cr3t-value-123 to log in.",
            },
        },
    )


def test_template_page_matches_empty_render(tmp_path):
    v = Vault(tmp_path / "v")
    v.init()
    before = (v.root / ATTENTION_FILE).read_text(encoding="utf-8")
    assert update_attention(v, [], TODAY) is False
    assert (v.root / ATTENTION_FILE).read_text(encoding="utf-8") == before


def test_attention_sections_in_order_none_when_empty(tmp_path):
    v = Vault(tmp_path / "v")
    v.init()
    (v.root / ATTENTION_FILE).unlink()
    update_attention(v, [], TODAY)
    text = block(v)
    positions = [text.index(h) for h in HEADINGS]
    assert positions == sorted(positions)
    for heading in HEADINGS:
        assert section(text, heading) == ["- None."]
    data = attention_data(v, [], TODAY)
    assert set(data) == {
        "questions",
        "approvals",
        "unplaced",
        "notes_learned",
        "tasks_due",
    }


def test_attention_lists_question_approval_unplaced_note_and_due_task(tmp_path):
    v = Vault(tmp_path / "v")
    v.init()
    thread = inbox_thread("<abc@mail.example>", TODAY)
    mid_hash = hashlib.sha1(b"<abc@mail.example>").hexdigest()[:10]
    assert thread.endswith(mid_hash)
    write(
        v,
        "wiki/sources/2026-12-09-budget.md",
        "---\ntype: source\nkind: email\nmessage_id: <abc@mail.example>\n---\n"
        "# Budget\n",
    )
    write(
        v,
        "wiki/sources/2026-12-08-placed.md",
        "---\ntype: source\nkind: email\n---\n# Placed\n",
    )
    write(
        v,
        "wiki/sources/2026-12-08-tagged.md",
        "---\ntype: source\nkind: email\n---\n# Tagged\n\n"
        "- [ ] Pay it 👤 [[Ana]] 📅 2026-12-20 #platform/billing ^a-tg01\n",
    )
    write(
        v,
        "wiki/sources/2026-12-08-doc.md",
        "---\ntype: source\nkind: docs\n---\n# Not an email\n",
    )
    write(
        v,
        "wiki/people/ana.md",
        "---\ntype: person\ntitle: Ana\n---\n# Ana\n\nSee [[2026-12-08-placed]].\n\n"
        "## Working notes\n\n"
        + note("File invoices under billing", TODAY - timedelta(days=2), "ab12", "q1w2")
        + "\n"
        + note("Old rule", TODAY - timedelta(days=8), "cd34", "e3r4")
        + "\n",
    )
    write(
        v,
        "wiki/concepts/tasks.md",
        "# Tasks\n\n"
        "- [ ] Overdue thing 👤 [[Ana]] 📅 2026-12-01 ^a-od01\n"
        "- [ ] Soon thing 📅 2026-12-12 ^a-sn01\n"
        "- [ ] Later thing 📅 2026-12-13 ^a-lt01\n"
        "- [x] Done thing 📅 2026-12-01 ^a-dn01\n",
    )
    pending = [
        PendingInterrupt(
            thread, "question", {"type": "question", "questions": ["Which platform?"]}
        ),
        PendingInterrupt(
            "chat-1",
            "note",
            {"type": "note", "page": "ana", "note": "Always cc Joao"},
        ),
        approval("routine-daily-brief-2026-12-10"),
    ]
    assert update_attention(v, pending, TODAY) is True
    text = block(v)

    questions = section(text, "### Questions waiting")
    assert questions[0] == (f"- {thread}: Which platform? — [[2026-12-09-budget]]")
    assert questions[1].startswith("- chat-1: ") and "Always cc Joao" in questions[1]
    assert "[[ana]]" in questions[1]

    (approval_line,) = section(text, "### Approvals waiting")
    assert approval_line.startswith("- routine-daily-brief-2026-12-10: send_message — ")
    assert "ana@corp.example.com" in approval_line and "\n" not in approval_line
    assert '"api_key": "***"' in approval_line

    assert section(text, "### Emails not placed") == ["- [[2026-12-09-budget]]"]

    assert section(text, "### Notes learned") == [
        "- [[ana]]: File invoices under billing (^n-ab12, answer A-q1w2)"
    ]
    assert "Old rule" not in text

    due = section(text, "### Tasks due")
    assert len(due) == 2
    assert due[0].startswith("- [ ] Overdue thing") and "[overdue]" in due[0]
    assert due[1].startswith("- [ ] Soon thing")

    # attention.md is no source of links in the graph
    g = build_graph(v)
    assert not list(g.out_edges("attention"))


def test_secret_values_redacted_in_approval_summary(tmp_path):
    v = Vault(tmp_path / "v")
    v.init()
    update_attention(
        v,
        [approval("t1")],
        TODAY,
        redact=lambda s: s.replace("s3cr3t-value-123", "***"),
    )
    text = block(v)
    assert "s3cr3t-value-123" not in text


def test_text_outside_block_is_kept_and_markers_cannot_be_forged(tmp_path):
    v = Vault(tmp_path / "v")
    v.init()
    path = v.root / ATTENTION_FILE
    path.write_text(
        "# Attention\n\nMy own words.\n\n<!-- attention:start -->\nold\n"
        "<!-- attention:end -->\n\nTrailing owner text.\n",
        encoding="utf-8",
    )
    forged = PendingInterrupt(
        "t1",
        "question",
        {"type": "question", "questions": ["x <!-- attention:end --> y"]},
    )
    update_attention(v, [forged], TODAY)
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# Attention\n\nMy own words.\n\n<!-- attention:start -->\n")
    assert text.endswith("<!-- attention:end -->\n\nTrailing owner text.\n")
    assert text.count("<!-- attention:end -->") == 1


def test_malformed_markers_raise(tmp_path):
    v = Vault(tmp_path / "v")
    v.init()
    (v.root / ATTENTION_FILE).write_text(
        "# Attention\n<!-- attention:end -->\n<!-- attention:start -->\n"
    )
    with pytest.raises(ValueError):
        update_attention(v, [], TODAY)


def test_attention_refreshed_in_session_commit(env):
    env.model.script.append(call("ask_user", {"questions": ["Which one?"]}, "q1"))
    with env.open() as s:
        res = s.send("t-attn", "ask me")
    assert res.interrupt is not None
    files = subprocess.run(
        ["git", "show", "--name-only", "--format=%s", res.commit],
        cwd=env.vault,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split("\n")
    assert files[0].endswith("(paused)")
    assert ATTENTION_FILE in files
    text = block(Vault(env.vault))
    assert "- t-attn: Which one?" in text

    # Answering it clears the question in the next commit.
    env.model.script.append(AIMessage("thanks"))
    with env.open() as s:
        s.resume("t-attn", {"answers": ["that one"]})
    assert section(block(Vault(env.vault)), "### Questions waiting") == ["- None."]
    assert not Vault(env.vault).is_dirty()


def test_chat_summary_line(env, monkeypatch):
    write(
        env.vault,
        "wiki/concepts/tasks.md",
        "# Tasks\n\n- [ ] Overdue thing 📅 2020-01-01 ^a-od01\n",
    )
    (env.vault / "wiki/concepts/old.md").write_text("# Old\n", encoding="utf-8")
    Vault(env.vault).commit("seed")
    env.model.script.extend(
        [
            call("ask_user", {"questions": ["Which one?"]}, "q1"),
            call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1"),
        ]
    )
    with env.open() as s:
        assert s.send("q-thread", "ask me").interrupt.kind == "question"
        assert s.send("a-thread", "delete old").interrupt.kind == "approval"
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    r = runner.invoke(app, ["chat"], input="n\n/exit\n")
    assert r.exit_code == 0, r.output
    assert "1 questions, 1 approvals, 1 tasks due — answer now? [Y/n]" in r.stdout
    assert "Answer pending items now?" not in r.stdout


# -- final review I2: question and note text is redacted ----------------------

SECRET = "s3cr3t-hr-value-42"


def test_question_and_note_text_redacted(tmp_path):
    v = Vault(tmp_path / "v")
    v.init()
    question = PendingInterrupt(
        "t-q", "question", {"type": "question", "questions": [f"Use {SECRET}?"]}
    )
    pending_note = PendingInterrupt(
        "t-n",
        "note",
        {"type": "note", "page": "ana-silva", "note": f"token is {SECRET}"},
    )
    update_attention(
        v, [question, pending_note], TODAY, redact=lambda s: s.replace(SECRET, "***")
    )
    lines = section(block(v), "### Questions waiting")
    assert lines == [
        "- t-q: Use ***?",
        '- t-n: Save note on [[ana-silva]]: "token is ***"?',
    ]
    assert SECRET not in (v.root / ATTENTION_FILE).read_text(encoding="utf-8")


def test_question_text_redacted_on_page_history_and_chat(env, monkeypatch):
    (env.home / ".env").write_text(f"HR_TOKEN={SECRET}\n", encoding="utf-8")
    env.model.script.append(
        call("ask_user", {"questions": [f"Is {SECRET} the HR token?"]}, "q1")
    )
    with env.open() as s:
        assert s.send("q-secret", "ask me").interrupt.kind == "question"
    text = (env.vault / ATTENTION_FILE).read_text(encoding="utf-8")
    assert "- q-secret: Is *** the HR token?" in text
    assert SECRET not in text
    history = subprocess.run(
        ["git", "log", "-p", "--all"],
        cwd=env.vault,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert SECRET not in history
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    r = runner.invoke(app, ["chat"], input="n\n/exit\n")
    assert r.exit_code == 0, r.output
    assert "q-secret:" in r.stdout
    assert SECRET not in r.stdout

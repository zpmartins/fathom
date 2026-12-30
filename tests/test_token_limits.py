"""Token limits per request and per agent (F-052). Offline (scripted model)."""

# ruff: noqa: F811
from __future__ import annotations

import sqlite3

import pytest
from langchain_core.messages import AIMessage
from test_mcp_agents import call, fathom_env, write_agent  # noqa: F401
from test_usage import client, reply, set_config  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import limits, usage
from fathom.core.config import ConfigError, load_config
from fathom.core.session import FathomSession
from fathom.core.settings import create_agent, remove_agent, set_cap, set_limits

runner = CliRunner()


def used(msg: AIMessage, tokens: int) -> AIMessage:
    msg.usage_metadata = {
        "input_tokens": tokens,
        "output_tokens": 0,
        "total_tokens": tokens,
    }
    return msg


def hand_to(agent: str, cid: str, tokens: int) -> AIMessage:
    msg = call("task", {"description": "look", "subagent_type": agent}, cid)
    return used(msg, tokens)


def rows(env) -> list[tuple]:
    with usage._db(env.home) as conn:
        return conn.execute("SELECT agent, request, input FROM calls").fetchall()


def test_calls_carry_their_agent_and_request(fathom_env):
    env = fathom_env
    write_agent(env, "scout", [])
    env.model.script += [hand_to("scout", "c1", 100), reply("found", 30, 5)]
    env.model.script += [reply("Here.", 200, 10), reply("Again.", 50, 0)]
    with FathomSession(env.home) as s:
        s.send("t1", "one")
        s.send("t1", "two")
    got = rows(env)
    assert [(a, n) for a, _, n in got] == [
        ("orchestrator", 100),
        ("scout", 30),
        ("orchestrator", 200),
        ("orchestrator", 50),
    ]
    requests = [r for _, r, _ in got]
    assert len(set(requests[:3])) == 1 and requests[3] != requests[0]
    by = {r["agent"]: r for r in usage.by_agent(env.home, load_config(env.home).budget)}
    assert by["orchestrator"]["calls"] == 3
    assert by["orchestrator"]["largest_request"] == 310
    assert by["scout"]["largest_request"] == 35
    assert usage.largest_request(env.home) == 345


def limited(env, thread: str, text: str = "one"):
    """A turn that must stop at a limit: its interrupt."""
    s = env.open()
    r = s.send(thread, text)
    assert r.interrupt is not None and r.interrupt.kind == "limit", r
    return s, r.interrupt.payload


def test_request_limit_counts_every_agent_and_go_on_adds_room(fathom_env):
    env = fathom_env
    set_config(env, extra="budget: {request_tokens: 150}\n")
    write_agent(env, "scout", [])
    env.model.script += [hand_to("scout", "c1", 100), used(AIMessage("found"), 60)]
    s, asked = limited(env, "t1")
    assert asked["agent"] == "orchestrator" and asked["handover"] is None
    assert "160 tokens used of 150 tokens" in asked["limits"][0]
    assert asked["more"] == "150 tokens"
    calls = len(env.model.seen)
    # 150 more: the next call is let through, and at 310 of 310 it asks again
    env.model.script.append(used(call("ls", {"path": "/"}, "l1"), 150))
    again = s.resume("t1", {"type": "go_on"}).interrupt
    assert len(env.model.seen) == calls + 1
    assert again is not None and "310 tokens used of 310" in again.payload["limits"][0]
    env.model.script.append(AIMessage("Done."))
    assert s.resume("t1", {"type": "go_on"}).reply == "Done."


def test_stop_ends_the_request_without_another_model_call(fathom_env):
    env = fathom_env
    write_agent(env, "scout", [])
    set_limits(env.home, {"request_tokens": 50}, "scout")
    step = used(call("ls", {"path": "/"}, "l1"), 60)
    env.model.script += [hand_to("scout", "c1", 1000), step]
    s, asked = limited(env, "t1")
    assert asked["agent"] == "scout" and len(asked["limits"]) == 1
    calls = len(env.model.seen)
    r = s.resume("t1", {"type": "stop"})
    assert r.interrupt is None and r.reply == limits.STOP_REPLY
    assert len(env.model.seen) == calls  # not even the main agent's
    env.model.script.append(AIMessage("Going on."))
    assert s.send("t1", "go on").reply == "Going on."
    notes = [m.content for m in env.model.seen[-1] if m.type == "tool"]
    assert any("do not do it yourself" in str(n) for n in notes)


def test_a_streamed_turn_pauses_and_stops_the_same_way(fathom_env):
    env = fathom_env
    write_agent(env, "scout", [])
    set_limits(env.home, {"monthly_tokens": 1}, "scout")
    usage.record(env.home, "main", "x", {"input": 5}, None, agent="scout")
    env.model.script.append(hand_to("scout", "c1", 1))
    s, events = env.open(), []
    r = s.send("t1", "one", events.append, lambda: False)
    assert r.interrupt.kind == "limit" and not r.stopped
    r = s.resume("t1", {"type": "stop"}, events.append, lambda: False)
    assert r.reply == limits.STOP_REPLY and not r.stopped and r.interrupt is None


def test_an_unknown_answer_stops(fathom_env):
    env = fathom_env
    set_limits(env.home, {"monthly_tokens": 1}, "orchestrator")
    usage.record(env.home, "main", "x", {"input": 5}, None, agent="orchestrator")
    s, asked = limited(env, "t1")
    assert asked["handover"] is None  # the main agent has nobody above it
    assert s.resume("t1", {"type": "handover"}).reply == limits.STOP_REPLY
    assert env.model.seen == []


def test_the_main_agent_takes_over_only_when_the_owner_says_so(fathom_env):
    env = fathom_env
    set_config(
        env,
        models=(
            "models:\n"
            "  main: {provider: anthropic, model: big, price: {input: 5, output: 25}}\n"
            "  fast: {provider: openai, model: small, price: {input: 0.5, output: 2}}\n"
        ),
    )
    write_agent(env, "scout", [])
    with (env.home / "agents" / "scout" / "agent.yaml").open("a") as fh:
        fh.write("model: fast\n")
    set_limits(env.home, {"monthly_tokens": 100}, "scout")
    usage.record(
        env.home, "fast", "small", {"input": 90, "output": 10}, 0.1, agent="scout"
    )
    env.model.script.append(reply("No agent needed.", 10, 1))
    s = env.open()
    assert s.send("t0", "hi").reply == "No agent needed."  # others are not limited

    env.model.script.append(hand_to("scout", "c1", 10))
    s, asked = limited(env, "t1")
    assert asked["model"].startswith("fast (openai:small), $0.5 in and $2 out")
    assert asked["handover"].startswith("main (anthropic:big), $5 in and $25 out")
    env.model.script.append(AIMessage("I did it myself."))
    assert s.resume("t1", {"type": "handover"}).reply == "I did it myself."
    assert "owner agreed that you" in str(env.model.seen[-1][-1].content)


def test_a_model_cap_covers_every_agent_on_it(fathom_env):
    env = fathom_env
    set_config(env)
    set_cap(env.home, "main", {"monthly_usd": 1.0})
    write_agent(env, "scout", [])
    usage.record(env.home, "main", "x", {"input": 1}, 2.5, agent="scout")
    s, asked = limited(env, "t1")
    assert asked["limits"] == ["This month, model main: $2.50 used of $1.00"]
    # 10% of the cap past what is used, although the use is far over the cap
    assert asked["more"] == "$0.10"
    env.model.script.append(reply("Fine.", 10, 0))
    assert s.resume("t1", {"type": "go_on"}).reply == "Fine."
    env.model.script.append(reply("Fine again.", 10, 0))
    assert s.send("t2", "more").reply == "Fine again."  # the room is the month's


def test_a_model_cap_refuses_a_call_that_cannot_ask(fathom_env):
    from fathom.core.models import chat_model_for
    from fathom.core.secrets import Secrets

    env = fathom_env
    set_cap(env.home, "main", {"monthly_tokens": 10})
    usage.record(env.home, "main", "x", {"input": 10}, None)
    model = chat_model_for(load_config(env.home), "main", Secrets(env.home), env.home)
    with pytest.raises(usage.BudgetExceeded, match="model main: 10 tokens"):
        model.invoke("describe this image")


def test_a_dry_run_is_refused_at_a_limit(fathom_env):
    from fathom.core import dry_run

    env = fathom_env
    set_limits(env.home, {"monthly_tokens": 1}, "orchestrator")
    usage.record(env.home, "main", "x", {"input": 5}, None, agent="orchestrator")
    with pytest.raises(usage.BudgetExceeded, match="limit reached"):
        dry_run.run(env.open(), "try it")


def test_two_agents_at_once_are_each_answered(fathom_env):
    env = fathom_env
    write_agent(env, "scout", [])
    set_limits(env.home, {"monthly_tokens": 1}, "scout")
    usage.record(env.home, "main", "x", {"input": 5}, None, agent="scout")
    both = hand_to("scout", "c1", 1)
    both.tool_calls = [*both.tool_calls, {**both.tool_calls[0], "id": "c2"}]
    env.model.script.append(both)
    s, _ = limited(env, "t1")
    seen = len(env.model.seen)
    r = s.resume("t1", {"type": "stop"})
    for _ in range(2):
        if r.interrupt is None:
            break
        r = s.resume("t1", {"type": "stop"})
    assert r.reply == limits.STOP_REPLY and len(env.model.seen) == seen


def test_a_limit_of_last_month_is_over(fathom_env):
    from datetime import datetime

    env = fathom_env
    set_limits(env.home, {"monthly_tokens": 100}, "orchestrator")
    old = datetime(2025, 1, 15).astimezone()
    usage.record(
        env.home, "main", "x", {"input": 500}, None, when=old, agent="orchestrator"
    )
    env.model.script.append(AIMessage("fine"))
    assert env.open().send("t1", "hi").reply == "fine"


def test_a_limit_raised_while_open_applies(fathom_env):
    env = fathom_env
    set_limits(env.home, {"monthly_tokens": 100}, "orchestrator")
    usage.record(env.home, "main", "x", {"input": 100}, None, agent="orchestrator")
    s, _ = limited(env, "t1")
    set_limits(env.home, {"monthly_tokens": 1000}, "orchestrator")
    env.model.script.append(AIMessage("fine"))
    assert s.send("t2", "hi").reply == "fine"


def test_a_resume_continues_its_request_after_a_restart(fathom_env):
    env = fathom_env
    set_config(env, extra="budget: {request_tokens: 100}\n")
    ask = used(call("ask_user", {"questions": ["Which one?"]}, "q1"), 120)
    env.model.script.append(ask)
    with FathomSession(env.home) as s:
        assert s.send("t1", "one").interrupt.kind == "question"
    with FathomSession(env.home) as s:  # restarted
        r = s.resume("t1", {"answers": ["the first"]})
        assert r.interrupt.kind == "limit"
        assert "120 tokens used of 100" in r.interrupt.payload["limits"][0]
    with FathomSession(env.home) as s:
        assert [p.kind for p in s.pending_threads()] == ["limit"]
        env.model.script.append(AIMessage("Done."))
        assert s.resume("t1", {"type": "go_on"}).reply == "Done."


def test_a_limit_after_an_agents_approval_keeps_the_step(fathom_env):
    env = fathom_env
    set_config(env, extra="budget: {request_tokens: 100}\n")
    write_agent(env, "scout", ["files"])
    page = env.vault / "wiki" / "x.md"
    page.parent.mkdir(exist_ok=True)
    page.write_text("# X\n", encoding="utf-8")
    ask = used(call("delete", {"file_path": "/vault/wiki/x.md"}, "d1"), 120)
    env.model.script += [hand_to("scout", "c1", 10), ask]
    with FathomSession(env.home) as s:
        assert s.send("t1", "one").interrupt.kind == "approval"
        r = s.resume("t1", {"type": "approve"})
        assert r.interrupt.kind == "limit" and not page.exists()
        page.write_text("# Written after\n", encoding="utf-8")
        r = s.resume("t1", {"type": "stop"})
        assert r.reply == limits.STOP_REPLY
        assert page.exists()  # the approved delete ran once


def test_an_older_usage_file_gets_the_new_columns(fathom_env):
    env = fathom_env
    conn = sqlite3.connect(env.home / usage.DB_FILE)
    conn.execute(
        "CREATE TABLE calls (at TEXT, month TEXT, day TEXT, profile TEXT, model TEXT,"
        " input INTEGER, output INTEGER, cache_read INTEGER, cache_write INTEGER,"
        " cost REAL, thread TEXT)"
    )
    month = usage.month_of()
    conn.execute(
        "INSERT INTO calls VALUES ('', ?, ?, 'main', 'x', 7, 1, 0, 0, 0.5, 't')",
        (month, f"{month}-01"),
    )
    conn.commit()
    conn.close()
    assert usage.month_cost(env.home) == 0.5
    usage.record(env.home, "main", "x", {"input": 3}, None, agent="scout", request="r")
    got = usage.by_agent(env.home, load_config(env.home).budget)
    assert {r["agent"]: r["input"] for r in got} == {"": 7, "scout": 3}


def test_a_broken_usage_file_does_not_stop_turns(fathom_env):
    env = fathom_env
    set_config(env, extra="budget: {request_tokens: 1}\n")
    (env.home / usage.DB_FILE).write_bytes(b"not a database at all, really" * 10)
    env.model.script.append(AIMessage("still works"))
    with FathomSession(env.home) as s:
        assert s.send("t1", "hi").reply == "still works"


def test_bad_limits_are_refused(fathom_env):
    set_config(fathom_env, extra="budget: {agents: {scout: {monthly_tokens: 0}}}\n")
    with pytest.raises(ConfigError):
        load_config(fathom_env.home)


def test_limits_go_with_a_deleted_agent(fathom_env):
    env = fathom_env
    create_agent(env.home, "scout", {"description": "looks", "prompt": "Look."})
    set_limits(env.home, {"monthly_tokens": 100}, "scout")
    assert load_config(env.home).budget.agents["scout"].monthly_tokens == 100
    remove_agent(env.home, "scout")
    assert "budget" not in (env.home / "config.yaml").read_text()


def test_cli_limits(fathom_env):
    env = fathom_env
    res = runner.invoke(app, ["agents", "limit", "--request", "500k"])
    assert res.exit_code == 0 and "500,000 tokens" in res.output, res.output
    res = runner.invoke(
        app, ["agents", "limit", "librarian", "--month", "2m", "--request", "1,000"]
    )
    assert "2,000,000 tokens a month, 1,000 tokens per request" in res.output
    res = runner.invoke(app, ["agents", "limit", "librarian", "--request", "none"])
    assert "no limit per request" in res.output
    budget = load_config(env.home).budget
    assert budget.request_tokens == 500_000
    assert budget.agents["librarian"].monthly_tokens == 2_000_000
    usage.record(env.home, "main", "x", {"input": 1_900_000}, None, agent="librarian")
    out = runner.invoke(app, ["usage"]).output
    assert "librarian" in out and "95%" in out
    for bad in (
        ["nobody", "--month", "5"],
        ["--month", "5"],
        ["librarian", "--month", "0"],
        ["librarian", "--month", "lots"],
    ):
        assert runner.invoke(app, ["agents", "limit", *bad]).exit_code != 0, bad


def test_web_limits(fathom_env, client):
    env = fathom_env
    d = client.get("/api/usage").json()
    names = {r["agent"] for r in d["by_agent"]}
    assert {"orchestrator", "general-purpose", "librarian"} <= names
    assert d["largest_request"] == 0 and d["budget"]["request_tokens"] is None

    url = "/api/settings/agents/librarian/limits"
    r = client.put(url, json={"monthly_tokens": 1000, "request_tokens": 100})
    assert r.status_code == 200, r.text
    r = client.put(url, json={"request_tokens": None})
    row = next(x for x in r.json()["by_agent"] if x["agent"] == "librarian")
    assert (row["monthly_tokens"], row["request_tokens"]) == (1000, None)
    usage.record(env.home, "main", "x", {"input": 850}, None, agent="librarian")
    row = next(
        x
        for x in client.get("/api/usage").json()["by_agent"]
        if x["agent"] == "librarian"
    )
    assert row["level"] == "warn" and row["share"] == pytest.approx(0.85)
    assert client.put(url, json={"monthly_tokens": 0}).status_code == 422
    assert client.put(url, json={"nope": 1}).status_code == 422
    nobody = "/api/settings/agents/nobody/limits"
    assert client.put(nobody, json={"monthly_tokens": 5}).status_code == 404

    r = client.put("/api/settings/budget", json={"request_tokens": 10})
    assert r.json()["budget"]["request_tokens"] == 10
    r = client.put("/api/settings/budget", json={"warn_at": 0.5})  # keeps it
    assert r.json()["budget"]["request_tokens"] == 10
    env.model.script.append(used(call("ls", {"path": "/"}, "l1"), 20))
    r = client.post("/api/threads/t-b/messages", json={"text": "hi"})
    intr = r.json()["interrupt"]
    assert r.status_code == 200 and intr["kind"] == "limit", r.text
    assert client.get("/api/approvals").json()["pending"][0]["kind"] == "limit"

    def answer(kind: str):
        body = {"interrupt_id": intr["id"], "value": {"type": kind}}
        return client.post("/api/approvals/t-b", json=body)

    assert answer("approve").status_code == 422
    assert answer("handover").status_code == 422  # not offered here
    assert answer("stop").json()["reply"] == limits.STOP_REPLY


def test_web_model_cap_survives_an_edit(fathom_env, client):
    url = "/api/settings/models/main"
    r = client.put(f"{url}/cap", json={"monthly_tokens": 5000, "monthly_usd": 2.5})
    assert r.status_code == 200, r.text
    r = client.put(f"{url}/cap", json={"monthly_usd": None})
    assert r.json()["models"][0]["cap"] == {"monthly_tokens": 5000, "monthly_usd": None}
    body = {"provider": "anthropic", "model": "y", "kind": "chat"}
    assert client.put(url, json=body).status_code == 200
    assert load_config(fathom_env.home).models["main"].cap.monthly_tokens == 5000
    client.put(f"{url}/cap", json={"monthly_tokens": None})
    assert "cap:" not in (fathom_env.home / "config.yaml").read_text()
    assert client.put(f"{url}/cap", json={"monthly_usd": 0}).status_code == 422
    nobody = "/api/settings/models/nope/cap"
    assert client.put(nobody, json={"monthly_usd": 1}).status_code == 422


def test_running_cost_per_agent(fathom_env, client):
    home = fathom_env.home
    usage.record(home, "main", "x", {"input": 10}, 2.0, agent="librarian")
    usage.record(home, "fast", "y", {"input": 30}, 0.5, agent="librarian")
    usage.record(home, "local", "z", {"input": 5}, None, agent="orchestrator")
    rows = {r["agent"]: r for r in client.get("/api/usage").json()["by_agent"]}
    lib = rows["librarian"]
    assert lib["cost"] == pytest.approx(2.5) and lib["unpriced_calls"] == 0
    assert [m["profile"] for m in lib["by_model"]] == ["main", "fast"]
    assert rows["orchestrator"]["cost"] is None
    assert rows["orchestrator"]["unpriced_calls"] == 1


def test_cli_answers_a_limit(fathom_env):
    env = fathom_env
    set_config(env, extra="budget: {request_tokens: 10}\n")
    env.model.script += [used(call("ls", {"path": "/"}, "l1"), 20), AIMessage("Done.")]
    res = runner.invoke(app, ["chat", "--thread", "t1"], input="hi\nx\ng\n/exit\n")
    assert "Token limit reached" in res.output and "Done." in res.output, res.output
    assert "[m]ain agent" not in res.output

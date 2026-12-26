"""Model usage, cost and the monthly budget cap. Offline (scripted model)."""

# ruff: noqa: F811
from __future__ import annotations

from datetime import datetime

import pytest
from langchain_core.messages import AIMessage
from test_mcp_agents import fathom_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import usage
from fathom.core.config import ConfigError, PriceCfg, load_config
from fathom.core.session import FathomSession

runner = CliRunner()

PRICED = (
    "models:\n"
    "  main: {provider: anthropic, model: x, price: {input: 3, output: 15, cache_read: 0.3}}\n"
)


def set_config(env, models: str = PRICED, extra: str = "") -> None:
    cfg = env.home / "config.yaml"
    text = cfg.read_text().replace(
        "models:\n  main: {provider: anthropic, model: x}\n", models
    )
    cfg.write_text(text + extra, encoding="utf-8")


def reply(text: str, inp: int, out: int, cache_read: int = 0) -> AIMessage:
    return AIMessage(
        text,
        usage_metadata={
            "input_tokens": inp,
            "output_tokens": out,
            "total_tokens": inp + out,
            "input_token_details": {"cache_read": cache_read},
        },
    )


def test_cost_of():
    price = PriceCfg(input=3, output=15, cache_read=0.3)
    got = usage.cost_of(
        price, {"input": 1_000_000, "output": 100_000, "cache_read": 400_000}
    )
    assert got == pytest.approx((600_000 * 3 + 400_000 * 0.3 + 100_000 * 15) / 1e6)
    assert usage.cost_of(None, {"input": 5}) is None
    # cache_read and cache_write default to the input price
    assert usage.cost_of(
        PriceCfg(input=2, output=0), {"input": 10, "cache_write": 4}
    ) == pytest.approx(20 / 1e6)


def test_turn_is_recorded_with_thread_and_cost(fathom_env):
    env = fathom_env
    set_config(env)
    env.model.script.append(reply("Hello.", 2000, 100, cache_read=1000))
    with FathomSession(env.home) as s:
        s.send("t-usage", "hi")
    data = usage.summary(env.home)
    assert data["calls"] == 1 and (data["input"], data["output"]) == (2000, 100)
    row = data["by_model"][0]
    assert (row["profile"], row["model"]) == ("main", "x")
    assert row["cost"] == pytest.approx((1000 * 3 + 1000 * 0.3 + 100 * 15) / 1e6)
    assert data["by_day"][0]["calls"] == 1
    assert data["months"] == [usage.month_of()]
    with usage._db(env.home) as conn:
        assert conn.execute("SELECT thread FROM calls").fetchone()[0] == "t-usage"


def test_unpriced_profile_counts_tokens_only(fathom_env):
    env = fathom_env
    env.model.script.append(reply("Hi.", 50, 5))
    with FathomSession(env.home) as s:
        s.send("t1", "hi")
    data = usage.summary(env.home)
    assert data["calls"] == 1 and data["cost"] == 0
    assert data["unpriced_calls"] == 1 and data["by_model"][0]["cost"] is None


def test_no_usage_reported_records_nothing(fathom_env):
    env = fathom_env
    env.model.script.append(AIMessage("No usage here."))
    with FathomSession(env.home) as s:
        s.send("t1", "hi")
    assert usage.summary(env.home)["calls"] == 0


def test_budget_stops_the_turn(fathom_env):
    env = fathom_env
    set_config(env, extra="budget: {monthly_usd: 1}\n")
    usage.record(env.home, "main", "x", {"input": 1, "output": 1}, 1.25)
    env.model.script.append(AIMessage("never sent"))
    calls = len(env.model.seen)
    with (
        FathomSession(env.home) as s,
        pytest.raises(usage.BudgetExceeded, match=r"\$1.25 of \$1.00"),
    ):
        s.send("t1", "hi")
    assert len(env.model.seen) == calls  # the model was not called


def test_budget_counts_this_month_only(fathom_env):
    env = fathom_env
    set_config(env, extra="budget: {monthly_usd: 1, warn_at: 0.5}\n")
    last_year = datetime(2025, 1, 15).astimezone()
    usage.record(env.home, "main", "x", {"input": 1}, 5.0, when=last_year)
    usage.record(env.home, "main", "x", {"input": 1}, 0.6)
    cfg = load_config(env.home)
    state = usage.budget_state(env.home, cfg.budget)
    assert state["level"] == "warn" and state["spent"] == pytest.approx(0.6)
    env.model.script.append(AIMessage("fine"))
    with FathomSession(env.home) as s:
        s.send("t1", "hi")  # under the cap: runs


def test_bad_price_and_budget_rejected(fathom_env):
    set_config(
        fathom_env,
        models="models:\n  main: {provider: anthropic, model: x, price: {input: -1, output: 1}}\n",
    )
    with pytest.raises(ConfigError):
        load_config(fathom_env.home)


def test_cli_usage(fathom_env):
    env = fathom_env
    set_config(env, extra="budget: {monthly_usd: 10}\n")
    res = runner.invoke(app, ["usage"])
    assert res.exit_code == 0, res.output
    assert "No model calls" in res.output
    usage.record(env.home, "main", "x", {"input": 1200, "output": 300}, 0.0081)
    res = runner.invoke(app, ["usage"])
    assert res.exit_code == 0, res.output
    assert "main" in res.output and "1,200" in res.output and "$0.0081" in res.output
    assert "$10.00" in res.output


# -- web -------------------------------------------------------------------------


@pytest.fixture
def client(fathom_env):
    from fastapi.testclient import TestClient
    from test_web_work import AUTH, TOKEN

    from fathom.web.app import create_app

    with TestClient(create_app(fathom_env.home, TOKEN)) as c:
        c.headers.update(AUTH)
        yield c


def test_web_usage_budget_and_prices(fathom_env, client):
    env = fathom_env
    d = client.get("/api/usage").json()
    assert d["calls"] == 0 and d["budget"]["cap"] is None and d["this_month"]
    assert d["priced"] == {"main": False}

    r = client.put("/api/settings/models/main/price", json={"input": 3, "output": 15})
    assert r.status_code == 200, r.text
    main = next(m for m in r.json()["models"] if m["name"] == "main")
    assert main["price"] == {
        "input": 3.0,
        "output": 15.0,
        "cache_read": None,
        "cache_write": None,
    }
    text = (env.home / "config.yaml").read_text()
    assert "price: {input: 3.0, output: 15.0}" in text

    r = client.put("/api/settings/budget", json={"monthly_usd": 20, "warn_at": 0.5})
    assert r.status_code == 200, r.text
    assert r.json()["budget"]["cap"] == 20 and r.json()["budget"]["warn_at"] == 0.5
    usage.record(env.home, "main", "x", {"input": 1, "output": 1}, 12.0)
    d = client.get("/api/usage").json()
    assert d["budget"]["level"] == "warn" and d["cost"] == pytest.approx(12.0)

    assert (
        client.put("/api/settings/budget", json={"monthly_usd": None}).json()["budget"][
            "cap"
        ]
        is None
    )
    assert "monthly_usd" not in (env.home / "config.yaml").read_text()
    assert client.delete("/api/settings/models/main/price").status_code == 200
    assert "price" not in (env.home / "config.yaml").read_text()

    assert (
        client.put(
            "/api/settings/models/nope/price", json={"input": 1, "output": 1}
        ).status_code
        == 422
    )
    assert (
        client.put("/api/settings/budget", json={"monthly_usd": -5}).status_code == 422
    )
    assert client.get("/api/usage", params={"month": "12/2026"}).status_code == 400
    assert (
        client.get("/api/usage", params={"month": "2025-01"}).json()["this_month"]
        is False
    )


def test_web_turn_refused_over_budget(fathom_env, client):
    env = fathom_env
    set_config(env, extra="budget: {monthly_usd: 1}\n")
    usage.record(env.home, "main", "x", {"input": 1}, 2.0)
    env.model.script.append(AIMessage("never"))
    r = client.post("/api/threads/t-b/messages", json={"text": "hi"})
    assert r.status_code == 429, r.text
    assert "monthly model budget reached" in r.json()["detail"]


def test_budget_change_applies_without_restart(fathom_env):
    env = fathom_env
    set_config(env, extra="budget: {monthly_usd: 1}\n")
    usage.record(env.home, "main", "x", {"input": 1}, 2.0)
    env.model.script.append(AIMessage("now it runs"))
    with FathomSession(env.home) as s:
        with pytest.raises(usage.BudgetExceeded):
            s.send("t1", "hi")
        from fathom.core.settings import set_budget

        set_budget(env.home, 10, None)  # raised while the session is open
        res = s.send("t2", "hi again")
    assert res.reply == "now it runs"


def test_anthropic_cache_write_split():
    from langchain_core.outputs import ChatGeneration, LLMResult

    msg = AIMessage(
        "x",
        usage_metadata={
            "input_tokens": 5100,
            "output_tokens": 10,
            "total_tokens": 5110,
            "input_token_details": {
                "cache_creation": 0,
                "ephemeral_5m_input_tokens": 5000,
            },
        },
    )
    got = usage._tokens(LLMResult(generations=[[ChatGeneration(message=msg)]]))
    assert got == {"input": 5100, "output": 10, "cache_read": 0, "cache_write": 5000}
    price = PriceCfg(input=3, output=15, cache_write=3.75)
    assert usage.cost_of(price, got) == pytest.approx(
        (100 * 3 + 5000 * 3.75 + 10 * 15) / 1e6
    )


def test_broken_usage_db_does_not_stop_turns(fathom_env):
    env = fathom_env
    set_config(env, extra="budget: {monthly_usd: 1}\n")
    (env.home / usage.DB_FILE).write_bytes(b"not a database at all, really" * 10)
    env.model.script.append(AIMessage("still works"))
    with FathomSession(env.home) as s:
        assert s.send("t1", "hi").reply == "still works"


def test_budget_put_without_cap_keeps_it(fathom_env, client):
    client.put("/api/settings/budget", json={"monthly_usd": 30})
    r = client.put("/api/settings/budget", json={"warn_at": 0.9})
    assert r.status_code == 200, r.text
    assert r.json()["budget"]["cap"] == 30 and r.json()["budget"]["warn_at"] == 0.9


def test_demo_calls_are_not_metered(fathom_env):
    from fathom.core import demo

    env = fathom_env
    set_config(env, extra="budget: {monthly_usd: 1}\n")
    usage.record(env.home, "main", "x", {"input": 1}, 5.0)  # over the cap
    with demo._offline_models([reply("scripted", 10, 1)]), FathomSession(env.home) as s:
        assert s.send("t1", "hi").reply == "scripted"
    assert usage.summary(env.home)["calls"] == 1  # only the seeded row

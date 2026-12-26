import os

import pytest

from fathom.core.config import ConfigError
from fathom.core.policy import (
    LOCKED_RULES,
    Policy,
    PolicyStore,
    Rule,
    ToolCall,
    load_default_policy,
    load_policy,
    normalize_vault_path,
)


def R(**kw):
    kw.setdefault("decision", "ask")
    return Rule(**kw)


def call(name, source="builtin", agent="librarian", args=None, system=None):
    return ToolCall(name, source, agent, args or {}, system)


def dec(rules, c, default="ask"):
    return Policy(default, rules).decide(c).decision


def default_policy():
    return load_default_policy()


def test_default_ask():
    assert Policy("ask", []).decide(call("x")).decision == "ask"
    v = Policy("deny", []).decide(call("x"))
    assert v.reason == "default → deny" and v.rule is None


def test_tool_beats_source():
    rules = [
        R(source="mcp:mail", decision="allow"),
        R(source="mcp:mail", tool="*send*", decision="ask"),
    ]
    assert dec(rules, call("send_message", "mcp:mail")) == "ask"
    assert dec(rules, call("get_message", "mcp:mail")) == "allow"


def test_agent_most_specific():
    rules = [
        R(tool="*draft*", decision="ask"),
        R(agent="inbox-calendar", tool="*draft*", decision="allow"),
    ]
    assert dec(rules, call("create_draft", agent="inbox-calendar")) == "allow"
    assert dec(rules, call("create_draft", agent="librarian")) == "ask"


def test_tie_deny_wins():
    rules = [
        R(tool="x", decision="allow"),
        R(tool="x", decision="deny"),
        R(tool="x", decision="ask"),
    ]
    assert dec(rules, call("x")) == "deny"
    assert dec(rules[:1] + rules[2:], call("x")) == "ask"


def test_star_tool_not_specific():
    rules = [R(tool="*", source="a", decision="allow"), R(source="a", decision="deny")]
    assert dec(rules, call("t", "a")) == "deny"


def test_when_condition():
    rules = [
        R(
            source="system:crm",
            tool="http_request",
            when="method == GET",
            decision="allow",
        ),
        R(source="system:crm", tool="http_request", decision="ask"),
    ]
    assert (
        dec(rules, call("http_request", "system:crm", args={"method": "GET"}))
        == "allow"
    )
    assert (
        dec(rules, call("http_request", "system:crm", args={"method": "POST"})) == "ask"
    )


def test_when_uses_system_agent_tool_source_ctx():
    r = R(tool="click", when="target in system.safe_actions", decision="allow")
    c = call("click", args={"target": "Next"}, system={"safe_actions": ["Next"]})
    assert dec([r], c) == "allow"
    assert (
        dec(
            [r],
            call("click", args={"target": "Del"}, system={"safe_actions": ["Next"]}),
        )
        == "ask"
    )
    r2 = R(
        tool="t",
        when="agent == librarian and source == builtin and tool == t",
        decision="deny",
    )
    assert dec([r2], call("t"), default="allow") == "deny"


def test_unknown_fails_closed():
    rules = [
        R(source="mcp:mail", decision="allow"),
        R(
            source="mcp:mail",
            tool="send_message",
            when="recipient not ends_with '@corp.com'",
            decision="ask",
        ),
    ]
    mk = lambda a: call("send_message", "mcp:mail", args=a)
    assert dec(rules, mk({})) == "ask"
    assert dec(rules, mk({"recipient": "x@corp.com"})) == "allow"
    assert dec(rules, mk({"recipient": "x@gmail.com"})) == "ask"


def test_allow_rule_never_matches_on_unknown():
    r = R(tool="http_request", when="method == GET", decision="allow")
    assert dec([r], call("http_request"), default="ask") == "ask"
    r = R(tool="http_request", when="method == GET", decision="deny")
    assert dec([r], call("http_request"), default="allow") == "deny"


def test_locked_raw_cannot_be_overridden():
    p = Policy("allow", [R(tool="write_file", decision="allow")])
    v = p.decide(call("write_file", args={"file_path": "/vault/raw/a.md"}))
    assert v.decision == "deny" and v.reason.startswith("locked:")


@pytest.mark.parametrize(
    "p",
    [
        "/vault/raw/a.md",
        "/vault/raw",
        "/vault/wiki/../raw/a.md",
        "/vault//raw/a.md",
        "/vault/./raw/a.md",
        "/vault/RAW/a.md",
        "/Vault/Raw",
        "vault/raw/a.md",
        "\\vault\\raw\\a.md",
        "/vault/raw/../raw/x",
        "/fathom/x",
        "/Fathom/x",
        "/fathom",
        "//fathom//x",
        "/x/../fathom/y",
    ],
)
@pytest.mark.parametrize("tool", ["write_file", "edit_file", "delete"])
def test_raw_path_tricks_denied(p, tool):
    pol = default_policy()
    assert pol.decide(call(tool, args={"file_path": p})).decision == "deny"
    assert pol.decide(call(tool, args={"path": p})).decision == "deny"


def test_locked_no_path_arg_denied():
    assert default_policy().decide(call("write_file", args={})).decision == "deny"


def test_locked_non_string_path_denied():
    assert (
        default_policy().decide(call("write_file", args={"file_path": 5})).decision
        == "deny"
    )


def test_non_raw_writes_and_reads_allowed():
    pol = default_policy()
    assert (
        pol.decide(call("write_file", args={"file_path": "/vault/wiki/a.md"})).decision
        == "allow"
    )
    assert (
        pol.decide(
            call("write_file", args={"file_path": "/vault/rawness/a.md"})
        ).decision
        == "allow"
    )
    assert (
        pol.decide(call("read_file", args={"file_path": "/vault/raw/a.md"})).decision
        == "allow"
    )
    assert (
        pol.decide(call("delete", args={"file_path": "/vault/wiki/a.md"})).decision
        == "ask"
    )
    assert pol.decide(call("unknown_tool", "mcp:x")).decision == "ask"


def test_locked_rules_shape():
    assert len(LOCKED_RULES) == 2 and all(
        r.locked and r.decision == "deny" for r in LOCKED_RULES
    )


@pytest.mark.parametrize(
    "raw,out",
    [
        ("/vault//raw/./a/../b", "/vault/raw/b"),
        ("/VAULT/RAW/x", "/vault/raw/x"),
        ("/vault/RAW/X", "/vault/raw/X"),
        ("/FATHOM/Y", "/fathom/Y"),
        ("a/b", "/a/b"),
        ("a\\b", "/a/b"),
        ("/vault/rawx", "/vault/rawx"),
        ("//a", "/a"),
        ("", "/"),
        ("/..", "/"),
    ],
)
def test_normalize(raw, out):
    assert normalize_vault_path(raw) == out


def test_args_not_mutated():
    args = {"file_path": "/vault//x"}
    Policy("ask", []).decide(call("write_file", args=args))
    assert args == {"file_path": "/vault//x"}


def test_path_condition_covers_file_path_and_path():
    r = R(
        tool="grep|read_file", when="path starts_with '/vault/secret/'", decision="deny"
    )
    p = Policy("allow", [r])
    assert (
        p.decide(call("read_file", args={"file_path": "/vault/x/../secret/a"})).decision
        == "deny"
    )
    assert (
        p.decide(call("grep", args={"path": "/vault/secret" + "/b"})).decision == "deny"
    )


def test_reason_and_str():
    r = R(source="mcp:mail", tool="*send*", decision="ask")
    assert str(r) == "source=mcp:mail tool=*send*"
    rules = [R(tool="a", decision="allow"), R(tool="b", decision="allow"), r]
    v = Policy("allow", rules).decide(call("do_send", "mcp:mail"))
    assert v.reason == "rule #3 (source=mcp:mail tool=*send*) → ask" and v.rule is r


def test_glob_alternatives():
    r = R(tool="foo|bar*", decision="deny")
    assert dec([r], call("barz"), "allow") == "deny"
    assert dec([r], call("foo"), "allow") == "deny"
    assert dec([r], call("xfoo"), "allow") == "allow"


# ---- load / save ----


def test_load_validation_errors(tmp_path):
    f = tmp_path / "a.yaml"
    bad = {
        "default: maybe\n": 1,
        "rules:\n  - {tool: x, decision: nope}\n": 2,
        "rules:\n  - {decision: allow}\n": 2,
        "rules:\n  - {tool: x, decision: allow, locked: true}\n": 2,
        "rules:\n  - {tool: x, decision: allow, bogus: 1}\n": 2,
        "rules:\n  - {tool: x, decision: allow}\n  - {tool: y, when: 'a ==', decision: allow}\n": 3,
        "rules:\n  - {tool: [x], decision: allow}\n": 2,
        "rules: x\n": 1,
        "extra: 1\n": 1,
    }
    for text, line in bad.items():
        f.write_text(text)
        with pytest.raises(ConfigError) as ei:
            load_policy(f)
        assert ei.value.line == line, text


def test_load_default_when_absent_is_ask(tmp_path):
    f = tmp_path / "a.yaml"
    f.write_text("rules:\n  - {tool: x, decision: allow}\n")
    assert load_policy(f).default == "ask"


def test_default_policy_loads():
    p = default_policy()
    assert p.default == "ask" and len(p.rules) >= 4


def test_save_roundtrip(tmp_path):
    f = tmp_path / "out" / "a.yaml"
    p = Policy(
        "deny", [R(tool="x", source="s", agent="a", when="m == GET", decision="allow")]
    )
    p.add_rule(R(tool="y", decision="ask"))
    p.save(f)
    assert f.read_text().startswith("default: deny")
    q = load_policy(f)
    assert q.default == "deny"
    assert [(r.tool, r.source, r.agent, r.when, r.decision) for r in q.rules] == [
        (r.tool, r.source, r.agent, r.when, r.decision) for r in p.rules
    ]
    assert not [x for x in f.parent.iterdir() if x.suffix == ".tmp"]


def test_save_skips_locked(tmp_path):
    p = Policy("ask", [])
    p.rules.append(LOCKED_RULES[0])
    p.save(tmp_path / "a.yaml")
    assert load_policy(tmp_path / "a.yaml").rules == []


def test_add_rule_rejects_locked():
    with pytest.raises(ValueError):
        Policy("ask", []).add_rule(LOCKED_RULES[0])


# ---- store ----


def _bump(f):
    st = f.stat()
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))


def test_store_copies_default(tmp_path):
    f = tmp_path / "sub" / "approvals.yaml"
    s = PolicyStore(f)
    assert f.exists() and s.current().default == "ask"


def test_bad_yaml_keeps_last_valid(tmp_path):
    f = tmp_path / "a.yaml"
    f.write_text("default: ask\nrules:\n  - {tool: x, decision: allow}\n")
    store = PolicyStore(f)
    good = store.current()
    f.write_text("default: ask\nrules:\n  - {tool: x, decision: bogus}\n")
    _bump(f)
    assert store.current() is good
    assert store.last_error is not None and store.last_error.line is not None
    f.write_text("default: deny\n")
    _bump(f)
    assert store.current().default == "deny" and store.last_error is None


def test_reload_on_change(tmp_path):
    f = tmp_path / "a.yaml"
    f.write_text("default: ask\nrules:\n  - {tool: x, decision: allow}\n")
    store = PolicyStore(f)
    assert store.current().decide(call("x")).decision == "allow"
    assert store.current() is store.current()
    f.write_text("default: ask\nrules:\n  - {tool: x, decision: deny}\n")
    _bump(f)
    assert store.current().decide(call("x")).decision == "deny"


def test_reload_on_size_change_same_mtime(tmp_path):
    f = tmp_path / "a.yaml"
    f.write_text("default: ask\n")
    store = PolicyStore(f)
    st = f.stat()
    f.write_text("default: allow\n")
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert store.current().default == "allow"


def test_first_load_failure_raises(tmp_path):
    f = tmp_path / "a.yaml"
    f.write_text("default: nope\n")
    with pytest.raises(ConfigError):
        PolicyStore(f)


# ---- review fix round 1 ----


@pytest.mark.parametrize(
    "cond,c,key",
    [
        (
            "agent == trusted",
            call("t", agent="evil", args={"agent": "trusted"}),
            "agent",
        ),
        (
            "source == builtin",
            call("t", "mcp:evil", args={"source": "builtin"}),
            "source",
        ),
        ("tool == safe", call("t", args={"tool": "safe"}), "tool"),
        ("system.ok == yes", call("t", args={"system": {"ok": "yes"}}), "system"),
    ],
)
def test_args_cannot_shadow_identity(cond, c, key):
    r = R(tool="t", when=cond, decision="allow")
    assert dec([r], c) == "ask"
    c2 = call("safe" if key == "tool" else "t", c.source, c.agent, args={}, system=None)
    assert dec([R(tool="*", when="args.x == 1", decision="allow")], c2) == "ask"


def test_args_reachable_via_args_prefix():
    r = R(tool="t", when="args.agent == trusted", decision="allow")
    assert dec([r], call("t", args={"agent": "trusted"})) == "allow"


def test_agent_star_not_specific():
    rules = [R(agent="*", decision="allow"), R(tool="send", decision="deny")]
    assert dec(rules, call("send"), default="ask") == "deny"


@pytest.mark.parametrize("bad", ["[allow]", "{a: b}", "1", "null"])
def test_unhashable_decision_is_config_error(tmp_path, bad):
    f = tmp_path / "a.yaml"
    f.write_text(f"rules:\n  - {{tool: x, decision: {bad}}}\n")
    with pytest.raises(ConfigError):
        load_policy(f)
    f.write_text(f"default: {bad}\n")
    with pytest.raises(ConfigError):
        load_policy(f)


def test_store_error_not_lost_on_next_call(tmp_path):
    f = tmp_path / "a.yaml"
    f.write_text("default: ask\n")
    store = PolicyStore(f)
    good = store.current()
    f.write_text("default: [ask]\n")
    _bump(f)
    assert store.current() is good and store.last_error is not None
    assert store.current() is good and store.last_error is not None


def test_store_detects_same_mtime_same_size_edit(tmp_path):
    f = tmp_path / "a.yaml"
    f.write_text("default: ask \n")
    store = PolicyStore(f)
    st = f.stat()
    f.write_text("default: deny\n")
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert store.current().default == "deny"


def test_set_rule_upserts_same_key_only():
    when_rule = R(tool="t", when="args.x == 1", decision="deny")
    other = R(tool="t", source="mcp:a", decision="deny")
    p = Policy(
        "ask",
        [R(tool="t", decision="ask"), when_rule, other, R(tool="t", decision="deny")],
    )
    p.set_rule(R(tool="t", decision="allow"))
    assert [
        r for r in p.rules if r.tool == "t" and r.source is None and r.when is None
    ] == [R(tool="t", decision="allow")]
    assert when_rule in p.rules and other in p.rules
    assert p.rules[-1] == R(tool="t", decision="allow")


def test_set_rule_leaves_locked_rules_and_rejects_locked():
    p = Policy("ask", [])
    p.rules.append(LOCKED_RULES[0])
    p.set_rule(R(tool="t", decision="allow"))
    assert LOCKED_RULES[0] in p.rules
    with pytest.raises(ValueError):
        p.set_rule(LOCKED_RULES[0])


# ---- final review C1 / I1 ----


def test_rhs_arg_named_like_literal_cannot_flip_allow():
    """Reviewer's exploit: args {method: DELETE, GET: DELETE} must not allow."""
    r = R(tool="http_request", when="method == GET", decision="allow")
    c = call("http_request", args={"method": "DELETE", "GET": "DELETE"})
    assert dec([r], c) == "ask"
    assert dec([r], call("http_request", args={"method": "GET"})) == "allow"


def test_tool_rule_outranks_agent_only_rule():
    """I1: {agent: researcher, allow} must not beat {source, tool: delete, deny}."""
    rules = [
        R(agent="researcher", decision="allow"),
        R(source="builtin", tool="delete", decision="deny"),
    ]
    wiki = {"file_path": "/vault/wiki/x.md"}  # not raw: locked rules stay out
    assert dec(rules, call("delete", agent="researcher", args=wiki)) == "deny"
    assert dec(rules, call("read_file", agent="researcher")) == "allow"


def test_specificity_order_tool_agent_when_source():
    """agent+tool+when beats agent+tool beats tool+when beats tool beats source."""
    full = R(agent="a", tool="t", when="args.x == 1", decision="deny")
    at = R(agent="a", tool="t", decision="allow")
    tw = R(tool="t", when="args.x == 1", decision="ask")
    t = R(tool="t", decision="deny")
    s = R(source="builtin", decision="allow")
    c = call("t", agent="a", args={"x": 1})
    assert dec([s, t, tw, at, full], c) == "deny"
    assert dec([s, t, tw, at], c) == "allow"
    assert dec([s, t, tw], c) == "ask"
    assert dec([s, t], c) == "deny"
    assert dec([s], c) == "allow"
    assert dec([R(agent="a", decision="allow"), tw], c) == "ask"


# ---- final review M3: protected vault files ask by default ----


@pytest.mark.parametrize("tool", ["write_file", "edit_file", "delete"])
@pytest.mark.parametrize(
    "path", ["/vault/AGENTS.md", "/vault/.gitignore", "/vault/.gitattributes"]
)
def test_default_policy_asks_for_vault_control_files(tool, path):
    pol = default_policy()
    v = pol.decide(call(tool, agent="orchestrator", args={"file_path": path}))
    assert v.decision == "ask", v.reason
    odd = "/vault//wiki/../" + path.rsplit("/", 1)[1]
    assert pol.decide(call(tool, args={"file_path": odd})).decision == "ask"


def test_default_policy_other_writes_still_allowed():
    pol = default_policy()
    for tool in ("write_file", "edit_file"):
        c = call(tool, args={"file_path": "/vault/wiki/concepts/x.md"})
        assert pol.decide(c).decision == "allow"
    c = call("delete", args={"file_path": "/vault/wiki/concepts/x.md"})
    assert pol.decide(c).decision == "ask"


def test_shadow_check_ignores_locked_and_when_rules():
    pol = Policy(
        "ask",
        [
            R(source="builtin", tool="delete", decision="allow"),
            R(source="builtin", tool="delete", when="path == '/x'", decision="ask"),
        ],
    )
    v = pol.shadow_check(call("delete"))
    assert v.decision == "allow"
    assert pol.decide(call("delete")).decision == "deny"  # locked, path unknown


@pytest.mark.parametrize(
    "raw,out",
    [
        ("/vault/WIKI/Systems/x.md", "/vault/wiki/systems/x.md"),
        ("/vault/wiki//systems/X.md", "/vault/wiki/systems/X.md"),
        ("/vault/wiki/systemsx/a.md", "/vault/wiki/systemsx/a.md"),
    ],
)
def test_normalize_folds_system_pages(raw, out):
    assert normalize_vault_path(raw) == out


def test_default_policy_with_system_page_floor():
    """approvals.yaml alone allows the write; the locked floor (applied by the
    middleware) is not a rule and is never saved to the file."""
    from fathom.core.policy import locked_floor

    page = {"file_path": "/vault/wiki/systems/x.md"}
    assert locked_floor("write_file", page)[0] == "deny"
    assert locked_floor("read_file", page) is None
    assert locked_floor("write_file", {"file_path": "/vault/wiki/a.md"}) is None
    assert locked_floor("write_file", {})[0] == "ask"

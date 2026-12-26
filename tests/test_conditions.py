import pytest

from fathom.core.conditions import ConditionError, compile_condition
from fathom.core.config import ConfigError
from fathom.core.policy import load_policy


@pytest.mark.parametrize(
    "expr,ctx,expected",
    [
        ("method != 'GET'", {"args": {"method": "POST"}}, True),
        ("method == GET", {"args": {"method": "GET"}}, True),
        ("path starts_with '/vault/raw/'", {"args": {"path": "/vault/raw/a"}}, True),
        (
            "recipient not ends_with '@corp.com'",
            {"args": {"recipient": "x@gmail.com"}},
            True,
        ),
        (
            "target in system.safe_actions",
            {"args": {"target": "Search"}, "system": {"safe_actions": ["Search"]}},
            True,
        ),
        ("count > 3 and not flag", {"args": {"count": 5, "flag": False}}, True),
        ("missing == 'x'", {"args": {}}, False),
        # None semantics
        ("missing != 'x'", {"args": {}}, False),
        ("'x' != args.missing", {"args": {}}, False),
        ("args.m != args.n", {"args": {}}, False),
        ("args.m == args.m", {"args": {}}, False),
        ("m == m", {"args": {"m": None}}, False),
        ("m != 'x'", {"args": {"m": None}}, False),
        ("missing > 1", {"args": {}}, False),
        ("missing < 1", {"args": {}}, False),
        ("args.missing in [1, 2]", {"args": {}}, False),
        ("args.missing not in [1, 2]", {"args": {}}, False),
        ("args.missing starts_with 'a'", {"args": {}}, False),
        ("args.missing not starts_with 'a'", {"args": {}}, False),
        ("args.missing not ends_with 'a'", {"args": {}}, False),
        ("a.b.c == 'x'", {"args": {}}, False),
        ("x in system.nope", {"args": {"x": 1}}, False),
        ("x not in system.nope", {"args": {"x": 1}}, False),
        # dotted paths and resolution order
        ("args.method == 'GET'", {"args": {"method": "GET"}}, True),
        ("tool == 'web'", {"args": {}, "tool": "web"}, True),
        ("tool == 'x'", {"args": {"tool": "x"}, "tool": "web"}, False),
        ("args.tool == 'x'", {"args": {"tool": "x"}, "tool": "web"}, True),
        ("agent == researcher", {"args": {}, "agent": "researcher"}, True),
        ("zzz == zzz", {"args": {}}, False),  # left unresolved -> None
        ("x == zzz", {"args": {"x": "zzz"}}, True),
        ("target in [Search, Next]", {"args": {"target": "Next"}}, True),
        ("[a] == x", {"args": {"x": 1}}, False),
        ("source.name == 'a'", {"args": {}, "source": "str"}, False),
        # type mismatches
        ("n > 'a'", {"args": {"n": 3}}, False),
        ("n starts_with 'a'", {"args": {"n": 3}}, False),
        ("n not starts_with 'a'", {"args": {"n": 3}}, False),
        ("n in 'abc'", {"args": {"n": 3}}, False),
        ("flag == 1", {"args": {"flag": True}}, False),
        ("n == 1.0", {"args": {"n": 1}}, True),
        ("n < 10", {"args": {"n": 3}}, True),
        # in / not in
        ("'b' in 'abc'", {}, True),
        ("'z' not in 'abc'", {}, True),
        ("x in [a, 'b']", {"args": {"x": "a"}}, True),
        ("x not in ['a', 'b']", {"args": {"x": "c"}}, True),
        ("x in []", {"args": {"x": "c"}}, False),
        # literals
        ("flag == true", {"args": {"flag": True}}, True),
        ("flag == false", {"args": {"flag": False}}, True),
        ("n == -2", {"args": {"n": -2}}, True),
        ('s == "it\'s"', {"args": {"s": "it's"}}, True),
        # bool logic and parentheses
        ("a or b and c", {"args": {"a": True, "b": False, "c": False}}, True),
        ("(a or b) and c", {"args": {"a": True, "b": False, "c": False}}, False),
        ("not (a and b)", {"args": {"a": True, "b": False}}, True),
        ("not not a", {"args": {"a": True}}, True),
        ("a", {"args": {"a": ""}}, False),
        ("args.missing", {"args": {}}, False),
        ("missing", {"args": {}}, False),
        ("not missing", {"args": {}}, False),
        ("method != 'GET'", {"args": {}}, False),
        ("'GET' != args.method", {"args": {}}, False),
        ("not (method == 'GET')", {"args": {}}, False),
        ("not method == 'GET'", {"args": {}}, False),
        ("not method != 'GET'", {"args": {}}, False),
        ("method == 'GET' or true", {"args": {}}, True),
        ("method == 'GET' and false", {"args": {}}, False),
        ("method == 'GET' or false", {"args": {}}, False),
        ("method == 'GET' and true", {"args": {}}, False),
        ("not (method == 'GET' and false)", {"args": {}}, True),
        ("not (method == 'GET' or true)", {"args": {}}, False),
        ("not method == 'GET'", {"args": {"method": "POST"}}, True),
        ("not method", {"args": {"method": ""}}, True),
        ("recipient not ends_with '@corp.com'", {"args": {}}, False),
        ("path not starts_with '/vault/'", {"args": {}}, False),
        ("method", {"args": {}}, False),
        ("not method", {"args": {}}, False),
        ("target not in [args.m, 'z']", {"args": {"target": "a"}}, False),
        ("not (target in [args.m, 'z'])", {"args": {"target": "a"}}, False),
        ("target not in [args.m]", {"args": {"target": "a"}}, False),
        ("'a' not in [b, c]", {"args": {}}, True),  # RHS bare words: literals
        ("target in [args.m, 'a']", {"args": {"target": "a"}}, True),
        ("target in [args.m, 'z']", {"args": {"target": "a"}}, False),
        (
            "t not in system.s",
            {"args": {"t": "a"}, "system": {"s": [None, "z"]}},
            False,
        ),
        ("t not in ['y', 'z']", {"args": {"t": "a"}}, True),
        ("a", {"args": {"a": "x"}}, True),
    ],
)
def test_eval(expr, ctx, expected):
    assert compile_condition(expr).evaluate(ctx) is expected


@pytest.mark.parametrize(
    "src",
    [
        "__import__('os')",
        "a ** b",
        "",
        "   ",
        "a.__class__ == 1",
        "args._x == 1",
        "_x == 1",
        "len(a) > 1",
        "a == b c",
        "(a == b",
        "a == b)",
        "a ==",
        "== a",
        "a == 'unterminated",
        "a = b",
        "a && b",
        "a ; b",
        "a == [1, 2",
        "a not b",
        "a and",
        "a == b == c",
        "a.b(c)",
        "a.",
        "a == 1.2.3",
        "a @ b",
        "(" * 5000 + "a" + ")" * 5000,
    ],
)
def test_rejects(src):
    with pytest.raises(ConditionError):
        compile_condition(src)


def test_condition_error_is_value_error():
    assert issubclass(ConditionError, ValueError)


def test_never_executes_code():
    cond = compile_condition("x == 'a'")
    assert cond.evaluate({"args": {"x": object()}}) is False


def test_evaluate3_tristate():
    c = compile_condition("method == GET")
    assert c.evaluate3({"args": {"method": "GET"}}) is True
    assert c.evaluate3({"args": {"method": "POST"}}) is False
    assert c.evaluate3({"args": {}}) is None
    assert c.evaluate({"args": {}}) is False


# ---- final review C1: RHS bare words are literals only ----


@pytest.mark.parametrize(
    "expr,ctx,expected",
    [
        # an argument named like the RHS word cannot change the literal
        ("method == GET", {"args": {"method": "DELETE", "GET": "DELETE"}}, False),
        ("method != GET", {"args": {"method": "GET", "GET": "x"}}, False),
        ("t in [Search, Next]", {"args": {"t": "rm", "Search": "rm"}}, False),
        ("t in [Search, Next]", {"args": {"t": "Next", "Next": "zz"}}, True),
        # literal on the left: bare RHS words are literals too
        ("'a' not in [b, c]", {"args": {"b": "a"}}, True),
        ("'b' in [b, c]", {"args": {}}, True),
        # reserved names on the RHS are literal strings, not ctx lookups
        ("args.who == agent", {"args": {"who": "agent"}, "agent": "lib"}, True),
        ("args.who == agent", {"args": {"who": "lib"}, "agent": "lib"}, False),
        ("args.t == tool", {"args": {"t": "web"}, "tool": "web"}, False),
        ("args.s == source", {"args": {"s": "source"}, "source": "x"}, True),
        # dotted RHS paths still resolve
        ("t in system.safe", {"args": {"t": "a"}, "system": {"safe": ["a"]}}, True),
        ("args.a == args.b", {"args": {"a": 1, "b": 1}}, True),
        # left side unchanged: bare word from args, reserved from ctx
        ("tool == web", {"args": {"tool": "x"}, "tool": "web"}, True),
    ],
)
def test_rhs_bare_word_is_literal(expr, ctx, expected):
    assert compile_condition(expr).evaluate(ctx) is expected


def test_literal_left_bare_right_rejected():
    with pytest.raises(ConditionError, match="literal on the left of '=='"):
        compile_condition("'DELETE' == method")
    with pytest.raises(ConditionError, match="write it as method == 'DELETE'"):
        compile_condition("'DELETE' == method")
    with pytest.raises(ConditionError, match="literal on the left"):
        compile_condition("3 < count")
    with pytest.raises(ConditionError, match="literal on the left"):
        compile_condition("'x' != missing")


def test_literal_left_literal_right_still_ok():
    assert compile_condition("'a' == 'a'").evaluate({}) is True
    assert compile_condition("'a' in [x, y]").evaluate({}) is False
    assert compile_condition("'a' == args.x").evaluate({"args": {"x": "a"}})


def test_policy_file_with_literal_left_reports_line(tmp_path):
    f = tmp_path / "a.yaml"
    f.write_text(
        "rules:\n  - {tool: x, decision: allow}\n"
        "  - {tool: y, when: \"'DELETE' == method\", decision: deny}\n"
    )
    with pytest.raises(ConfigError) as ei:
        load_policy(f)
    assert ei.value.line == 3
    assert "literal on the left" in str(ei.value)

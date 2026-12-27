"""v1.2.0 安全表达式、变量作用域与字段插值测试。"""

import math
import pytest

from app import expressions
from app.expressions import (ExpressionError, VariableScope, coerce_param,
                             evaluate, render_template, resolve_field,
                             validate_expression_syntax, validate_template_syntax,
                             validate_variable_name)


def test_arithmetic_compare_bool_ternary_and_functions():
    env = {"a": 7, "b": 2, "name": "abc", "flag": True}
    assert evaluate("1 + 2 * 3", env) == 7
    assert evaluate("(1 + 2) * 3", env) == 9
    assert evaluate("7 // 2", env) == 3
    assert evaluate("7 % 2", env) == 1
    assert evaluate("-2 ** 2", env) == -4
    assert evaluate("a / b", env) == 3.5
    assert evaluate("a > 5 and b < 3", env) is True
    assert evaluate("not flag or a == 7", env) is True
    assert evaluate("1 < a < 10", env) is True
    assert evaluate("'bc' in name", env) is True
    assert evaluate("'x' not in name", env) is True
    assert evaluate("10 if a > 5 else 20", env) == 10
    assert evaluate("len(name)", env) == 3
    assert evaluate("int('12') + int(3.9)", env) == 15
    assert evaluate("float('2.5')", env) == 2.5
    assert evaluate("str(12) + 'x'", env) == "12x"
    assert evaluate("str(None)", env) == ""
    assert evaluate("bool(0)", env) is False
    assert evaluate("abs(-3.5)", env) == 3.5
    assert evaluate("min(3, 1, 2)", env) == 1
    assert evaluate("max('a', 'c', 'b')", env) == "c"
    assert evaluate("round(2.345, 2)", env) == 2.35
    assert evaluate("round(7.6)", env) == 8
    assert evaluate("contains(name, 'b')", env) is True
    assert evaluate("startswith(name, 'ab')", env) is True
    assert evaluate("endswith(name, 'bc')", env) is True
    assert len(evaluate("format_time('%Y')", env)) == 4
    assert 1 <= evaluate("random_int(1, 3)", env) <= 3
    assert evaluate("None", env) is None
    assert evaluate("True", env) is True


def test_short_circuit_executes_only_needed_branch():
    # 右侧是除零错误，但 and/or 短路不应触发
    assert evaluate("False and 1 / 0", {}) is False
    assert evaluate("True or 1 / 0", {}) is True
    assert evaluate("True and 5", {}) == 5
    assert evaluate("False or 6", {}) == 6
    assert evaluate("False or 0", {}) == 0


@pytest.mark.parametrize("expr", [
    "__import__('os')",
    "eval('1')",
    "exec('x=1')",
    "open('x')",
    "__builtins__",
    "().__class__",
    "a.b",
    "[1, 2]",
    "{1: 2}",
    "(x for x in a)",
    "[x for x in a]",
    "lambda x: x",
    "a[0]",
    "min(x=1)",
    "min(*[1, 2])",
    "1 +",
    "",
    "   ",
    "'unterminated",
    "1 if True",
    "~1",
    "1 << 2",
    "1 & 2",
])
def test_invalid_syntax_and_unsafe_ast_rejected(expr):
    with pytest.raises(ExpressionError):
        validate_expression_syntax(expr)
    with pytest.raises(ExpressionError):
        evaluate(expr, {"a": [1], "x": 2})


def test_length_and_variable_name_validation():
    with pytest.raises(ExpressionError):
        validate_expression_syntax("1+" * expressions.MAX_EXPRESSION_LENGTH)
    with pytest.raises(ExpressionError):
        evaluate("x", {})
    with pytest.raises(ExpressionError):
        evaluate("missing + 1", {"x": 1})
    assert evaluate("x + 1", {"x": 2}) == 3
    assert validate_variable_name("abc_1") == "abc_1"
    with pytest.raises(ExpressionError):
        validate_variable_name("1abc")
    with pytest.raises(ExpressionError):
        validate_variable_name("中文")
    with pytest.raises(ExpressionError):
        validate_variable_name("if")
    with pytest.raises(ExpressionError):
        validate_variable_name("len")
    with pytest.raises(ExpressionError):
        validate_variable_name("run_id")
    with pytest.raises(ExpressionError):
        validate_variable_name("x" * 40)


def test_runtime_limits_and_errors():
    with pytest.raises(ExpressionError, match="指数"):
        evaluate("2 ** 101", {})
    with pytest.raises(ExpressionError, match="字符串过长"):
        evaluate("'x' * 100001", {})
    with pytest.raises(ExpressionError, match="字符串过长"):
        evaluate("100001 * 'x'", {})
    with pytest.raises(ExpressionError, match="除数为零"):
        evaluate("1 / 0", {})
    with pytest.raises(ExpressionError, match="除数为零"):
        evaluate("1 // 0", {})
    with pytest.raises(ExpressionError, match="整数结果过大"):
        evaluate("(10 ** 100) ** 100", {})
    with pytest.raises(ExpressionError, match="有限数字"):
        evaluate("1e308 * 10", {})
    with pytest.raises(ExpressionError, match="类型不匹配"):
        evaluate("1 + 'a'", {})
    with pytest.raises(ExpressionError, match="类型不匹配"):
        evaluate("-'a'", {})
    with pytest.raises(ExpressionError, match="步骤过多"):
        evaluate("-" * 300 + "1" + " + 1" * 400, {})
    with pytest.raises(ExpressionError, match="只支持字符串"):
        evaluate("len(1)", {})
    with pytest.raises(ExpressionError):
        evaluate("int('abc')", {})
    with pytest.raises(ExpressionError):
        evaluate("float(True)", {})
    with pytest.raises(ExpressionError):
        evaluate("float('nan')", {})
    with pytest.raises(ExpressionError):
        evaluate("abs(True)", {})
    with pytest.raises(ExpressionError):
        evaluate("abs('x')", {})
    with pytest.raises(ExpressionError):
        evaluate("min()", {})
    with pytest.raises(ExpressionError):
        evaluate("max(1, 'a')", {})
    with pytest.raises(ExpressionError):
        evaluate("round('a')", {})
    with pytest.raises(ExpressionError):
        evaluate("round(1.2, 'a')", {})
    with pytest.raises(ExpressionError):
        evaluate("round(1.2, 20)", {})
    with pytest.raises(ExpressionError):
        evaluate("random_int(1.5, 3)", {})
    with pytest.raises(ExpressionError):
        evaluate("random_int(3, 1)", {})
    with pytest.raises(ExpressionError):
        evaluate("format_time(1)", {})


def test_coerce_param_and_scope():
    assert coerce_param("12", "int", "n") == 12
    assert coerce_param(" 5 ", "int", "n") == 5
    assert coerce_param(3.0, "int", "n") == 3
    assert coerce_param(3, "float", "n") == 3.0
    assert coerce_param("3.5", "float", "n") == 3.5
    assert coerce_param("true", "bool", "b") is True
    assert coerce_param("否", "bool", "b") is False
    assert coerce_param(0, "bool", "b") is False
    with pytest.raises(ExpressionError):
        coerce_param(True, "int", "n")
    with pytest.raises(ExpressionError):
        coerce_param(1.2, "int", "n")
    with pytest.raises(ExpressionError):
        coerce_param("x", "int", "n")
    with pytest.raises(ExpressionError):
        coerce_param(True, "float", "n")
    with pytest.raises(ExpressionError):
        coerce_param("nan", "float", "n")
    with pytest.raises(ExpressionError):
        coerce_param(1, "str", "s")
    with pytest.raises(ExpressionError):
        coerce_param(object(), "bool", "b")
    with pytest.raises(ExpressionError):
        coerce_param(1, "unknown", "u")
    with pytest.raises(ExpressionError):
        expressions.check_scalar([1], "值")

    params = [
        {"name": "n", "type": "int", "default": 2, "required": True, "sensitive": False},
        {"name": "msg", "type": "str", "required": True},
        {"name": "secret", "type": "str", "default": "", "sensitive": True},
        {"name": "flag", "type": "bool", "required": False},
        {"name": "ratio", "type": "float", "required": False},
    ]
    scope = VariableScope("s1", "脚本", 0).init_params(
        params, {"n": "5", "msg": "hi"})
    assert scope.values == {"n": 5, "msg": "hi", "secret": "",
                            "flag": False, "ratio": 0.0}
    assert scope.param_types["n"] == "int"
    assert scope.is_sensitive("secret") and scope.display_value("secret") == "***"
    assert scope.display_value("n") == 5
    assert scope.get("n") == 5
    env = scope.env({"loop_iteration": 3})
    assert env["script_name"] == "脚本" and env["loop_iteration"] == 3
    scope.assign("n", 7.0)
    assert scope.get("n") == 7
    scope.assign("free", "x")
    assert scope.get("free") == "x"
    with pytest.raises(ExpressionError):
        scope.assign("n", "bad")
    with pytest.raises(ExpressionError):
        scope.assign("free", [1])
    with pytest.raises(ExpressionError):
        scope.assign("if", 1)
    with pytest.raises(ExpressionError):
        scope.get("nope")
    with pytest.raises(ExpressionError, match="未知参数"):
        VariableScope().init_params(params, {"extra": 1})
    with pytest.raises(ExpressionError, match="缺少必填参数"):
        VariableScope().init_params(params, {})
    bad_items = [1, {"name": "x", "type": "weird", "default": ""}]
    scope2 = VariableScope().init_params(bad_items, {})
    assert scope2.values == {"x": ""} and scope2.param_types["x"] == "str"
    with pytest.raises(ExpressionError):
        VariableScope().init_params([{"name": "n", "type": "int"}], {"n": "oops"})


def test_template_rendering_and_field_resolution():
    env = {"x": 5, "flag": True, "ratio": 1.5, "text": "abc", "secret": "pw"}
    assert render_template("hello", env) == "hello"
    assert render_template("${x}", env) == 5
    assert render_template("${x + 1}", env) == 6
    assert render_template("值为 ${x} / ${text}", env) == "值为 5 / abc"
    assert render_template("${flag}", env) is True
    assert render_template("${None}", env) is None
    assert validate_template_syntax("no template") is True
    assert validate_template_syntax("a ${x} b") is True
    with pytest.raises(ExpressionError, match="右花括号"):
        render_template("abc ${x", env)
    with pytest.raises(ExpressionError, match="嵌套"):
        render_template("${x + ${x}}", env)
    with pytest.raises(ExpressionError, match="不能为空"):
        render_template("${}", env)
    with pytest.raises(ExpressionError, match="不能为空"):
        render_template("a ${  } b", env)
    with pytest.raises(ExpressionError, match="过长"):
        render_template("${'" + "a" * 1990 + "'}${'" + "b" * 100 + "'}", env)
    with pytest.raises(ExpressionError):
        validate_template_syntax("${1 +}")
    with pytest.raises(ExpressionError):
        validate_template_syntax("${}")

    assert resolve_field(1, "int", env, "x") == 1
    assert resolve_field("plain", "int", env, "x") == "plain"
    assert resolve_field("${x}", "int", env, "x") == 5
    assert resolve_field("${x + 1}", "int", env, "x") == 6
    assert resolve_field(" ${x} ", "int", env, "x") == 5
    assert resolve_field("${x * 1.0}", "int", env, "x") == 5
    with pytest.raises(ExpressionError, match="需要整数"):
        resolve_field("${ratio}", "int", env, "x")
    assert resolve_field("${ratio}", "float", env, "x") == 1.5
    assert resolve_field("${x}", "float", env, "x") == 5.0
    assert resolve_field("${flag}", "bool", env, "x") is True
    assert resolve_field("${text}", "str", env, "x") == "abc"
    assert resolve_field("${x}", "text", env, "x") == "5"
    assert resolve_field("${None}", "str", env, "x") == ""
    assert resolve_field("a${x}", "file", env, "x") == "a5"
    assert resolve_field("${x}", "choice", env, "x") == "5"
    assert resolve_field("${x}", "region", env, "x") == "5"
    assert resolve_field("${x}", "other", env, "x") == 5
    with pytest.raises(ExpressionError, match="需要整数"):
        resolve_field("${flag}", "int", env, "x")
    with pytest.raises(ExpressionError, match="需要整数"):
        resolve_field("${text}", "int", env, "x")
    with pytest.raises(ExpressionError, match="需要整数"):
        resolve_field("${ratio + 0.25}", "int", env, "x")
    with pytest.raises(ExpressionError, match="需要数字"):
        resolve_field("${flag}", "float", env, "x")
    with pytest.raises(ExpressionError, match="需要数字"):
        resolve_field("${text}", "float", env, "x")
    with pytest.raises(ExpressionError, match="有限数字"):
        resolve_field("${'nan'}", "float", env, "x")
    with pytest.raises(ExpressionError):
        resolve_field("${'inf'}", "float", env, "x")
    with pytest.raises(ExpressionError, match="布尔"):
        resolve_field("${'maybe'}", "bool", env, "x")
    with pytest.raises(ExpressionError, match="布尔"):
        resolve_field("${text}", "bool", env, "x")
    assert resolve_field("${text}", "str", {"text": None}, "x") == ""
    with pytest.raises(ExpressionError, match="整数"):
        resolve_field("${text}", "int", env, "")


def test_format_time_illegal_format_wrapped(monkeypatch):
    def boom(_fmt):
        raise ValueError("bad")

    monkeypatch.setattr(expressions.time, "strftime", boom)
    with pytest.raises(ExpressionError, match="格式非法"):
        evaluate("format_time('%Q')", {})
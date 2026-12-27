"""安全表达式、变量作用域与 ``${...}`` 字段插值。

本模块不依赖 Tkinter / pynput，使用 Python ``ast`` 白名单解析表达式，
禁止 ``eval`` / ``exec`` 直接执行用户输入，也不允许属性访问、下标、
导入、lambda、推导式等可能绕过限制的语法。
"""

import ast
import math
import operator
import random
import re
import time

MAX_EXPRESSION_LENGTH = 2000
MAX_EVAL_STEPS = 1000
MAX_STRING_LENGTH = 100000
MAX_INT_BITS = 4096
MAX_POW_EXPONENT = 100

BUILTIN_NAMES = frozenset({"run_id", "script_name", "call_depth", "loop_iteration"})
FUNCTION_NAMES = frozenset({
    "len", "int", "float", "str", "bool", "abs", "min", "max", "round",
    "random_int", "contains", "startswith", "endswith", "format_time",
})
RESERVED_NAMES = frozenset({
    "True", "False", "None", "and", "or", "not", "if", "else", "elif",
    "for", "while", "in", "is", "def", "lambda", "import", "from", "return",
    "break", "continue", "class", "try", "except", "finally", "with", "as",
    "pass", "global", "nonlocal", "assert", "del", "raise", "yield", "await",
    "async",
}) | BUILTIN_NAMES | FUNCTION_NAMES

PARAM_TYPES = ("str", "int", "float", "bool")

_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,31}$")
_SINGLE_PLACEHOLDER_RE = re.compile(r"^\$\{([^{}]*)\}$")


class ExpressionError(ValueError):
    """表达式语法、求值或类型错误。"""


def validate_variable_name(name, allow_reserved=False):
    """校验变量名；非法抛 ExpressionError。"""
    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise ExpressionError("变量名非法：%r（需以字母或下划线开头，仅含字母、数字、下划线，最长 32 字符）" % (name,))
    if name.startswith("__"):
        raise ExpressionError("变量名不能以双下划线开头：%s" % name)
    if not allow_reserved and name in RESERVED_NAMES:
        raise ExpressionError("变量名不能使用保留字：%s" % name)
    return name


def check_scalar(value, where="值"):
    """只允许 str / int / float / bool / None 标量。"""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise ExpressionError("%s类型不支持：%s" % (where, type(value).__name__))


def _type_default(type_name):
    return {"str": "", "int": 0, "float": 0.0, "bool": False}.get(type_name, "")


def coerce_param(value, type_name, name=""):
    """按声明的参数类型转换 / 校验。"""
    label = "参数「%s」" % name if name else "值"
    if type_name == "str":
        if not isinstance(value, str):
            raise ExpressionError("%s需要字符串，实际为 %s" % (label, type(value).__name__))
        return value
    if type_name == "int":
        if isinstance(value, bool):
            raise ExpressionError("%s需要整数，实际为布尔值" % label)
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, str) and value.strip().lstrip("+-").isdigit():
            return int(value.strip())
        raise ExpressionError("%s需要整数，实际为 %r" % (label, value))
    if type_name == "float":
        if isinstance(value, bool):
            raise ExpressionError("%s需要数字，实际为布尔值" % label)
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ExpressionError("%s需要数字，实际为 %r" % (label, value))
        if not math.isfinite(number):
            raise ExpressionError("%s必须是有限数字" % label)
        return number
    if type_name == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            low = value.strip().lower()
            if low in ("true", "1", "yes", "是"):
                return True
            if low in ("false", "0", "no", "否", ""):
                return False
        if isinstance(value, (int, float)):
            return bool(value)
        raise ExpressionError("%s需要布尔值，实际为 %r" % (label, value))
    raise ExpressionError("未知参数类型：%s" % type_name)


class VariableScope:
    """一次脚本帧的变量作用域；子脚本帧与调用者隔离。"""

    def __init__(self, script_id="", script_name="", call_depth=0):
        self.script_id = str(script_id or "")
        self.script_name = str(script_name or "")
        self.call_depth = int(call_depth or 0)
        self.values = {}
        self.param_types = {}
        self.sensitive = set()
        self.builtins = {
            "run_id": "",
            "script_name": self.script_name,
            "call_depth": self.call_depth,
            "loop_iteration": 0,
        }

    # ------------------------------------------------------------ 参数初始化
    def init_params(self, params, args=None):
        args = dict(args or {})
        declared = {}
        for item in params or []:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            if not name:
                continue
            declared[name] = item
            type_name = item.get("type", "str")
            if type_name not in PARAM_TYPES:
                type_name = "str"
            self.param_types[name] = type_name
            if item.get("sensitive"):
                self.sensitive.add(name)
        unknown = sorted(set(args) - set(declared))
        if unknown:
            raise ExpressionError("未知参数：%s" % "、".join(unknown))
        for name, item in declared.items():
            type_name = self.param_types[name]
            if name in args:
                value = coerce_param(args[name], type_name, name)
            elif item.get("required") and item.get("default") is None:
                raise ExpressionError("缺少必填参数：%s" % name)
            elif item.get("default") is not None:
                value = coerce_param(item.get("default"), type_name, name)
            else:
                value = _type_default(type_name)
            self.values[name] = value
        return self

    # ------------------------------------------------------------ 读写
    def env(self, extra_builtins=None):
        builtins = dict(self.builtins)
        if extra_builtins:
            builtins.update(extra_builtins)
        merged = builtins
        merged.update(self.values)
        return merged

    def get(self, name):
        env = self.env()
        if name not in env:
            raise ExpressionError("未定义变量：%s" % name)
        return env[name]

    def assign(self, name, value, force=False):
        validate_variable_name(name, allow_reserved=force)
        check_scalar(value, "变量「%s」" % name)
        if name in self.param_types:
            value = coerce_param(value, self.param_types[name], name)
        self.values[name] = value
        return value

    def is_sensitive(self, name):
        return name in self.sensitive

    def display_value(self, name):
        if self.is_sensitive(name):
            return "***"
        return self.values.get(name)


# ---------------------------------------------------------------- 白名单函数

def _fn_len(value):
    if not isinstance(value, str):
        raise ExpressionError("len() 只支持字符串")
    return len(value)


def _fn_int(value):
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            raise ExpressionError("int() 无法转换：%r" % value)
    raise ExpressionError("int() 参数类型不支持")


def _fn_float(value):
    if isinstance(value, bool):
        raise ExpressionError("float() 不接受布尔值")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ExpressionError("float() 无法转换：%r" % (value,))
    if not math.isfinite(number):
        raise ExpressionError("float() 结果不是有限数字")
    return number


def _fn_str(value):
    return "" if value is None else str(value)


def _fn_bool(value):
    return bool(value)


def _fn_abs(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ExpressionError("abs() 需要数字")
    return abs(value)


def _seq(values):
    if not values:
        raise ExpressionError("min/max 需要至少一个参数")
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise ExpressionError("min/max 参数必须是数字或字符串")
    return values


def _fn_min(*values):
    return min(_seq(values))


def _fn_max(*values):
    return max(_seq(values))


def _fn_round(value, digits=0):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ExpressionError("round() 需要数字")
    if isinstance(digits, bool) or not isinstance(digits, (int, float)):
        raise ExpressionError("round() 的位数必须是整数")
    digits = int(digits)
    if abs(digits) > 12:
        raise ExpressionError("round() 位数超出范围")
    return round(value, digits)


def _fn_random_int(start, end):
    for value in (start, end):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ExpressionError("random_int() 需要整数参数")
    if start > end:
        raise ExpressionError("random_int() 下限不能大于上限")
    return random.randint(start, end)


def _to_text(value):
    return "" if value is None else str(value)


def _fn_contains(text, sub):
    return _to_text(sub) in _to_text(text)


def _fn_startswith(text, prefix):
    return _to_text(text).startswith(_to_text(prefix))


def _fn_endswith(text, suffix):
    return _to_text(text).endswith(_to_text(suffix))


def _fn_format_time(fmt="%Y-%m-%d %H:%M:%S"):
    if not isinstance(fmt, str):
        raise ExpressionError("format_time() 参数必须是字符串")
    try:
        return time.strftime(fmt)
    except Exception:
        raise ExpressionError("format_time() 格式非法：%s" % fmt)


FUNCTIONS = {
    "len": _fn_len,
    "int": _fn_int,
    "float": _fn_float,
    "str": _fn_str,
    "bool": _fn_bool,
    "abs": _fn_abs,
    "min": _fn_min,
    "max": _fn_max,
    "round": _fn_round,
    "random_int": _fn_random_int,
    "contains": _fn_contains,
    "startswith": _fn_startswith,
    "endswith": _fn_endswith,
    "format_time": _fn_format_time,
}

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Not: operator.not_,
}
_CMP_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}


def _check_ast(node, known_names=None, allow_unknown_names=True):
    ok_types = (
        ast.Expression, ast.Constant, ast.Name, ast.Load, ast.BinOp,
        ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.Call,
        ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod,
        ast.Pow, ast.UAdd, ast.USub, ast.Not, ast.And, ast.Or,
        ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn,
    )
    if not isinstance(node, ok_types):
        raise ExpressionError("表达式不允许使用 %s" % type(node).__name__)
    if isinstance(node, ast.Expression):
        _check_ast(node.body, known_names, allow_unknown_names)
        return
    if isinstance(node, ast.Constant):
        value = node.value
        if value is None or isinstance(value, (str, int, float, bool)):
            return
        raise ExpressionError("表达式常量类型不支持：%s" % type(value).__name__)
    if isinstance(node, ast.Name):
        if node.id.startswith("__"):
            raise ExpressionError("表达式不允许使用双下划线名称：%s" % node.id)
        if node.id in RESERVED_NAMES or node.id in FUNCTION_NAMES:
            if node.id not in BUILTIN_NAMES:
                raise ExpressionError("不能使用保留名：%s" % node.id)
            return
        if not allow_unknown_names and known_names is not None and node.id not in known_names:
            raise ExpressionError("未定义变量：%s" % node.id)
        return
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
            raise ExpressionError("只允许调用内置函数：%s" % ", ".join(sorted(FUNCTIONS)))
        if node.keywords:
            raise ExpressionError("函数调用不支持关键字参数")
        for arg in node.args:
            if isinstance(arg, ast.Starred):
                raise ExpressionError("函数调用不支持 * 参数")
            _check_ast(arg, known_names, allow_unknown_names)
        return
    if isinstance(node, ast.BinOp):
        if type(node.op) not in _BIN_OPS:
            raise ExpressionError("不支持的运算符：%s" % type(node.op).__name__)
        _check_ast(node.left, known_names, allow_unknown_names)
        _check_ast(node.right, known_names, allow_unknown_names)
        return
    if isinstance(node, ast.UnaryOp):
        if type(node.op) not in _UNARY_OPS:
            raise ExpressionError("不支持的一元运算符：%s" % type(node.op).__name__)
        _check_ast(node.operand, known_names, allow_unknown_names)
        return
    if isinstance(node, ast.BoolOp):
        if not isinstance(node.op, (ast.And, ast.Or)):
            raise ExpressionError("不支持的逻辑运算")
        for value in node.values:
            _check_ast(value, known_names, allow_unknown_names)
        return
    if isinstance(node, ast.Compare):
        for op in node.ops:
            if type(op) not in _CMP_OPS:
                raise ExpressionError("不支持的比较运算：%s" % type(op).__name__)
        _check_ast(node.left, known_names, allow_unknown_names)
        for comparator in node.comparators:
            _check_ast(comparator, known_names, allow_unknown_names)
        return
    if isinstance(node, ast.IfExp):
        _check_ast(node.test, known_names, allow_unknown_names)
        _check_ast(node.body, known_names, allow_unknown_names)
        _check_ast(node.orelse, known_names, allow_unknown_names)
        return


def _parse(expression):
    if not isinstance(expression, str):
        raise ExpressionError("表达式必须是字符串")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise ExpressionError("表达式过长（上限 %d 字符）" % MAX_EXPRESSION_LENGTH)
    text = expression.strip()
    if not text:
        raise ExpressionError("表达式不能为空")
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise ExpressionError("表达式语法错误：%s" % (exc.msg or "无法解析"))
    _check_ast(tree)
    return tree


def validate_expression_syntax(expression):
    """只校验语法与白名单，不要求变量存在。"""
    _parse(expression)
    return True


class _Evaluator:
    def __init__(self, env):
        self.env = dict(env or {})
        self.steps = 0

    def _step(self):
        self.steps += 1
        if self.steps > MAX_EVAL_STEPS:
            raise ExpressionError("表达式计算步骤过多（上限 %d）" % MAX_EVAL_STEPS)

    def _limit(self, value):
        if isinstance(value, str):
            if len(value) > MAX_STRING_LENGTH:
                raise ExpressionError("表达式结果字符串过长")
            return value
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            if value.bit_length() > MAX_INT_BITS:
                raise ExpressionError("表达式整数结果过大")
            return value
        if isinstance(value, float):
            if not math.isfinite(value):
                raise ExpressionError("表达式结果不是有限数字")
            return value
        raise ExpressionError("表达式结果类型不支持：%s" % type(value).__name__)

    def eval(self, node):
        self._step()
        if isinstance(node, ast.Expression):
            return self.eval(node.body)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id not in self.env:
                raise ExpressionError("未定义变量：%s" % node.id)
            return check_scalar(self.env[node.id], "变量「%s」" % node.id)
        if isinstance(node, ast.BinOp):
            left = self.eval(node.left)
            right = self.eval(node.right)
            op = node.op
            try:
                if isinstance(op, ast.Pow):
                    if isinstance(right, bool) or not isinstance(right, (int, float)):
                        raise ExpressionError("幂运算指数必须是数字")
                    if abs(right) > MAX_POW_EXPONENT:
                        raise ExpressionError("幂运算指数过大")
                if isinstance(op, ast.Mult):
                    if isinstance(left, str) and isinstance(right, int) and len(left) * max(0, right) > MAX_STRING_LENGTH:
                        raise ExpressionError("表达式结果字符串过长")
                    if isinstance(right, str) and isinstance(left, int) and len(right) * max(0, left) > MAX_STRING_LENGTH:
                        raise ExpressionError("表达式结果字符串过长")
                result = _BIN_OPS[type(op)](left, right)
            except ExpressionError:
                raise
            except ZeroDivisionError:
                raise ExpressionError("表达式除数为零")
            except (TypeError, ValueError, OverflowError):
                raise ExpressionError("表达式运算类型不匹配")
            return self._limit(result)
        if isinstance(node, ast.UnaryOp):
            value = self.eval(node.operand)
            try:
                result = _UNARY_OPS[type(node.op)](value)
            except (TypeError, ValueError):
                raise ExpressionError("表达式一元运算类型不匹配")
            return self._limit(result)
        if isinstance(node, ast.BoolOp):
            result = None
            if isinstance(node.op, ast.And):
                for value_node in node.values:
                    result = self.eval(value_node)
                    if not result:
                        return result
                return result
            for value_node in node.values:
                result = self.eval(value_node)
                if result:
                    return result
            return result
        if isinstance(node, ast.Compare):
            left = self.eval(node.left)
            for op, comparator_node in zip(node.ops, node.comparators):
                right = self.eval(comparator_node)
                try:
                    ok = _CMP_OPS[type(op)](left, right)
                except (TypeError, ValueError):
                    raise ExpressionError("表达式比较类型不匹配")
                if not ok:
                    return False
                left = right
            return True
        if isinstance(node, ast.IfExp):
            return self.eval(node.body if self.eval(node.test) else node.orelse)
        if isinstance(node, ast.Call):
            func = FUNCTIONS[node.func.id]
            args = [self.eval(arg) for arg in node.args]
            try:
                result = func(*args)
            except ExpressionError:
                raise
            except (TypeError, ValueError, OverflowError) as exc:
                raise ExpressionError("函数调用失败：%s" % exc)
            return self._limit(result)
        raise ExpressionError("表达式包含不支持的语法")


def evaluate(expression, variables=None):
    """在给定变量环境中安全计算表达式。"""
    tree = _parse(expression)
    return _Evaluator(variables or {}).eval(tree)


def _iter_placeholders(text):
    """产出 ``${...}`` 片段（开始、结束、表达式原文）；语法错误抛异常。"""
    index = 0
    length = len(text)
    while True:
        start = text.find("${", index)
        if start < 0:
            return
        end = text.find("}", start + 2)
        if end < 0:
            raise ExpressionError("字段插值缺少右花括号：%s" % text[max(0, start - 8):start + 24])
        raw = text[start + 2:end]
        if "{" in raw:
            raise ExpressionError("字段插值不支持嵌套花括号")
        yield start, end + 1, raw
        index = end + 1


def validate_template_syntax(text):
    """静态检查字符串中的 ``${...}`` 语法，不要求变量存在。"""
    if not isinstance(text, str) or "${" not in text:
        return True
    for _start, _end, raw in _iter_placeholders(text):
        if not raw.strip():
            raise ExpressionError("字段插值表达式不能为空")
        _parse(raw)
    return True


def render_template(text, variables=None):
    """渲染字符串中的 ``${...}``。

    当整个字段恰好是一个 ``${...}`` 时返回表达式的原始类型；
    否则把各片段转为字符串拼接返回。
    """
    if not isinstance(text, str) or "${" not in text:
        return text
    if len(text) > MAX_EXPRESSION_LENGTH:
        raise ExpressionError("字段内容过长（含插值上限 %d 字符）" % MAX_EXPRESSION_LENGTH)
    single = _SINGLE_PLACEHOLDER_RE.match(text)
    if single:
        raw = single.group(1)
        if not raw.strip():
            raise ExpressionError("字段插值表达式不能为空")
        return evaluate(raw, variables)
    parts = []
    last = 0
    for start, end, raw in _iter_placeholders(text):
        if not raw.strip():
            raise ExpressionError("字段插值表达式不能为空")
        parts.append(text[last:start])
        value = evaluate(raw, variables)
        parts.append("" if value is None else str(value))
        last = end
    parts.append(text[last:])
    result = "".join(parts)
    if len(result) > MAX_STRING_LENGTH:
        raise ExpressionError("字段插值结果过长")
    return result


def resolve_field(value, kind, variables=None, field_name=""):
    """解析命令字段：支持 ``${...}`` 并按字段类型做运行时转换。"""
    if not isinstance(value, str) or "${" not in value:
        return value
    rendered = render_template(value, variables)
    label = "字段 %s" % field_name if field_name else "字段"
    if kind == "int":
        if isinstance(rendered, bool):
            raise ExpressionError("%s需要整数，实际为布尔值" % label)
        if isinstance(rendered, int):
            return rendered
        if isinstance(rendered, float) and rendered.is_integer():
            return int(rendered)
        if isinstance(rendered, str):
            text = rendered.strip()
            if text.lstrip("+-").isdigit():
                return int(text)
            raise ExpressionError("%s需要整数，实际为 %r" % (label, rendered))
        raise ExpressionError("%s需要整数，实际为 %s" % (label, type(rendered).__name__))
    if kind == "float":
        if isinstance(rendered, bool):
            raise ExpressionError("%s需要数字，实际为布尔值" % label)
        if isinstance(rendered, (int, float)):
            number = float(rendered)
        elif isinstance(rendered, str):
            try:
                number = float(rendered.strip())
            except ValueError:
                raise ExpressionError("%s需要数字，实际为 %r" % (label, rendered))
        else:
            raise ExpressionError("%s需要数字，实际为 %s" % (label, type(rendered).__name__))
        if not math.isfinite(number):
            raise ExpressionError("%s必须是有限数字" % label)
        return number
    if kind == "bool":
        return coerce_param(rendered, "bool", field_name or "字段")
    if kind in ("str", "text", "file", "hotkey", "choice", "region", "image", "script"):
        if rendered is None:
            return ""
        if isinstance(rendered, (str, int, float, bool)):
            return str(rendered)
        raise ExpressionError("%s类型不支持：%s" % (label, type(rendered).__name__))
    return rendered
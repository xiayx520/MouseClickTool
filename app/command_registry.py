"""内置命令注册表：字段、校验、描述和执行入口集中声明（v1.2.0）。"""

from . import expressions, template_store

MODIFIER_NAMES = {
    "ctrl", "ctrl_l", "ctrl_r", "shift", "shift_l", "shift_r",
    "alt", "alt_l", "alt_r", "alt_gr", "cmd", "cmd_l", "cmd_r",
}

MODIFIER_DISPLAY = {
    "ctrl_l": "ctrl", "ctrl_r": "ctrl", "shift_l": "shift", "shift_r": "shift",
    "alt_l": "alt", "alt_r": "alt", "cmd_l": "win", "cmd_r": "win",
    "cmd": "win",
}

# 每种命令的展示名、参数字段、容器分支、运行时处理函数名
COMMAND_SPECS = {
    "move": {"label": "移动鼠标", "icon": "cursor", "handler": "_cmd_move", "fields": [
        {"key": "x", "label": "X 坐标", "kind": "int", "default": 0},
        {"key": "y", "label": "Y 坐标", "kind": "int", "default": 0},
    ]},
    "click": {"label": "鼠标点击", "icon": "cursor", "handler": "_cmd_click", "fields": [
        {"key": "x", "label": "X 坐标", "kind": "int", "default": 0},
        {"key": "y", "label": "Y 坐标", "kind": "int", "default": 0},
        {"key": "button", "label": "鼠标键", "kind": "choice", "default": "left",
         "options": [("left", "左键"), ("right", "右键"), ("middle", "中键")]},
    ]},
    "text": {"label": "输入文本", "icon": "text", "handler": "_cmd_text", "fields": [
        {"key": "text", "label": "文本内容", "kind": "text", "default": "",
         "hint": "支持 ${变量} / ${表达式} 插值"},
    ]},
    "key": {"label": "按键/组合键", "icon": "key", "handler": "_cmd_key", "fields": [
        {"key": "combo", "label": "按键", "kind": "hotkey", "default": "enter",
         "hint": "点击「录入按键」后直接按下要使用的键，支持 Ctrl / Shift / Alt / Win 组合"},
    ]},
    "wait": {"label": "等待", "icon": "timer", "handler": "_cmd_wait", "fields": [
        {"key": "seconds", "label": "等待秒数", "kind": "float", "default": 1.0},
    ]},
    "scroll": {"label": "滚轮滚动", "icon": "scroll", "handler": "_cmd_scroll", "fields": [
        {"key": "x", "label": "X 坐标", "kind": "int", "default": 0},
        {"key": "y", "label": "Y 坐标", "kind": "int", "default": 0},
        {"key": "dy", "label": "垂直滚动", "kind": "int", "default": -3,
         "hint": "负数向下，正数向上"},
        {"key": "dx", "label": "水平滚动", "kind": "int", "default": 0},
    ]},
    "image": {"label": "图像识别点击", "icon": "image", "handler": "_cmd_image", "fields": [
        {"key": "image", "label": "模板截图", "kind": "image", "default": ""},
        {"key": "region", "label": "搜索区域", "kind": "region", "default": "",
         "hint": "留空为全屏；框选的区域不能小于模板，否则无法匹配"},
        {"key": "threshold", "label": "相似度", "kind": "float", "default": 0.9,
         "hint": "0.5 ~ 1.0，越大越严格"},
        {"key": "action", "label": "动作", "kind": "choice", "default": "click",
         "options": [("click", "点击"), ("move", "仅移动到")]},
        {"key": "button", "label": "鼠标键", "kind": "choice", "default": "left",
         "options": [("left", "左键"), ("right", "右键"), ("middle", "中键")]},
        {"key": "offset_x", "label": "X 偏移", "kind": "int", "default": 0},
        {"key": "offset_y", "label": "Y 偏移", "kind": "int", "default": 0},
        {"key": "timeout", "label": "最长等待(秒)", "kind": "float", "default": 0.0,
         "hint": "0 表示只找一次"},
    ]},
    "run": {"label": "启动程序", "icon": "run", "handler": "_cmd_run", "fields": [
        {"key": "path", "label": "程序/文件", "kind": "file", "default": "",
         "hint": "支持 ${变量} 插值"},
        {"key": "args", "label": "启动参数", "kind": "text", "default": "",
         "hint": "支持 ${变量} 插值"},
        {"key": "wait", "label": "等待退出", "kind": "bool", "default": False},
        {"key": "timeout", "label": "超时(秒)", "kind": "float", "default": 30.0,
         "hint": "仅等待退出时生效；超时将终止进程"},
        {"key": "fail_on_nonzero", "label": "退出码非0视为失败", "kind": "bool", "default": False},
        {"key": "output_var", "label": "输出到变量", "kind": "text", "default": "",
         "hint": "可选；捕获标准输出写入变量"},
    ]},
    "loop": {"label": "循环", "icon": "loop", "handler": "_cmd_loop", "container": True,
             "branches": [("children", "循环体")], "fields": [
        {"key": "times", "label": "循环次数", "kind": "int", "default": 3,
         "hint": "0 表示无限循环"},
    ]},
    "if": {"label": "条件判断", "icon": "if", "handler": "_cmd_if", "container": True,
           "branches": [("then", "成立时"), ("else", "不成立时")], "fields": [
        {"key": "image", "label": "模板截图", "kind": "image", "default": ""},
        {"key": "region", "label": "搜索区域", "kind": "region", "default": "",
         "hint": "留空为全屏；框选的区域不能小于模板，否则无法匹配"},
        {"key": "threshold", "label": "相似度", "kind": "float", "default": 0.9,
         "hint": "屏幕上能找到该图则条件成立"},
    ]},
    # ------------------------------------------------------------ v1.2.0 新增
    "set": {"label": "设置变量", "icon": "var", "handler": "_cmd_set", "fields": [
        {"key": "name", "label": "变量名", "kind": "text", "default": "x"},
        {"key": "expression", "label": "值/表达式", "kind": "text", "default": "0",
         "hint": "如 1 + 2、x + 1、\"文本\"；支持内置函数"},
    ]},
    "while": {"label": "当循环", "icon": "loop", "handler": "_cmd_while", "container": True,
              "branches": [("children", "循环体")], "fields": [
        {"key": "condition", "label": "条件表达式", "kind": "text", "default": "True",
         "hint": "条件为真时重复执行，如 i < 10"},
        {"key": "max_iterations", "label": "最大迭代", "kind": "int", "default": 10000,
         "hint": "达到上限仍未结束则报错，防止死循环"},
    ]},
    "break": {"label": "跳出循环", "icon": "flow", "handler": "_cmd_break", "fields": []},
    "continue": {"label": "继续下一次", "icon": "flow", "handler": "_cmd_continue", "fields": []},
    "if_expr": {"label": "表达式条件", "icon": "if", "handler": "_cmd_if_expr",
                "container": True,
                "branches": [("then", "成立时"), ("else", "不成立时")], "fields": [
        {"key": "condition", "label": "条件表达式", "kind": "text", "default": "True",
         "hint": "结果为真执行「成立时」分支，否则执行「不成立时」"},
    ]},
    "return": {"label": "返回", "icon": "flow", "handler": "_cmd_return", "fields": [
        {"key": "value", "label": "返回值表达式", "kind": "text", "default": "",
         "hint": "留空返回空值；在顶层脚本中结束运行"},
    ]},
    "call": {"label": "调用子脚本", "icon": "call", "handler": "_cmd_call", "fields": [
        {"key": "script_id", "label": "目标子脚本", "kind": "script", "default": ""},
        {"key": "args", "label": "参数", "kind": "mapping", "default": {},
         "hint": "参数名 -> 表达式，例如 {\"n\": \"count + 1\"}"},
        {"key": "result_var", "label": "返回值保存到变量", "kind": "text", "default": "",
         "hint": "可选；接收子脚本 return 的值"},
    ]},
    "clipboard_set": {"label": "写入剪贴板", "icon": "clip", "handler": "_cmd_clipboard_set",
                      "fields": [
        {"key": "text", "label": "文本内容", "kind": "text", "default": "",
         "hint": "支持 ${变量} 插值；留空清空剪贴板"},
    ]},
    "clipboard_get": {"label": "读取剪贴板", "icon": "clip", "handler": "_cmd_clipboard_get",
                      "fields": [
        {"key": "var", "label": "保存到变量", "kind": "text", "default": "clipboard"},
    ]},
}

COMMAND_ORDER = ["move", "click", "text", "key", "wait", "scroll",
                 "image", "run", "loop", "if",
                 "set", "while", "break", "continue", "if_expr", "return", "call",
                 "clipboard_set", "clipboard_get"]

FIELD_OPTIONS = {
    ("click", "button"): {"left", "right", "middle"},
    ("image", "action"): {"click", "move"},
    ("image", "button"): {"left", "right", "middle"},
}

# 这些字段使用专门语法（表达式 / 变量名 / 子命令列表 / 模板路径），
# 运行前不做通用 ${...} 模板插值。
RAW_FIELD_KEYS = frozenset({
    "type", "name", "expression", "condition", "value", "script_id",
    "result_var", "var", "output_var", "children", "then", "else", "image",
})

ALL_FIELDS = {f["key"] for spec in COMMAND_SPECS.values() for f in spec["fields"]}


def get_spec(cmd_type):
    return COMMAND_SPECS.get(cmd_type)


def default_for(cmd_type, key):
    spec = COMMAND_SPECS[cmd_type]
    for field in spec["fields"]:
        if field["key"] == key:
            return field.get("default")
    raise KeyError(key)


def default_args(cmd_type):
    """返回命令默认参数（mapping/bool 字段使用独立副本）。"""
    spec = COMMAND_SPECS[cmd_type]
    result = {}
    for field in spec.get("fields", []):
        default = field.get("default")
        if isinstance(default, dict):
            default = dict(default)
        elif isinstance(default, list):
            default = list(default)
        result[field["key"]] = default
    return result


def handler_for(cmd_type):
    spec = COMMAND_SPECS.get(cmd_type)
    return spec.get("handler") if spec else None


def is_container(cmd_type):
    spec = COMMAND_SPECS.get(cmd_type)
    return bool(spec and spec.get("container"))


def branches_for(cmd_type):
    spec = COMMAND_SPECS.get(cmd_type)
    return list(spec.get("branches", [])) if spec else []


def _basename(path):
    if not path:
        return "未选择"
    text = str(path).replace("\\", "/")
    return text.rsplit("/", 1)[-1]


def type_label(cmd_type):
    spec = COMMAND_SPECS.get(cmd_type)
    return spec["label"] if spec else cmd_type


def describe(cmd):
    t = cmd.get("type")
    if t == "move":
        return "移动到 (%s, %s)" % (cmd.get("x"), cmd.get("y"))
    if t == "click":
        label = {"left": "左键", "right": "右键", "middle": "中键"}.get(
            cmd.get("button", "left"), "左键")
        return "在 (%s, %s) %s单击" % (cmd.get("x"), cmd.get("y"), label)
    if t == "text":
        text = str(cmd.get("text", ""))
        shown = text if len(text) <= 24 else text[:24] + "…"
        return "输入文本「%s」" % shown
    if t == "key":
        return "按下按键 [%s]" % cmd.get("combo", "")
    if t == "wait":
        return "等待 %s 秒" % cmd.get("seconds", 0)
    if t == "scroll":
        return "在 (%s, %s) 滚动 %s" % (cmd.get("x"), cmd.get("y"), cmd.get("dy", 0))
    if t == "image":
        name = _basename(cmd.get("image", ""))
        act = "点击" if cmd.get("action", "click") == "click" else "移动到"
        scope = "，限定区域" if cmd.get("region") else ""
        return "识别「%s」并%s（相似度 %s%s）" % (
            name, act, cmd.get("threshold", 0.9), scope)
    if t == "run":
        text = "%s %s" % (_basename(cmd.get("path", "")), cmd.get("args", ""))
        suffix = "，等待退出" if cmd.get("wait") else ""
        if cmd.get("output_var"):
            suffix += "，输出到 %s" % cmd.get("output_var")
        return "启动「%s」%s" % (text.strip(), suffix)
    if t == "loop":
        times = cmd.get("times", 1)
        try:
            zero = int(times or 0) == 0
        except (TypeError, ValueError):
            zero = False
        text = "无限循环" if zero else "循环 %s 次" % times
        return "%s（含 %d 条子命令）" % (text, len(cmd.get("children", [])))
    if t == "while":
        return "当 %s 时循环（含 %d 条子命令）" % (
            cmd.get("condition", "True"), len(cmd.get("children", [])))
    if t == "if":
        name = _basename(cmd.get("image", ""))
        scope = "（限定区域）" if cmd.get("region") else ""
        return "如果屏幕出现「%s」则执行…%s" % (name, scope)
    if t == "if_expr":
        return "如果 %s 则执行…" % cmd.get("condition", "True")
    if t == "set":
        return "设置变量 %s = %s" % (cmd.get("name", ""), cmd.get("expression", ""))
    if t == "break":
        return "跳出循环"
    if t == "continue":
        return "进入下一次循环"
    if t == "return":
        value = str(cmd.get("value", "") or "").strip()
        return "返回 %s" % value if value else "返回空值（结束脚本）"
    if t == "call":
        args = cmd.get("args", {})
        return "调用子脚本「%s」%s" % (
            cmd.get("script_id", ""),
            "（%d 个参数）" % len(args) if isinstance(args, dict) and args else "")
    if t == "clipboard_set":
        text = str(cmd.get("text", ""))
        shown = text if len(text) <= 16 else text[:16] + "…"
        return "写入剪贴板「%s」" % shown
    if t == "clipboard_get":
        return "读取剪贴板到变量 %s" % cmd.get("var", "clipboard")
    return t or "未知命令"


def log_summary(cmd):
    """用于运行日志的脱敏摘要，不记录文本 / 剪贴板 / 参数表达式原文。"""
    t = cmd.get("type")
    if t == "text":
        return "输入文本（脱敏，共 %d 个字符）" % len(str(cmd.get("text", "")))
    if t == "clipboard_set":
        return "写入剪贴板（脱敏，共 %d 个字符）" % len(str(cmd.get("text", "")))
    if t == "set":
        return "设置变量 %s（值已脱敏）" % cmd.get("name", "")
    if t == "run":
        args = str(cmd.get("args", "") or "").strip()
        extra = "，等待退出" if cmd.get("wait") else ""
        if cmd.get("output_var"):
            extra += "，输出到 %s" % cmd.get("output_var")
        return "启动程序「%s」%s%s" % (
            _basename(cmd.get("path", "")),
            "，附带 %d 个字符的参数" % len(args) if args else "", extra)
    if t == "call":
        return "调用子脚本「%s」" % cmd.get("script_id", "")
    if t == "return":
        return "返回（值已脱敏）"
    return describe(cmd)


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _as_int(value):
    if isinstance(value, bool):
        raise ValueError
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().lstrip("+-").isdigit():
        return int(value.strip())
    raise ValueError


def _as_float(value):
    if isinstance(value, bool):
        raise ValueError
    return float(value)


def _has_template(value):
    return isinstance(value, str) and "${" in value


def _check_template_syntax(value, key, errors):
    if not isinstance(value, str) or "${" not in value:
        return
    try:
        expressions.validate_template_syntax(value)
    except expressions.ExpressionError as exc:
        errors.append("字段 %s 的插值语法错误：%s" % (key, exc))


def _check_expression(value, key, errors, runtime, allow_empty=False):
    if not isinstance(value, str):
        errors.append("字段 %s 必须是字符串" % key)
        return
    text = value.strip()
    if not text:
        if runtime and not allow_empty:
            errors.append("字段 %s 的表达式不能为空" % key)
        return
    if "${" in text and key not in ("value",):
        # 表达式字段本身不使用 ${}; 此处提示避免误用
        pass
    try:
        expressions.validate_expression_syntax(text)
    except expressions.ExpressionError as exc:
        errors.append("字段 %s 表达式错误：%s" % (key, exc))


def parse_region_text(text):
    """解析区域文本；空返回 None，非法抛 ValueError。"""
    raw = str(text or "").strip()
    if not raw:
        return None
    parts = raw.replace("，", ",").split(",")
    if len(parts) != 4:
        raise ValueError("搜索区域格式应为 left,top,right,bottom")
    try:
        values = [int(p.strip()) for p in parts]
    except ValueError:
        raise ValueError("搜索区域坐标必须是整数")
    left, top, right, bottom = values
    if right <= left or bottom <= top:
        raise ValueError("搜索区域右下角必须大于左上角")
    return left, top, right, bottom


def _check_region(cmd, errors):
    region = cmd.get("region", "")
    if not region or _has_template(region):
        return
    try:
        parse_region_text(region)
    except ValueError as exc:
        errors.append(str(exc))


def _check_int(cmd, key, errors, minimum=None, maximum=None):
    value = cmd.get(key, 0)
    if _has_template(value):
        _check_template_syntax(value, key, errors)
        return
    try:
        number = _as_int(value)
    except (TypeError, ValueError):
        errors.append("字段 %s 必须是整数" % key)
        return
    if minimum is not None and number < minimum:
        errors.append("字段 %s 不能小于 %s" % (key, minimum))
    if maximum is not None and number > maximum:
        errors.append("字段 %s 不能大于 %s" % (key, maximum))


def _check_float(cmd, key, errors, minimum=None, maximum=None):
    value = cmd.get(key, 0)
    if _has_template(value):
        _check_template_syntax(value, key, errors)
        return
    try:
        number = _as_float(value)
    except (TypeError, ValueError):
        errors.append("字段 %s 必须是数字" % key)
        return
    if number != number or number in (float("inf"), float("-inf")):
        errors.append("字段 %s 必须是有限数字" % key)
        return
    if minimum is not None and number < minimum:
        errors.append("字段 %s 不能小于 %s" % (key, minimum))
    if maximum is not None and number > maximum:
        errors.append("字段 %s 不能大于 %s" % (key, maximum))


def _check_bool(cmd, key, errors):
    value = cmd.get(key, False)
    if _has_template(value):
        _check_template_syntax(value, key, errors)
        return
    if not isinstance(value, bool):
        errors.append("字段 %s 必须是布尔值" % key)


def _check_var_name(value, key, errors, allow_empty=False):
    if not isinstance(value, str):
        errors.append("字段 %s 必须是字符串" % key)
        return
    if not value.strip():
        if not allow_empty:
            errors.append("字段 %s 不能为空" % key)
        return
    try:
        expressions.validate_variable_name(value)
    except expressions.ExpressionError as exc:
        errors.append("字段 %s %s" % (key, exc))


def _check_choice(cmd, key, allowed, errors):
    value = cmd.get(key, "")
    if _has_template(value):
        _check_template_syntax(value, key, errors)
        return
    if value not in allowed:
        errors.append("字段 %s 取值无效" % key)


def _check_template_ref(cmd, errors, warnings, runtime):
    value = cmd.get("image", "")
    if not str(value or "").strip():
        msg = "尚未选择模板截图"
        (errors if runtime else warnings).append(msg)
        return
    try:
        template_store.normalize_ref(value)
    except template_store.TemplateError as exc:
        errors.append(str(exc))


def validate_command(cmd, path="command", runtime=False, loop_depth=None):
    """校验单条命令，返回 ``(errors, warnings)``。不递归子命令。"""
    errors = []
    warnings = []
    if not isinstance(cmd, dict):
        return ["命令必须是对象"], warnings
    cmd_type = cmd.get("type")
    spec = COMMAND_SPECS.get(cmd_type)
    if not spec:
        return ["未知命令类型：%r" % (cmd_type,)], warnings

    # 标量字段里的 ${...} 静态语法检查
    for field in spec.get("fields", []):
        key = field["key"]
        if key in RAW_FIELD_KEYS:
            continue
        _check_template_syntax(cmd.get(key, field.get("default")), key, errors)

    if cmd_type in ("move", "click"):
        _check_int(cmd, "x", errors)
        _check_int(cmd, "y", errors)
    if cmd_type == "click":
        if not _has_template(cmd.get("button")) and cmd.get("button", "left") not in ("left", "right", "middle"):
            errors.append("鼠标键取值无效")
    elif cmd_type == "text":
        if not isinstance(cmd.get("text", ""), str):
            errors.append("字段 text 必须是字符串")
    elif cmd_type == "key":
        combo = cmd.get("combo", "")
        if not isinstance(combo, str):
            errors.append("按键组合必须是字符串")
        elif runtime and not combo.strip():
            errors.append("按键组合不能为空")
    elif cmd_type == "wait":
        _check_float(cmd, "seconds", errors, minimum=0)
    elif cmd_type == "scroll":
        for key in ("x", "y", "dx", "dy"):
            _check_int(cmd, key, errors)
    elif cmd_type == "image":
        _check_template_ref(cmd, errors, warnings, runtime)
        _check_region(cmd, errors)
        _check_float(cmd, "threshold", errors, minimum=0, maximum=1)
        _check_int(cmd, "offset_x", errors)
        _check_int(cmd, "offset_y", errors)
        _check_float(cmd, "timeout", errors, minimum=0)
        if not _has_template(cmd.get("action")) and cmd.get("action", "click") not in ("click", "move"):
            errors.append("图像动作取值无效")
        if not _has_template(cmd.get("button")) and cmd.get("button", "left") not in ("left", "right", "middle"):
            errors.append("鼠标键取值无效")
    elif cmd_type == "if":
        _check_template_ref(cmd, errors, warnings, runtime)
        _check_region(cmd, errors)
        _check_float(cmd, "threshold", errors, minimum=0, maximum=1)
        if not isinstance(cmd.get("then", []), list):
            errors.append("条件成立分支 then 必须是列表")
        if not isinstance(cmd.get("else", []), list):
            errors.append("条件不成立分支 else 必须是列表")
    elif cmd_type == "run":
        path_value = cmd.get("path", "")
        if not isinstance(path_value, str):
            errors.append("字段 path 必须是字符串")
        elif runtime and not path_value.strip():
            errors.append("未选择要启动的程序")
        elif not path_value.strip() and not _has_template(path_value):
            warnings.append("尚未选择要启动的程序")
        if not isinstance(cmd.get("args", ""), str):
            errors.append("字段 args 必须是字符串")
        _check_bool(cmd, "wait", errors)
        _check_float(cmd, "timeout", errors, minimum=0)
        _check_bool(cmd, "fail_on_nonzero", errors)
        output_var = cmd.get("output_var", "")
        if not isinstance(output_var, str):
            errors.append("字段 output_var 必须是字符串")
        elif output_var.strip():
            _check_var_name(output_var, "output_var", errors)
    elif cmd_type == "loop":
        _check_int(cmd, "times", errors, minimum=0)
        if not isinstance(cmd.get("children", []), list):
            errors.append("循环体 children 必须是列表")
    elif cmd_type == "set":
        _check_var_name(cmd.get("name", ""), "name", errors)
        _check_expression(cmd.get("expression", ""), "expression", errors, runtime)
    elif cmd_type == "while":
        _check_expression(cmd.get("condition", ""), "condition", errors, runtime)
        _check_int(cmd, "max_iterations", errors, minimum=1)
        if not isinstance(cmd.get("children", []), list):
            errors.append("循环体 children 必须是列表")
    elif cmd_type == "if_expr":
        _check_expression(cmd.get("condition", ""), "condition", errors, runtime)
        if not isinstance(cmd.get("then", []), list):
            errors.append("条件成立分支 then 必须是列表")
        if not isinstance(cmd.get("else", []), list):
            errors.append("条件不成立分支 else 必须是列表")
    elif cmd_type in ("break", "continue"):
        if loop_depth is not None and loop_depth <= 0:
            errors.append("%s 只能在循环内使用" % cmd_type)
    elif cmd_type == "return":
        _check_expression(cmd.get("value", ""), "value", errors, runtime,
                          allow_empty=True)
    elif cmd_type == "call":
        script_id = cmd.get("script_id", "")
        if not isinstance(script_id, str):
            errors.append("字段 script_id 必须是字符串")
        elif not script_id.strip():
            (errors if runtime else warnings).append("尚未选择要调用的子脚本")
        args = cmd.get("args", {})
        if not isinstance(args, dict):
            errors.append("字段 args 必须是参数名到表达式的映射")
        else:
            for key, value in args.items():
                if not isinstance(key, str):
                    errors.append("call.args 参数名必须是字符串")
                    continue
                try:
                    expressions.validate_variable_name(key)
                except expressions.ExpressionError as exc:
                    errors.append("call.args 参数名错误：%s" % exc)
                if not isinstance(value, str):
                    errors.append("call.args.%s 必须是表达式字符串" % key)
                    continue
                try:
                    expressions.validate_expression_syntax(value)
                except expressions.ExpressionError as exc:
                    errors.append("call.args.%s 表达式错误：%s" % (key, exc))
        result_var = cmd.get("result_var", "")
        if not isinstance(result_var, str):
            errors.append("字段 result_var 必须是字符串")
        elif result_var.strip():
            _check_var_name(result_var, "result_var", errors)
    elif cmd_type == "clipboard_set":
        if not isinstance(cmd.get("text", ""), str):
            errors.append("字段 text 必须是字符串")
    elif cmd_type == "clipboard_get":
        _check_var_name(cmd.get("var", ""), "var", errors)
    return errors, warnings


def validate_command_tree(commands, prefix="commands", runtime=False):
    """递归校验命令树，返回 ``(errors, warnings)``，信息带 JSON 路径。"""
    errors = []
    warnings = []

    def walk(items, base, loop_depth=0):
        if not isinstance(items, list):
            errors.append("%s：命令列表必须是数组" % base)
            return
        for index, cmd in enumerate(items):
            node = "%s[%d]" % (base, index)
            node_errors, node_warnings = validate_command(
                cmd, node, runtime=runtime, loop_depth=loop_depth)
            errors.extend("%s：%s" % (node, msg) for msg in node_errors)
            warnings.extend("%s：%s" % (node, msg) for msg in node_warnings)
            if not isinstance(cmd, dict):
                continue
            cmd_type = cmd.get("type")
            if cmd_type in ("loop", "while"):
                walk(cmd.get("children", []), node + ".children", loop_depth + 1)
            elif cmd_type in ("if", "if_expr"):
                walk(cmd.get("then", []), node + ".then", loop_depth)
                walk(cmd.get("else", []), node + ".else", loop_depth)

    walk(commands, prefix)
    return errors, warnings


def validate_runtime(cmd, loop_depth=None):
    """运行时严格校验，失败抛 ValueError（由执行器包装为命令错误）。"""
    errors, _warnings = validate_command(
        cmd, path="command", runtime=True, loop_depth=loop_depth)
    if errors:
        raise ValueError("；".join(errors))
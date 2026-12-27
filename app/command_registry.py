"""内置命令注册表：字段、校验、描述和执行入口集中声明。"""

from . import template_store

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
        {"key": "text", "label": "文本内容", "kind": "text", "default": ""},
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
        {"key": "path", "label": "程序/文件", "kind": "file", "default": ""},
        {"key": "args", "label": "启动参数", "kind": "text", "default": ""},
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
}

COMMAND_ORDER = ["move", "click", "text", "key", "wait", "scroll",
                 "image", "run", "loop", "if"]

FIELD_OPTIONS = {
    ("click", "button"): {"left", "right", "middle"},
    ("image", "action"): {"click", "move"},
    ("image", "button"): {"left", "right", "middle"},
}


def get_spec(cmd_type):
    return COMMAND_SPECS.get(cmd_type)


def default_for(cmd_type, key):
    spec = COMMAND_SPECS[cmd_type]
    for field in spec["fields"]:
        if field["key"] == key:
            return field.get("default")
    raise KeyError(key)


def handler_for(cmd_type):
    spec = COMMAND_SPECS.get(cmd_type)
    return spec.get("handler") if spec else None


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
        return "启动「%s」" % text.strip()
    if t == "loop":
        times = cmd.get("times", 1)
        try:
            zero = int(times or 0) == 0
        except (TypeError, ValueError):
            zero = False
        text = "无限循环" if zero else "循环 %s 次" % times
        return "%s（含 %d 条子命令）" % (text, len(cmd.get("children", [])))
    if t == "if":
        name = _basename(cmd.get("image", ""))
        scope = "（限定区域）" if cmd.get("region") else ""
        return "如果屏幕出现「%s」则执行…%s" % (name, scope)
    return t or "未知命令"


def log_summary(cmd):
    """用于运行日志的脱敏摘要，不记录输入文本原文和完整启动参数。"""
    t = cmd.get("type")
    if t == "text":
        return "输入文本（脱敏，共 %d 个字符）" % len(str(cmd.get("text", "")))
    if t == "run":
        args = str(cmd.get("args", "") or "").strip()
        return "启动程序「%s」%s" % (
            _basename(cmd.get("path", "")),
            "，附带 %d 个字符的参数" % len(args) if args else "")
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
    if not region:
        return
    try:
        parse_region_text(region)
    except ValueError as exc:
        errors.append(str(exc))


def _check_int(cmd, key, errors, minimum=None):
    try:
        value = _as_int(cmd.get(key, 0))
    except (TypeError, ValueError):
        errors.append("字段 %s 必须是整数" % key)
        return
    if minimum is not None and value < minimum:
        errors.append("字段 %s 不能小于 %s" % (key, minimum))


def _check_float(cmd, key, errors, minimum=None, maximum=None):
    try:
        value = _as_float(cmd.get(key, 0))
    except (TypeError, ValueError):
        errors.append("字段 %s 必须是数字" % key)
        return
    if value != value or value in (float("inf"), float("-inf")):
        errors.append("字段 %s 必须是有限数字" % key)
        return
    if minimum is not None and value < minimum:
        errors.append("字段 %s 不能小于 %s" % (key, minimum))
    if maximum is not None and value > maximum:
        errors.append("字段 %s 不能大于 %s" % (key, maximum))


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


def validate_command(cmd, path="command", runtime=False):
    """校验单条命令，返回 ``(errors, warnings)``。不递归子命令。"""
    errors = []
    warnings = []
    if not isinstance(cmd, dict):
        return ["命令必须是对象"], warnings
    cmd_type = cmd.get("type")
    spec = COMMAND_SPECS.get(cmd_type)
    if not spec:
        return ["未知命令类型：%r" % (cmd_type,)], warnings

    if cmd_type in ("move", "click"):
        _check_int(cmd, "x", errors)
        _check_int(cmd, "y", errors)
    if cmd_type == "click":
        if cmd.get("button", "left") not in ("left", "right", "middle"):
            errors.append("鼠标键取值无效")
    elif cmd_type == "text":
        if not isinstance(cmd.get("text", ""), str):
            errors.append("字段 text 必须是字符串")
    elif cmd_type == "key":
        combo = cmd.get("combo", "")
        if not isinstance(combo, str) or (runtime and not combo.strip()):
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
        if cmd.get("action", "click") not in ("click", "move"):
            errors.append("图像动作取值无效")
        if cmd.get("button", "left") not in ("left", "right", "middle"):
            errors.append("鼠标键取值无效")
    elif cmd_type == "if":
        _check_template_ref(cmd, errors, warnings, runtime)
        _check_region(cmd, errors)
        _check_float(cmd, "threshold", errors, minimum=0, maximum=1)
    elif cmd_type == "run":
        path_value = cmd.get("path", "")
        if not isinstance(path_value, str):
            errors.append("字段 path 必须是字符串")
        elif runtime and not path_value.strip():
            errors.append("未选择要启动的程序")
        elif not path_value.strip():
            warnings.append("尚未选择要启动的程序")
        if not isinstance(cmd.get("args", ""), str):
            errors.append("字段 args 必须是字符串")
    elif cmd_type == "loop":
        _check_int(cmd, "times", errors, minimum=0)
        if not isinstance(cmd.get("children", []), list):
            errors.append("循环体 children 必须是列表")
    if cmd_type == "if":
        if not isinstance(cmd.get("then", []), list):
            errors.append("条件成立分支 then 必须是列表")
        if not isinstance(cmd.get("else", []), list):
            errors.append("条件不成立分支 else 必须是列表")
    return errors, warnings


def validate_command_tree(commands, prefix="commands", runtime=False):
    """递归校验命令树，返回 ``(errors, warnings)``，信息带 JSON 路径。"""
    errors = []
    warnings = []

    def walk(items, base):
        if not isinstance(items, list):
            errors.append("%s：命令列表必须是数组" % base)
            return
        for index, cmd in enumerate(items):
            node = "%s[%d]" % (base, index)
            node_errors, node_warnings = validate_command(cmd, node, runtime=runtime)
            errors.extend("%s：%s" % (node, msg) for msg in node_errors)
            warnings.extend("%s：%s" % (node, msg) for msg in node_warnings)
            if not isinstance(cmd, dict):
                continue
            cmd_type = cmd.get("type")
            if cmd_type == "loop":
                walk(cmd.get("children", []), node + ".children")
            elif cmd_type == "if":
                walk(cmd.get("then", []), node + ".then")
                walk(cmd.get("else", []), node + ".else")

    walk(commands, prefix)
    return errors, warnings


def validate_runtime(cmd):
    """运行时严格校验，失败抛 ValueError（由执行器包装为命令错误）。"""
    errors, _warnings = validate_command(cmd, path="command", runtime=True)
    if errors:
        raise ValueError("；".join(errors))
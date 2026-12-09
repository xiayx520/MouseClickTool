"""命令（积木）数据模型：结构定义、校验、录制事件 -> 脚本转换、树操作。

一条命令是一个 dict，至少包含 "type" 字段，例如：
    {"type": "click", "x": 100, "y": 200, "button": "left"}
    {"type": "text",  "text": "hello"}
    {"type": "key",   "combo": "ctrl+s"}
    {"type": "wait",  "seconds": 1.5}
    {"type": "image", "image": "xxx.png", "threshold": 0.9, "action": "click"}
    {"type": "run",   "path": "notepad.exe", "args": ""}
    {"type": "loop",  "times": 3, "children": [ ... ]}
    {"type": "if",    "image": "xxx.png", "threshold": 0.9,
     "then": [ ... ], "else": [ ... ]}

路径约定（用于界面里定位节点）：
    节点路径：奇数长度，(索引, 分支, 索引, 分支, ..., 索引)
    列表路径：偶数长度，() 表示根列表，(索引, 分支) 表示某容器的子列表
"""

MODIFIER_NAMES = {
    "ctrl", "ctrl_l", "ctrl_r", "shift", "shift_l", "shift_r",
    "alt", "alt_l", "alt_r", "alt_gr", "cmd", "cmd_l", "cmd_r",
}

MODIFIER_DISPLAY = {
    "ctrl_l": "ctrl", "ctrl_r": "ctrl", "shift_l": "shift", "shift_r": "shift",
    "alt_l": "alt", "alt_r": "alt", "cmd_l": "win", "cmd_r": "win",
    "cmd": "win",
}

# 每种命令的展示名与参数字段
COMMAND_SPECS = {
    "move": {"label": "移动鼠标", "icon": "cursor", "fields": [
        {"key": "x", "label": "X 坐标", "kind": "int", "default": 0},
        {"key": "y", "label": "Y 坐标", "kind": "int", "default": 0},
    ]},
    "click": {"label": "鼠标点击", "icon": "cursor", "fields": [
        {"key": "x", "label": "X 坐标", "kind": "int", "default": 0},
        {"key": "y", "label": "Y 坐标", "kind": "int", "default": 0},
        {"key": "button", "label": "鼠标键", "kind": "choice", "default": "left",
         "options": [("left", "左键"), ("right", "右键"), ("middle", "中键")]},
    ]},
    "text": {"label": "输入文本", "icon": "text", "fields": [
        {"key": "text", "label": "文本内容", "kind": "text", "default": ""},
    ]},
    "key": {"label": "按键/组合键", "icon": "key", "fields": [
        {"key": "combo", "label": "按键", "kind": "hotkey", "default": "enter",
         "hint": "点击「录入按键」后直接按下要使用的键，支持 Ctrl / Shift / Alt / Win 组合"},
    ]},
    "wait": {"label": "等待", "icon": "timer", "fields": [
        {"key": "seconds", "label": "等待秒数", "kind": "float", "default": 1.0},
    ]},
    "scroll": {"label": "滚轮滚动", "icon": "scroll", "fields": [
        {"key": "x", "label": "X 坐标", "kind": "int", "default": 0},
        {"key": "y", "label": "Y 坐标", "kind": "int", "default": 0},
        {"key": "dy", "label": "垂直滚动", "kind": "int", "default": -3,
         "hint": "负数向下，正数向上"},
        {"key": "dx", "label": "水平滚动", "kind": "int", "default": 0},
    ]},
    "image": {"label": "图像识别点击", "icon": "image", "fields": [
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
    "run": {"label": "启动程序", "icon": "run", "fields": [
        {"key": "path", "label": "程序/文件", "kind": "file", "default": ""},
        {"key": "args", "label": "启动参数", "kind": "text", "default": ""},
    ]},
    "loop": {"label": "循环", "icon": "loop", "container": True, "fields": [
        {"key": "times", "label": "循环次数", "kind": "int", "default": 3,
         "hint": "0 表示无限循环"},
    ]},
    "if": {"label": "条件判断", "icon": "if", "container": True, "fields": [
        {"key": "image", "label": "模板截图", "kind": "image", "default": ""},
        {"key": "region", "label": "搜索区域", "kind": "region", "default": "",
         "hint": "留空为全屏；框选的区域不能小于模板，否则无法匹配"},
        {"key": "threshold", "label": "相似度", "kind": "float", "default": 0.9,
         "hint": "屏幕上能找到该图则条件成立"},
    ]},
}

# 供界面“添加命令”菜单使用的顺序
COMMAND_ORDER = ["move", "click", "text", "key", "wait", "scroll",
                 "image", "run", "loop", "if"]


def new_command(cmd_type):
    """按类型生成一条带默认值的命令。"""
    spec = COMMAND_SPECS[cmd_type]
    cmd = {"type": cmd_type}
    for field in spec["fields"]:
        cmd[field["key"]] = field["default"]
    if cmd_type == "loop":
        cmd["children"] = []
    elif cmd_type == "if":
        cmd["then"] = []
        cmd["else"] = []
    return cmd


def type_label(cmd_type):
    spec = COMMAND_SPECS.get(cmd_type)
    return spec["label"] if spec else cmd_type


def describe(cmd):
    """生成命令的一行中文描述。"""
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
        text = "无限循环" if int(times or 0) == 0 else "循环 %s 次" % times
        return "%s（含 %d 条子命令）" % (text, len(cmd.get("children", [])))
    if t == "if":
        name = _basename(cmd.get("image", ""))
        scope = "（限定区域）" if cmd.get("region") else ""
        return "如果屏幕出现「%s」则执行…%s" % (name, scope)
    return t or "未知命令"


def _basename(path):
    if not path:
        return "未选择"
    text = str(path).replace("\\", "/")
    return text.rsplit("/", 1)[-1]


# --------------------------------------------------------------- 树操作

def branch_lists(cmd):
    """容器命令的子列表 [(分支名, 列表引用), ...]。"""
    t = cmd.get("type")
    if t == "loop":
        return [("children", cmd.setdefault("children", []))]
    if t == "if":
        return [("then", cmd.setdefault("then", [])),
                ("else", cmd.setdefault("else", []))]
    return []


def container_branches(cmds):
    """返回当前脚本里所有可插入子命令的容器 [(显示名, 列表路径), ...]。"""
    result = [("最外层", ())]

    def walk(items, base, depth):
        for i, cmd in enumerate(items):
            node_path = base + (i,)
            if cmd.get("type") == "loop":
                label = "  " * depth + "循环（第 %d 条）" % (i + 1)
                result.append((label, node_path + ("children",)))
                walk(cmd.get("children", []), node_path + ("children",), depth + 1)
            elif cmd.get("type") == "if":
                label = "  " * depth + "条件判断（第 %d 条）· 成立时" % (i + 1)
                result.append((label, node_path + ("then",)))
                walk(cmd.get("then", []), node_path + ("then",), depth + 1)
                label = "  " * depth + "条件判断（第 %d 条）· 不成立时" % (i + 1)
                result.append((label, node_path + ("else",)))
                walk(cmd.get("else", []), node_path + ("else",), depth + 1)

    walk(cmds, (), 0)
    return result


def list_at(cmds, list_path):
    """按列表路径取得列表对象。list_path 为偶数长度。"""
    cur = cmds
    i = 0
    while i < len(list_path):
        idx = list_path[i]
        branch = list_path[i + 1]
        node = cur[idx]
        cur = dict(branch_lists(node))[branch]
        i += 2
    return cur


def resolve(cmds, node_path):
    """按节点路径返回 (父列表, 索引, 节点)；找不到返回 (None, -1, None)。"""
    if not node_path:
        return None, -1, None
    parent_path = node_path[:-1]
    index = node_path[-1]
    parent = list_at(cmds, parent_path)
    if index < 0 or index >= len(parent):
        return None, -1, None
    return parent, index, parent[index]


def flat_walk(cmds, base=(), depth=0):
    """深度遍历，产出 (节点路径, 命令, 层级)。"""
    for i, cmd in enumerate(cmds):
        path = base + (i,)
        yield path, cmd, depth
        for branch, sub in branch_lists(cmd):
            for item in flat_walk(sub, path + (branch,), depth + 1):
                yield item


def add_command(cmds, list_path, cmd):
    list_at(cmds, list_path).append(cmd)


def delete_command(cmds, node_path):
    parent, index, _ = resolve(cmds, node_path)
    if parent is not None:
        del parent[index]
        return True
    return False


def replace_command(cmds, node_path, cmd):
    parent, index, _ = resolve(cmds, node_path)
    if parent is not None:
        parent[index] = cmd
        return True
    return False


def move_command(cmds, node_path, delta):
    parent, index, _ = resolve(cmds, node_path)
    if parent is None:
        return None
    new_index = index + delta
    if new_index < 0 or new_index >= len(parent):
        return None
    parent[index], parent[new_index] = parent[new_index], parent[index]
    return node_path[:-1] + (new_index,)


def count_commands(cmds):
    total = 0
    for _path, _cmd, _depth in flat_walk(cmds):
        total += 1
    return total


# --------------------------------------------------------------- 录制 -> 脚本

# 录制转脚本时对鼠标轨迹抽稀：避免长录制生成上万个移动命令，
# 既拖慢转换与保存，也会让脚本页渲染卡死。
MOVE_KEEP_DIST = 20        # 相邻轨迹点的最小间距（像素）
MOVE_KEEP_MS = 200         # 相邻轨迹点的最小时间间隔（毫秒）
MAX_MOVE_COMMANDS = 1500   # 单条脚本中的移动命令上限，超出后均匀抽稀


def _thin_moves(commands, limit=MAX_MOVE_COMMANDS):
    """移动命令过多时均匀抽稀，保留其它类型的命令。"""
    indexes = [i for i, cmd in enumerate(commands) if cmd.get("type") == "move"]
    if len(indexes) <= limit:
        return commands
    step = len(indexes) / float(limit)
    keep = {indexes[min(len(indexes) - 1, int(i * step))] for i in range(limit)}
    keep.add(indexes[-1])
    move_set = set(indexes)
    return [cmd for i, cmd in enumerate(commands) if i not in move_set or i in keep]


def _key_name(info):
    """返回按键的显示名（用于组合键字符串）。"""
    if info.get("key_type") == "char":
        return info.get("char", "")
    if info.get("key_type") == "special":
        name = info.get("name", "")
        return MODIFIER_DISPLAY.get(name, name)
    return ""


def events_to_commands(events, wait_threshold_ms=250, keep_moves=False):
    """把录制的扁平事件序列转换成命令（积木）列表。

    - 连续字符输入会合并为一条“输入文本”命令；
    - 事件之间的较大时间间隔会转换成“等待”命令；
    - 拖动/移动默认忽略；保留时会按距离/时间抽稀，且始终保留动作前的最后位置。
    """
    commands = []
    last_t = 0
    pressed_mods = []
    text_buf = []
    pending_press = {}          # 鼠标键 -> (x, y)：已按下、等待松开配对的点击
    last_move = None            # 上一个已写入脚本的移动点 (x, y, t)
    pending_move = None         # 被抽稀跳过、待动作前补写的移动点

    def flush_text():
        if text_buf:
            commands.append({"type": "text", "text": "".join(text_buf)})
            text_buf.clear()

    def add_wait(gap_ms):
        seconds = round(gap_ms / 1000.0, 2)
        if seconds >= 0.1:
            commands.append({"type": "wait", "seconds": seconds})

    def flush_move():
        nonlocal pending_move, last_move
        if pending_move is None:
            return
        ev = pending_move
        pending_move = None
        x, y, t = int(ev.get("x", 0)), int(ev.get("y", 0)), ev.get("t", 0)
        if last_move is not None and last_move[0] == x and last_move[1] == y:
            return
        commands.append({"type": "move", "x": x, "y": y})
        last_move = (x, y, t)

    for ev in events:
        t = ev.get("t", 0)
        gap = t - last_t
        if gap >= wait_threshold_ms:
            flush_text()
            flush_move()
            add_wait(gap)
        last_t = t
        kind = ev.get("type")

        if kind == "move":
            if not keep_moves:
                continue
            flush_text()
            x, y = int(ev.get("x", 0)), int(ev.get("y", 0))
            if last_move is None:
                commands.append({"type": "move", "x": x, "y": y})
                last_move = (x, y, t)
                continue
            lx, ly, lt = last_move
            if (abs(x - lx) + abs(y - ly) >= MOVE_KEEP_DIST
                    or (t - lt) >= MOVE_KEEP_MS):
                if lx == x and ly == y:       # 位置没变，仅重置计时
                    last_move = (x, y, t)
                    continue
                commands.append({"type": "move", "x": x, "y": y})
                last_move = (x, y, t)
                pending_move = None
            else:
                pending_move = ev
            continue

        # 非移动事件：先把抽稀时待定的最后位置写入，保证动作发生前的坐标完整
        if pending_move is not None:
            flush_text()
            flush_move()

        if kind == "scroll":
            flush_text()
            commands.append({"type": "scroll", "x": ev.get("x", 0), "y": ev.get("y", 0),
                             "dx": ev.get("dx", 0), "dy": ev.get("dy", 0)})
        elif kind == "click":
            button = ev.get("button", "left")
            if ev.get("pressed"):
                pending_press[button] = (ev.get("x", 0), ev.get("y", 0))
            else:
                pos = pending_press.pop(button, None)
                if pos is None:
                    # 只录到“松开”、没录到“按下”（例如在按下鼠标之后才开始录制）时，
                    # 仍按一次完整点击处理，避免转换后的脚本丢掉这次点击。
                    pos = (ev.get("x", 0), ev.get("y", 0))
                flush_text()
                commands.append({"type": "click", "x": pos[0], "y": pos[1],
                                 "button": button})
        elif kind == "key":
            name = _key_name(ev)
            if not name:
                continue
            is_mod = name in MODIFIER_NAMES or \
                (ev.get("key_type") == "special" and ev.get("name") in MODIFIER_NAMES)
            if ev.get("pressed"):
                if is_mod:
                    mod = MODIFIER_DISPLAY.get(ev.get("name"), name)
                    if mod not in pressed_mods:
                        pressed_mods.append(mod)
                    continue
                if ev.get("key_type") == "char" and not pressed_mods:
                    text_buf.append(name)
                else:
                    flush_text()
                    combo = "+".join(pressed_mods + [name])
                    commands.append({"type": "key", "combo": combo})
            else:
                if is_mod:
                    mod = MODIFIER_DISPLAY.get(ev.get("name"), name)
                    if mod in pressed_mods:
                        pressed_mods.remove(mod)

    if pending_move is not None:
        flush_text()
        flush_move()
    flush_text()
    return _thin_moves(commands)

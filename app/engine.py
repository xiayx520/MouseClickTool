"""核心引擎：鼠标连点、鼠标录制、宏回放。

所有引擎均在后台线程运行，通过 on_change 回调通知界面刷新；
跨线程的界面更新由主窗口用队列统一调度。
"""

import os
import shlex
import shutil
import subprocess
import threading
import time

from pynput import keyboard, mouse

BUTTONS = {
    "left": mouse.Button.left,
    "right": mouse.Button.right,
    "middle": mouse.Button.middle,
}

BUTTON_LABELS = {"left": "左键", "middle": "中键", "right": "右键"}


def _command_label(cmd_type):
    from .commands import type_label
    return type_label(cmd_type)

# 修饰键（用于组合键）
MODIFIER_KEYS = {
    "ctrl": keyboard.Key.ctrl, "ctrl_l": keyboard.Key.ctrl_l,
    "ctrl_r": keyboard.Key.ctrl_r, "shift": keyboard.Key.shift,
    "shift_l": keyboard.Key.shift_l, "shift_r": keyboard.Key.shift_r,
    "alt": keyboard.Key.alt, "alt_l": keyboard.Key.alt_l,
    "alt_r": keyboard.Key.alt_r, "alt_gr": keyboard.Key.alt_gr,
    "win": keyboard.Key.cmd, "cmd": keyboard.Key.cmd,
    "cmd_l": keyboard.Key.cmd_l, "cmd_r": keyboard.Key.cmd_r,
}

# 常见特殊键的友好名称 -> pynput 键
SPECIAL_KEYS = {
    "enter": keyboard.Key.enter, "tab": keyboard.Key.tab,
    "space": keyboard.Key.space, "esc": keyboard.Key.esc,
    "backspace": keyboard.Key.backspace, "delete": keyboard.Key.delete,
    "home": keyboard.Key.home, "end": keyboard.Key.end,
    "page_up": keyboard.Key.page_up, "page_down": keyboard.Key.page_down,
    "up": keyboard.Key.up, "down": keyboard.Key.down,
    "left": keyboard.Key.left, "right": keyboard.Key.right,
    "insert": keyboard.Key.insert, "caps_lock": keyboard.Key.caps_lock,
    "print_screen": keyboard.Key.print_screen, "pause": keyboard.Key.pause,
}
for _i in range(1, 13):
    SPECIAL_KEYS["f%d" % _i] = getattr(keyboard.Key, "f%d" % _i)

KEY_ALIASES = {"escape": "esc", "return": "enter", "pgup": "page_up",
               "pgdn": "page_down", "del": "delete", "windows": "win", "super": "win"}


def serialize_key(key):
    """把 pynput 按键转成可存储的字典。"""
    if isinstance(key, keyboard.Key):
        return {"key_type": "special", "name": key.name}
    char = getattr(key, "char", None)
    if char:
        return {"key_type": "char", "char": char}
    vk = getattr(key, "vk", None)
    if vk is not None:
        return {"key_type": "vk", "vk": int(vk)}
    return None


def key_from_event(ev):
    """把录制/存储的按键字典还原为 pynput 可用的按键对象。"""
    ktype = ev.get("key_type")
    if ktype == "special":
        return SPECIAL_KEYS.get(ev.get("name"), None)
    if ktype == "char":
        return ev.get("char")
    if ktype == "vk":
        vk = ev.get("vk")
        return keyboard.KeyCode.from_vk(int(vk)) if vk is not None else None
    return None


def parse_combo(text):
    """把 'ctrl+shift+s' 解析为 ([修饰键对象], 主键对象或字符)。"""
    raw = [p.strip() for p in str(text).split("+") if p.strip()]
    if not raw:
        return [], None
    modifiers = []
    for p in raw[:-1]:
        p = KEY_ALIASES.get(p.lower(), p.lower())
        if p in MODIFIER_KEYS:
            modifiers.append(MODIFIER_KEYS[p])
    main_raw = raw[-1]
    main = KEY_ALIASES.get(main_raw.lower(), main_raw.lower())
    if main in SPECIAL_KEYS:
        main_key = SPECIAL_KEYS[main]
    elif len(main_raw) == 1:
        main_key = main_raw
    else:
        main_key = main  # 交给 pynput 处理
    return modifiers, main_key


def _sleep_until(stop_event, deadline):
    """可被停止打断的精确等待。"""
    while True:
        remain = deadline - time.perf_counter()
        if remain <= 0 or stop_event.is_set():
            return
        time.sleep(min(0.01, remain))


class ClickEngine:
    """鼠标连点引擎。"""

    def __init__(self, on_change=None):
        self._controller = mouse.Controller()
        self._thread = None
        self._stop = threading.Event()
        self._on_change = on_change
        self.button = "left"
        self.interval = 1.0
        self.running = False
        self.click_count = 0
        self._lock = threading.Lock()

    def configure(self, button=None, interval=None):
        with self._lock:
            if button:
                self.button = button
            if interval is not None:
                self.interval = max(0.001, float(interval))

    def start(self):
        if self.running:
            return
        self.running = True
        self.click_count = 0
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._notify()

    def stop(self):
        if not self.running:
            return
        self.running = False
        self._stop.set()
        self._notify()

    def toggle(self):
        self.stop() if self.running else self.start()

    def _run(self):
        while not self._stop.is_set():
            with self._lock:
                button = BUTTONS.get(self.button, mouse.Button.left)
                interval = self.interval
            try:
                self._controller.click(button)
                self.click_count += 1
            except Exception:
                pass
            _sleep_until(self._stop, time.perf_counter() + interval)
        self.running = False
        self._notify()

    def _notify(self):
        if self._on_change:
            try:
                self._on_change()
            except Exception:
                pass


class MouseRecorder:
    """鼠标 + 键盘录制引擎，记录移动/点击/滚轮/按键事件。"""

    MOVE_MIN_DIST = 3      # 移动事件最小像素间隔，避免轨迹过于密集
    MOVE_MIN_MS = 12       # 移动事件最小时间间隔

    def __init__(self, on_change=None):
        self._listener = None
        self._kb_listener = None
        self._on_change = on_change
        self.recording = False
        self.record_moves = True
        self.record_keys = True
        self.ignore_key = None          # 启停热键名，录制时跳过（例如 f8）
        self.events = []
        self._t0 = 0.0
        self._last_move = None
        self._kb_controller = None

    def start(self):
        if self.recording:
            return
        self.events = []
        self._last_move = None
        self._t0 = time.perf_counter()
        self.recording = True
        self._listener = mouse.Listener(
            on_move=self._on_move, on_click=self._on_click, on_scroll=self._on_scroll)
        self._listener.daemon = True
        self._listener.start()
        self._kb_listener = keyboard.Listener(
            on_press=self._on_key_press, on_release=self._on_key_release)
        self._kb_listener.daemon = True
        self._kb_listener.start()
        self._notify()

    def stop(self):
        if not self.recording:
            return
        self.recording = False
        if self._listener:
            self._listener.stop()
            self._listener = None
        if self._kb_listener:
            self._kb_listener.stop()
            self._kb_listener = None
        self._notify()

    def toggle(self):
        self.stop() if self.recording else self.start()

    def _elapsed(self):
        return int((time.perf_counter() - self._t0) * 1000)

    def _on_move(self, x, y):
        if not self.recording or not self.record_moves:
            return
        now = self._elapsed()
        last = self._last_move
        if last is not None:
            lx, ly, lt = last
            if abs(x - lx) < self.MOVE_MIN_DIST and abs(y - ly) < self.MOVE_MIN_DIST:
                return
            if now - lt < self.MOVE_MIN_MS and abs(x - lx) + abs(y - ly) < 8:
                return
        self._last_move = (x, y, now)
        self.events.append({"type": "move", "t": now, "x": int(x), "y": int(y)})

    def _on_click(self, x, y, button, pressed):
        if not self.recording:
            return
        name = getattr(button, "name", "left")
        self.events.append({
            "type": "click", "t": self._elapsed(),
            "x": int(x), "y": int(y), "button": name, "pressed": bool(pressed),
        })

    def _on_scroll(self, x, y, dx, dy):
        if not self.recording:
            return
        self.events.append({
            "type": "scroll", "t": self._elapsed(),
            "x": int(x), "y": int(y), "dx": int(dx), "dy": int(dy),
        })

    # ------------------------------------------------------------ 键盘
    def _on_key_press(self, key):
        if not self.recording or not self.record_keys:
            return
        info = serialize_key(key)
        if not info:
            return
        if self.ignore_key and info.get("name") == self.ignore_key:
            return
        info.update({"type": "key", "t": self._elapsed(), "pressed": True})
        self.events.append(info)

    def _on_key_release(self, key):
        if not self.recording or not self.record_keys:
            return
        info = serialize_key(key)
        if not info:
            return
        if self.ignore_key and info.get("name") == self.ignore_key:
            return
        info.update({"type": "key", "t": self._elapsed(), "pressed": False})
        self.events.append(info)

    @property
    def duration(self):
        return self.events[-1]["t"] if self.events else 0

    def _notify(self):
        if self._on_change:
            try:
                self._on_change()
            except Exception:
                pass


class MacroPlayer:
    """宏回放引擎。loop=0 表示无限循环。

    支持两种播放对象：
      - Macro：events 为扁平事件列表（录制产物）
      - Script：命令树（可视化积木生成），见 commands.py
    """

    def __init__(self, on_change=None, on_error=None):
        self._controller = mouse.Controller()
        self._kb_controller = keyboard.Controller()
        self._thread = None
        self._stop = threading.Event()
        self._on_change = on_change
        self._on_error = on_error
        self.running = False
        self.loop = 1
        self.current_name = ""

    def play(self, macro, loop=1):
        if self.running:
            return
        self.running = True
        self.loop = loop
        self.current_name = getattr(macro, "name", "")
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(macro,), daemon=True)
        self._thread.start()
        self._notify()

    def stop(self):
        if not self.running:
            return
        self.running = False
        self._stop.set()
        self._notify()

    def toggle(self, macro, loop=1):
        if self.running:
            self.stop()
        else:
            self.play(macro, loop)

    # 兼容：接受命令树或扁平事件列表
    def _run(self, target):
        commands = getattr(target, "commands", None)
        cycles = 0
        while not self._stop.is_set():
            if commands:
                self._exec_block(commands)
            else:
                self._play_events(getattr(target, "events", []))
            cycles += 1
            if self.loop and cycles >= self.loop:
                break
        self.running = False
        self._notify()

    # -------------------------------------------------- 扁平事件（录制回放）
    def _play_events(self, events):
        prev_t = 0
        for ev in events:
            if self._stop.is_set():
                return
            delay = (ev.get("t", 0) - prev_t) / 1000.0
            prev_t = ev.get("t", 0)
            if delay > 0:
                _sleep_until(self._stop, time.perf_counter() + delay)
            self._dispatch(ev)

    # -------------------------------------------------- 命令树（脚本执行）
    def _exec_block(self, commands):
        for cmd in commands:
            if self._stop.is_set():
                return
            self._exec_command(cmd)

    def _exec_command(self, cmd):
        kind = cmd.get("type")
        try:
            if kind == "move":
                self._controller.position = (int(cmd.get("x", 0)), int(cmd.get("y", 0)))
            elif kind == "click":
                self._controller.position = (int(cmd.get("x", 0)), int(cmd.get("y", 0)))
                button = BUTTONS.get(cmd.get("button", "left"), mouse.Button.left)
                self._controller.click(button)
            elif kind == "text":
                self._kb_controller.type(str(cmd.get("text", "")))
            elif kind == "key":
                self._press_combo(cmd.get("combo", ""))
            elif kind == "wait":
                _sleep_until(self._stop, time.perf_counter() + max(0.0, float(cmd.get("seconds", 0))))
            elif kind == "scroll":
                self._controller.position = (int(cmd.get("x", 0)), int(cmd.get("y", 0)))
                self._controller.scroll(int(cmd.get("dx", 0)), int(cmd.get("dy", 0)))
            elif kind == "run":
                self._run_program(cmd)
            elif kind == "image":
                self._exec_image(cmd)
            elif kind == "loop":
                self._exec_loop(cmd)
            elif kind == "if":
                self._exec_if(cmd)
        except Exception as exc:
            self._report_error("命令「%s」执行失败：%s" % (_command_label(kind), exc))

    def _report_error(self, message):
        if self._on_error:
            try:
                self._on_error(message)
            except Exception:
                pass

    def _press_combo(self, combo):
        modifiers, main = parse_combo(combo)
        if main is None:
            return
        for mod in modifiers:
            self._kb_controller.press(mod)
        self._kb_controller.press(main)
        self._kb_controller.release(main)
        for mod in reversed(modifiers):
            self._kb_controller.release(mod)

    def _run_program(self, cmd):
        """启动程序 / 打开文件。

        兼容：带引号的路径、环境变量、PATH 中的命令名、多参数、
        快捷方式（.lnk）以及 bat/cmd 等脚本，避免静默失败。
        """
        path = str(cmd.get("path", "")).strip()
        if not path:
            raise ValueError("未选择要启动的程序")
        if len(path) >= 2 and path[0] == path[-1] and path[0] in "\"'":
            path = path[1:-1].strip()
        path = os.path.expandvars(os.path.expanduser(path))

        args = str(cmd.get("args", "")).strip()
        try:
            arg_list = shlex.split(args, posix=False) if args else []
        except ValueError:
            arg_list = [args] if args else []
        arg_list = [a[1:-1] if len(a) >= 2 and a[0] == a[-1] == '"' else a
                    for a in arg_list]

        ext = os.path.splitext(path)[1].lower()
        if not os.path.isabs(path) and not os.path.exists(path):
            found = shutil.which(path)
            if found:
                path = found
        cwd = os.path.dirname(os.path.abspath(path)) if os.path.isabs(path) else None

        # 快捷方式和普通文档交给系统外壳打开；.lnk 不能用 CreateProcess 启动
        if ext == ".lnk" or ext not in (".exe", ".com", ".bat", ".cmd"):
            os.startfile(path)
            return
        try:
            subprocess.Popen([path] + arg_list, cwd=cwd)
        except OSError:
            # 部分需要系统外壳或提权的程序，退回 ShellExecute 再试一次
            os.startfile(path)

    def _exec_loop(self, cmd):
        times = int(cmd.get("times", 1) or 0)
        children = cmd.get("children", [])
        if times == 0:                       # 无限循环
            while not self._stop.is_set():
                self._exec_block(children)
                if self._stop.is_set():
                    return
        else:
            for _ in range(max(0, times)):
                if self._stop.is_set():
                    return
                self._exec_block(children)

    def _exec_if(self, cmd):
        from . import vision
        exists = False
        try:
            template = vision.load_template(cmd.get("image", ""))
            screen = vision.grab_screen()
            hit = vision.match_template(screen, template,
                                        threshold=float(cmd.get("threshold", 0.9)))
            exists = hit is not None
        except Exception:
            exists = False
        self._exec_block(cmd.get("then", []) if exists else cmd.get("else", []))

    def _exec_image(self, cmd):
        from . import vision
        template = vision.load_template(cmd.get("image", ""))
        if template is None:
            return
        threshold = float(cmd.get("threshold", 0.9))
        timeout = float(cmd.get("timeout", 0.0) or 0.0)
        deadline = time.perf_counter() + max(0.0, timeout)
        match = None
        while True:
            if self._stop.is_set():
                return
            match = vision.match_center(vision.grab_screen(), template, threshold=threshold)
            if match or timeout <= 0 or time.perf_counter() >= deadline:
                break
            _sleep_until(self._stop, time.perf_counter() + 0.3)
        if not match:
            return
        cx, cy, _score = match
        cx += int(cmd.get("offset_x", 0))
        cy += int(cmd.get("offset_y", 0))
        self._controller.position = (cx, cy)
        if cmd.get("action", "click") == "click":
            button = BUTTONS.get(cmd.get("button", "left"), mouse.Button.left)
            self._controller.click(button)

    # -------------------------------------------------- 扁平事件单条派发
    def _dispatch(self, ev):
        kind = ev.get("type")
        try:
            if kind == "move":
                self._controller.position = (ev["x"], ev["y"])
            elif kind == "click":
                self._controller.position = (ev["x"], ev["y"])
                button = BUTTONS.get(ev.get("button", "left"), mouse.Button.left)
                if ev.get("pressed"):
                    self._controller.press(button)
                else:
                    self._controller.release(button)
            elif kind == "scroll":
                self._controller.position = (ev["x"], ev["y"])
                self._controller.scroll(ev.get("dx", 0), ev.get("dy", 0))
            elif kind == "key":
                self._dispatch_key(ev)
            elif kind == "text":
                self._kb_controller.type(ev.get("text", ""))
        except Exception:
            pass

    def _dispatch_key(self, ev):
        key = key_from_event(ev)
        if key is None:
            return
        if ev.get("pressed"):
            self._kb_controller.press(key)
        else:
            self._kb_controller.release(key)

    def _notify(self):
        if self._on_change:
            try:
                self._on_change()
            except Exception:
                pass


def interval_from_settings(frequency, custom_value, custom_unit):
    """把下拉选项/自定义值换算成“每次点击间隔（秒）”。"""
    presets = {
        "1次/秒": 1.0,
        "5次/秒": 0.2,
        "10次/秒": 0.1,
        "20次/秒": 0.05,
        "50次/秒": 0.02,
        "100次/秒": 0.01,
    }
    if frequency in presets:
        return presets[frequency]
    try:
        value = float(custom_value)
    except (TypeError, ValueError):
        return 1.0
    if value <= 0:
        return 1.0
    if custom_unit == "次/秒":
        return 1.0 / value
    return value

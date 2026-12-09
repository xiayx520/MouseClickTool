"""核心引擎：鼠标连点、鼠标录制、宏回放。

所有引擎均在后台线程运行，通过 on_change 回调通知界面刷新；
跨线程的界面更新由主窗口用队列统一调度。
"""

import threading
import time

from pynput import mouse

BUTTONS = {
    "left": mouse.Button.left,
    "right": mouse.Button.right,
    "middle": mouse.Button.middle,
}

BUTTON_LABELS = {"left": "左键", "middle": "中键", "right": "右键"}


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
    """鼠标录制引擎，记录移动/点击/滚轮事件。"""

    MOVE_MIN_DIST = 3      # 移动事件最小像素间隔，避免轨迹过于密集
    MOVE_MIN_MS = 12       # 移动事件最小时间间隔

    def __init__(self, on_change=None):
        self._listener = None
        self._on_change = on_change
        self.recording = False
        self.record_moves = True
        self.events = []
        self._t0 = 0.0
        self._last_move = None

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
        self._notify()

    def stop(self):
        if not self.recording:
            return
        self.recording = False
        if self._listener:
            self._listener.stop()
            self._listener = None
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
    """宏回放引擎。loop=0 表示无限循环。"""

    def __init__(self, on_change=None):
        self._controller = mouse.Controller()
        self._thread = None
        self._stop = threading.Event()
        self._on_change = on_change
        self.running = False
        self.loop = 1
        self.current_name = ""

    def play(self, macro, loop=1):
        if self.running:
            return
        self.running = True
        self.loop = loop
        self.current_name = macro.name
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

    def _run(self, macro):
        events = macro.events
        cycles = 0
        while not self._stop.is_set():
            prev_t = 0
            for ev in events:
                if self._stop.is_set():
                    break
                delay = (ev.get("t", 0) - prev_t) / 1000.0
                prev_t = ev.get("t", 0)
                if delay > 0:
                    _sleep_until(self._stop, time.perf_counter() + delay)
                self._dispatch(ev)
            cycles += 1
            if self.loop and cycles >= self.loop:
                break
        self.running = False
        self._notify()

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
        except Exception:
            pass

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

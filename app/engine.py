"""核心引擎：鼠标连点、鼠标录制、宏回放门面。

所有引擎均在后台线程运行，通过回调通知界面刷新；
脚本与录制事件的执行细节位于 runner.py。
"""

import copy
import logging
import random
import threading
import time
import uuid

from pynput import keyboard, mouse

from . import win_utils
from .diagnostics import RunEvent
from .input_keys import (  # noqa: F401  (兼容旧导入路径)
    BUTTONS,
    BUTTON_LABELS,
    KEY_ALIASES,
    MODIFIER_KEYS,
    SPECIAL_KEYS,
    key_from_event,
    parse_combo,
    serialize_key,
)
from .runner import RunOptions, RunState, ScriptRunner
from .runtime import default_runtime
from .version import APP_VERSION

LOGGER = logging.getLogger(__name__)


def _sleep_until(stop_event, deadline):
    """可被停止打断的精确等待。"""
    while True:
        remain = deadline - time.perf_counter()
        if remain <= 0 or stop_event.is_set():
            return
        time.sleep(min(0.01, remain))


class ClickEngine:
    """鼠标连点引擎。"""

    def __init__(self, on_change=None, on_error=None):
        self._controller = mouse.Controller()
        self._thread = None
        self._stop = threading.Event()
        self._on_change = on_change
        self._on_error = on_error
        self.button = "left"
        self.interval = 1.0
        self.limit = 0
        self.start_delay = 0.0
        self.jitter = 0.0
        self.fixed = False
        self.x = 0
        self.y = 0
        self.hold = 0.0
        self.double = False
        self.countdown = 0.0
        self.running = False
        self.click_count = 0
        self._lock = threading.Lock()

    def configure(self, button=None, interval=None, limit=None, start_delay=None,
                  jitter=None, fixed=None, x=None, y=None, hold=None, double=None):
        with self._lock:
            if button:
                self.button = button
            if interval is not None:
                self.interval = max(0.001, float(interval))
            if limit is not None:
                self.limit = max(0, int(limit))
            if start_delay is not None:
                self.start_delay = max(0.0, float(start_delay))
            if jitter is not None:
                self.jitter = max(0.0, min(0.9, float(jitter)))
            if fixed is not None:
                self.fixed = bool(fixed)
            if x is not None:
                self.x = int(x)
            if y is not None:
                self.y = int(y)
            if hold is not None:
                self.hold = max(0.0, min(10.0, float(hold)))
            if double is not None:
                self.double = bool(double)

    def start(self):
        if self.running:
            return
        self.running = True
        self.click_count = 0
        self.countdown = self.start_delay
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

    def _report_error(self, message):
        if self._on_error:
            try:
                self._on_error(message)
            except Exception:
                LOGGER.exception("连点错误回调失败")

    def _run(self):
        try:
            if self.start_delay > 0:
                deadline = time.perf_counter() + self.start_delay
                while not self._stop.is_set():
                    remain = deadline - time.perf_counter()
                    self.countdown = max(0.0, remain)
                    if remain <= 0:
                        break
                    time.sleep(min(0.05, remain))
            self.countdown = 0.0

            while not self._stop.is_set():
                with self._lock:
                    button = BUTTONS.get(self.button, mouse.Button.left)
                    interval = self.interval
                    limit = self.limit
                    jitter = self.jitter
                    fixed = self.fixed
                    x, y = self.x, self.y
                    hold = self.hold
                    double = self.double
                try:
                    if fixed:
                        self._controller.position = (x, y)
                    if double:
                        self._controller.click(button)
                        time.sleep(0.05)
                        self._controller.click(button)
                    elif hold > 0:
                        self._controller.press(button)
                        try:
                            _sleep_until(self._stop, time.perf_counter() + hold)
                        finally:
                            self._controller.release(button)
                    else:
                        self._controller.click(button)
                    self.click_count += 1
                except Exception as exc:
                    # 输入设备异常直接停止连点并上报，避免后台线程静默空转
                    self._report_error("连点执行失败：%s" % exc)
                    break
                if limit and self.click_count >= limit:
                    break
                if jitter:
                    interval *= random.uniform(1.0 - jitter, 1.0 + jitter)
                _sleep_until(self._stop, time.perf_counter() + interval)
        finally:
            self.countdown = 0.0
            self.running = False
            self._notify()

    def _notify(self):
        if self._on_change:
            try:
                self._on_change()
            except Exception:
                LOGGER.exception("连点状态回调失败")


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
        self.ignore_keys = set()        # 启停/急停热键，录制时跳过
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
        if info.get("name") in self.ignore_keys:
            return
        info.update({"type": "key", "t": self._elapsed(), "pressed": True})
        self.events.append(info)

    def _on_key_release(self, key):
        if not self.recording or not self.record_keys:
            return
        info = serialize_key(key)
        if not info:
            return
        if info.get("name") in self.ignore_keys:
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
                LOGGER.exception("录制状态回调失败")


class MacroPlayer:
    """宏/脚本回放门面：线程、暂停/继续、倍速、调试入口。

    真正的命令执行在 runner.ScriptRunner 中完成；命令树与录制事件在开始时
    做深拷贝快照，运行期间编辑脚本不会影响本次执行。
    """

    def __init__(self, on_change=None, on_error=None, on_event=None, runtime=None):
        self._on_change = on_change
        self._on_error = on_error
        self._on_event = on_event
        self._thread = None
        self._stop = threading.Event()
        self._pause = threading.Event()
        self._binding = None
        self.speed = 1.0
        self.running = False
        self.loop = 1
        self.current_name = ""
        self.state = None
        self._runtime = runtime or default_runtime()
        self.runner = ScriptRunner(
            self._runtime, emit_callback=self._handle_event,
            on_error=self._handle_error)

    # ------------------------------------------------------------ 只读状态
    @property
    def paused(self):
        return self.running and self.state is not None and self._pause.is_set()

    @property
    def waiting_window(self):
        return bool(self.state and self.state.waiting_window)

    @property
    def current_path(self):
        return self.state.current_path if self.state else ()

    @property
    def progress_text(self):
        return self.state.progress_text() if self.state else ""

    @property
    def step_count(self):
        return self.state.step_count if self.state else 0

    @property
    def paused_reason(self):
        return self.state.paused_reason if self.state else ""

    @property
    def mode(self):
        return self.state.options.mode if self.state else "run"

    @property
    def run_id(self):
        return self.state.run_id if self.state else ""

    # ------------------------------------------------------------ 控制
    def play(self, macro, loop=1, binding=None, options=None, scripts=None,
             args=None):
        if self.running:
            return
        options = options or RunOptions()
        if loop is None:
            loop = 1
        self.loop = int(loop)
        self._binding = binding
        self._stop = threading.Event()
        self._pause = threading.Event()
        self.running = True
        self.current_name = getattr(macro, "name", "")
        commands = copy.deepcopy(getattr(macro, "commands", None) or [])
        events = copy.deepcopy(getattr(macro, "events", None) or [])
        pool = list(scripts or [])
        macro_id = getattr(macro, "id", "")
        if not any(getattr(item, "id", None) == macro_id for item in pool):
            pool.append(macro)
        self.runner.set_scripts(pool)
        total_commands = 0
        if commands:
            from .commands import count_commands
            total_commands = count_commands(commands)
        state = RunState(
            run_id=uuid.uuid4().hex[:12],
            macro_id=macro_id,
            macro_name=self.current_name,
            options=options,
            binding=binding,
            stop_event=self._stop,
            pause_event=self._pause,
            speed=self.speed,
            total_commands=total_commands,
            macro_params=copy.deepcopy(getattr(macro, "params", None) or []),
            root_args=dict(args or {}),
        )
        if options.step_mode or options.start_paused:
            self._pause.set()
            state.paused_reason = "step" if options.step_mode else "user"
        self.state = state
        self._thread = threading.Thread(
            target=self._run, args=(macro, commands, events, state, options),
            daemon=True)
        self._thread.start()
        self._notify()

    def stop(self):
        if not self.running:
            return
        self._stop.set()
        self._pause.clear()
        if self.state and not self.state.paused_reason:
            self.state.paused_reason = ""
        if self.state:
            self.state.waiting_window = False
        self._notify()

    def pause(self):
        if not self.running or self.state is None:
            return
        if not self._pause.is_set():
            self.state.paused_reason = self.state.paused_reason or "user"
            self._pause.set()
            self.runner.emit_control("pause", summary="用户暂停",
                                     detail={"reason": "user"})
        self._notify()

    def resume(self):
        if not self.running or self.state is None:
            return
        self.state.options.step_mode = False
        self.state.step_once = False
        self.state.paused_reason = ""
        self._pause.clear()
        self.runner.emit_control("resume", summary="继续运行")
        self._notify()

    def step(self):
        """在暂停状态下单步执行下一条命令。"""
        if not self.running or self.state is None or not self._pause.is_set():
            return False
        self.state.options.step_mode = True
        self.state.step_once = True
        self.state.paused_reason = ""
        self._pause.clear()
        self.runner.emit_control("step", summary="单步继续")
        self._notify()
        return True

    def toggle_pause(self):
        if not self.running:
            return
        if self._pause.is_set():
            self.resume()
        else:
            self.pause()

    def toggle(self, macro, loop=1, binding=None, options=None, scripts=None,
               args=None):
        if self.running:
            self.stop()
        else:
            self.play(macro, loop, binding=binding, options=options,
                      scripts=scripts, args=args)

    # ------------------------------------------------------------ 线程主体
    def _run(self, macro, commands, events, state, options):
        started = time.perf_counter()
        binding_summary = ""
        binding = state.binding
        if binding:
            binding_summary = binding.get("title", "")
        exit_reason = ""
        status = "finished"
        self.runner.attach(state)
        start_detail = self.runner.build_run_start_detail(state, binding_summary)
        self.runner.emit_control("run_start", summary="开始运行",
                                 detail=start_detail)
        try:
            if binding and binding.get("require_foreground") and not options.dry_run:
                hwnd = self.runner._resolve_hwnd(binding)
                if hwnd and not self._runtime.window.activate(hwnd):
                    self.runner.emit_control(
                        "warning", level="warning",
                        summary="无法自动激活目标窗口，将等待其进入前台",
                        detail={"title": binding.get("title", "")})
            cycles = 0
            while not self._stop.is_set():
                if not commands and not events:
                    break
                cycles += 1
                if commands:
                    exit_reason = self.runner.run_commands(commands, state, cycle=cycles)
                else:
                    exit_reason = self.runner.run_events(events, state, cycle=cycles)
                if state.status == "failed" or self._stop.is_set() or state.returned:
                    break
                if self.loop and cycles >= self.loop:
                    break
            if state.status == "failed":
                status = "failed"
                exit_reason = state.exit_reason or exit_reason
            elif self._stop.is_set():
                status = "stopped"
                exit_reason = "用户停止"
            else:
                status = "finished"
                exit_reason = ""
            if state:
                state.status = status
                state.exit_reason = exit_reason
            self.runner._emit(
                "run_end", level="error" if status == "failed" else "info",
                summary="运行结束", status=status,
                elapsed_ms=(time.perf_counter() - started) * 1000,
                detail={"exit_reason": exit_reason, "cycles": cycles,
                        "status": status},
            )
        except Exception as exc:
            status = "failed"
            exit_reason = "运行异常：%s" % exc
            LOGGER.exception("脚本运行发生未预期异常")
            self.runner._emit(
                "run_end", level="error", summary="运行异常", status="failed",
                elapsed_ms=(time.perf_counter() - started) * 1000,
                detail={"exit_reason": exit_reason, "error": str(exc)})
            self._handle_error(exit_reason)
        finally:
            if state:
                state.waiting_window = False
                state.paused_reason = ""
            self._pause.clear()
            self._binding = None
            self.running = False
            self._notify()

    def _handle_event(self, ev):
        if self._on_event:
            try:
                self._on_event(ev)
            except Exception:
                LOGGER.exception("运行事件回调失败")

    def _handle_error(self, message):
        if self._on_error:
            try:
                self._on_error(message)
            except Exception:
                LOGGER.exception("回放错误回调失败")

    def _notify(self):
        if self._on_change:
            try:
                self._on_change()
            except Exception:
                LOGGER.exception("回放状态回调失败")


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
"""引擎门面：连点参数/停止/异常、录制事件处理、MacroPlayer 线程与调试控制。"""

import threading
import time
from types import SimpleNamespace

import pytest
from pynput import keyboard, mouse

from app import engine
from app.engine import ClickEngine, MacroPlayer, MouseRecorder
from app.runner import RunOptions
from app.version import APP_VERSION
from tests.helpers import FakeRuntime, join_thread, wait_until


# ------------------------------------------------------------------ 连点引擎

class FakeController:
    def __init__(self):
        self.position = None
        self.actions = []
        self.fail = False

    def click(self, button):
        if self.fail:
            raise RuntimeError("设备断开")
        self.actions.append(("click", self.position, button))

    def press(self, button):
        if self.fail:
            raise RuntimeError("设备断开")
        self.actions.append(("press", button))

    def release(self, button):
        self.actions.append(("release", button))


def test_click_engine_configure_clamps_values():
    eng = ClickEngine()
    eng.configure(button="right", interval=0.00001, limit=-5, start_delay=-2,
                  jitter=9, fixed=True, x="12", y=34, hold=99, double=True)
    assert eng.button == "right"
    assert eng.interval == 0.001
    assert eng.limit == 0 and eng.start_delay == 0
    assert eng.jitter == 0.9
    assert eng.fixed is True and (eng.x, eng.y) == (12, 34)
    assert eng.hold == 10 and eng.double is True
    eng.configure(button="", interval=0.5, limit=3, jitter=-1, hold=-1,
                  fixed=False, double=False)
    assert eng.button == "right"
    assert eng.interval == 0.5 and eng.limit == 3
    assert eng.jitter == 0.0 and eng.hold == 0.0


def test_click_engine_limit_double_click_and_fixed_position():
    changes = []
    eng = ClickEngine(on_change=lambda: changes.append(1))
    eng._controller = FakeController()
    eng.configure(button="right", interval=0.001, limit=1, jitter=0.2,
                  fixed=True, x=7, y=8, double=True)
    eng.start()
    assert eng.running is True
    assert wait_until(lambda: not eng.running)
    assert eng.click_count == 1
    assert eng._controller.actions == [
        ("click", (7, 8), mouse.Button.right),
        ("click", (7, 8), mouse.Button.right),
    ]
    assert changes
    # 运行中重复 start 不会启动第二个线程
    eng.start()
    first_thread = eng._thread
    eng.start()
    assert eng._thread is first_thread
    assert wait_until(lambda: not eng.running)
    # 非运行状态 stop 是空操作
    eng.stop()


def test_click_engine_hold_and_jitter_and_limit():
    eng = ClickEngine()
    eng._controller = FakeController()
    eng.configure(interval=0.001, limit=2, jitter=0.5, fixed=False, hold=0.005)
    eng.start()
    assert wait_until(lambda: not eng.running)
    assert eng.click_count == 2
    presses = [a for a in eng._controller.actions if a[0] == "press"]
    releases = [a for a in eng._controller.actions if a[0] == "release"]
    assert len(presses) == 2 and len(releases) == 2
    assert [a[0] for a in eng._controller.actions] == ["press", "release"] * 2


def test_click_engine_start_delay_and_stop_before_click():
    eng = ClickEngine()
    eng._controller = FakeController()
    eng.configure(interval=0.001, limit=5, start_delay=0.05)
    eng.start()
    time.sleep(0.01)
    assert eng.running is True
    eng.stop()
    assert wait_until(lambda: not eng.running)
    assert join_thread(eng._thread)
    assert eng.countdown == 0.0
    assert eng.click_count == 0
    assert eng._controller.actions == []


def test_click_engine_error_reports_and_stops():
    errors = []
    eng = ClickEngine(on_error=errors.append)
    eng._controller = FakeController()
    eng._controller.fail = True
    eng.configure(interval=0.001, limit=0)
    eng.start()
    assert wait_until(lambda: not eng.running)
    assert errors and "设备断开" in errors[0] and "连点执行失败" in errors[0]
    assert eng.click_count == 0

    # 错误回调自身抛异常也不能拖垮线程
    eng2 = ClickEngine(on_error=lambda m: (_ for _ in ()).throw(RuntimeError("cb")),
                       on_change=lambda: (_ for _ in ()).throw(RuntimeError("cb")))
    eng2._controller = FakeController()
    eng2._controller.fail = True
    eng2.configure(interval=0.001, limit=1)
    eng2.start()
    assert wait_until(lambda: not eng2.running)


def test_click_engine_toggle():
    eng = ClickEngine()
    eng._controller = FakeController()
    eng.configure(interval=0.02, limit=0)
    eng.toggle()
    assert eng.running is True
    assert wait_until(lambda: eng.click_count >= 1)
    eng.toggle()
    assert wait_until(lambda: not eng.running)


# ------------------------------------------------------------------ 录制引擎

class FakeListener:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.daemon = False
        self.started = False
        self.stopped = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True


def test_mouse_recorder_start_stop_and_toggle(monkeypatch):
    created = []

    def mouse_listener(**kwargs):
        listener = FakeListener(**kwargs)
        created.append(("mouse", listener))
        return listener

    def keyboard_listener(**kwargs):
        listener = FakeListener(**kwargs)
        created.append(("keyboard", listener))
        return listener

    monkeypatch.setattr(engine.mouse, "Listener", mouse_listener)
    monkeypatch.setattr(engine.keyboard, "Listener", keyboard_listener)
    changes = []
    rec = MouseRecorder(on_change=lambda: changes.append(1))
    rec.start()
    rec.start()  # 重复 start 忽略
    assert rec.recording is True
    assert len(created) == 2
    assert all(item[1].started and item[1].daemon for item in created)
    rec.stop()
    rec.stop()  # 重复 stop 忽略
    assert rec.recording is False
    assert all(item[1].stopped for item in created)
    assert changes

    rec.toggle()
    assert rec.recording is True
    rec.toggle()
    assert rec.recording is False


def test_mouse_recorder_event_handlers():
    rec = MouseRecorder()
    rec.recording = True
    rec._t0 = time.perf_counter() - 0.2

    rec._on_move(0, 0)
    rec._on_move(1, 1)      # 距离过近被过滤
    rec._on_move(10, 10)
    rec._on_move(10, 10)    # 原地移动被过滤
    moves = [e for e in rec.events if e["type"] == "move"]
    assert len(moves) == 2 and moves[0]["x"] == 0 and moves[1]["x"] == 10

    rec._on_click(5, 6, mouse.Button.left, True)
    rec._on_click(5, 6, mouse.Button.left, False)
    rec._on_scroll(1, 2, 0, -3)
    rec._on_key_press(keyboard.KeyCode.from_char("a"))
    rec._on_key_release(keyboard.KeyCode.from_char("a"))
    rec._on_key_press(keyboard.Key.ctrl_l)
    rec._on_key_release(keyboard.Key.ctrl_l)
    rec.ignore_keys = {"f8"}
    rec._on_key_press(keyboard.Key.f8)  # 被忽略
    rec.ignore_keys = set()
    rec._on_key_press(object())          # 无法序列化被忽略
    types = [e["type"] for e in rec.events]
    assert types.count("click") == 2 and types.count("key") == 4
    assert any(e["type"] == "key" and e.get("name") == "ctrl_l" and e["pressed"]
               for e in rec.events)
    assert any(e["type"] == "scroll" and e["dy"] == -3 for e in rec.events)
    assert rec.duration >= 0

    count = len(rec.events)
    rec.record_moves = False
    rec._on_move(100, 100)
    assert len(rec.events) == count
    rec.record_keys = False
    rec._on_key_press(keyboard.KeyCode.from_char("b"))
    assert len(rec.events) == count
    rec.recording = False
    rec._on_click(1, 1, mouse.Button.left, True)
    rec._on_scroll(1, 1, 0, 1)
    rec._on_key_press(keyboard.KeyCode.from_char("c"))
    assert len(rec.events) == count


def test_mouse_recorder_callback_exception_is_logged_only():
    rec = MouseRecorder(on_change=lambda: (_ for _ in ()).throw(RuntimeError("cb")))
    rec.recording = True
    rec.stop()


# ------------------------------------------------------------------ MacroPlayer

def _script_macro(commands, name="脚本", mid="m1"):
    return SimpleNamespace(id=mid, name=name, commands=commands, events=[])


def test_macro_player_runs_script_emits_events_and_finishes():
    rt = FakeRuntime()
    raw_events = []
    changes = []
    player = MacroPlayer(on_change=lambda: changes.append(1),
                         on_event=raw_events.append, runtime=rt)
    macro = _script_macro([{"type": "move", "x": 1, "y": 2},
                           {"type": "click", "x": 3, "y": 4, "button": "left"}])
    player.play(macro, loop=1)
    assert join_thread(player._thread)
    assert not player.running
    assert rt.input.calls == [("move", 1, 2), ("click", 3, 4, "left")]
    kinds = [e.kind for e in raw_events]
    assert kinds[0] == "run_start" and kinds[-1] == "run_end"
    assert kinds.count("command_start") == 2 and kinds.count("command_end") == 2
    end = raw_events[-1]
    assert end.status == "finished" and end.detail["exit_reason"] == ""
    assert raw_events[0].detail["app_version"] == APP_VERSION
    assert raw_events[0].detail["options"]["failure_policy"] == "stop"
    assert player.current_path == (1,)
    assert player.step_count == 2
    assert player.run_id == raw_events[0].run_id
    assert player.mode == "run"
    assert player.waiting_window is False
    assert player.paused is False
    assert changes


def test_macro_player_snapshot_and_loop_sequence_numbers():
    rt = FakeRuntime(blocking=True)
    raw_events = []
    player = MacroPlayer(on_event=raw_events.append, runtime=rt)
    macro = _script_macro([{"type": "wait", "seconds": 0.03},
                           {"type": "move", "x": 1, "y": 2}])
    player.play(macro, loop=1)
    assert wait_until(lambda: bool(rt.sleeper.sleep_calls))
    assert player.play(macro) is None       # 运行中再次 play 被忽略
    macro.commands[1]["x"] = 99
    macro.commands.append({"type": "move", "x": 8, "y": 8})
    assert join_thread(player._thread)
    assert rt.input.calls == [("move", 1, 2)]  # 运行期间编辑不影响本次快照

    rt2 = FakeRuntime()
    events2 = []
    player2 = MacroPlayer(on_event=events2.append, runtime=rt2)
    move_macro = _script_macro([{"type": "move", "x": 1, "y": 1}])
    player2.play(move_macro, loop=2)
    assert join_thread(player2._thread)
    assert rt2.input.calls == [("move", 1, 1), ("move", 1, 1)]
    assert [e.seq for e in events2] == list(range(1, len(events2) + 1))
    starts = [e for e in events2 if e.kind == "command_start"]
    assert [e.cycle for e in starts] == [1, 2]
    assert events2[-1].status == "finished"


def test_macro_player_stop_and_loop_infinite():
    rt = FakeRuntime(blocking=True)
    events = []
    player = MacroPlayer(on_event=events.append, runtime=rt)
    macro = _script_macro([{"type": "wait", "seconds": 0.005}])
    player.play(macro, loop=0)
    assert wait_until(lambda: bool(rt.sleeper.sleep_calls))
    player.stop()
    assert wait_until(lambda: not player.running)
    assert join_thread(player._thread)
    assert events[-1].kind == "run_end"
    assert events[-1].status == "stopped"
    assert events[-1].detail["exit_reason"] == "用户停止"
    player.stop()  # 非运行状态安全


def test_macro_player_failure_reports_error_and_run_end():
    rt = FakeRuntime()
    rt.input.fail("click", times=5, message="被占用")
    raw_events = []
    errors = []
    player = MacroPlayer(on_error=errors.append, on_event=raw_events.append, runtime=rt)
    macro = _script_macro([{"type": "click", "x": 1, "y": 1, "button": "left"}])
    player.play(macro)
    assert join_thread(player._thread)
    assert len(errors) == 1 and "被占用" in errors[0]
    end = raw_events[-1]
    assert end.status == "failed" and end.level == "error"
    assert "被占用" in end.detail["exit_reason"]
    assert player.state.status == "failed"
    assert not player.running
    # 播放中再次 play 被忽略
    player.play(macro)
    assert join_thread(player._thread)


def test_macro_player_callbacks_raising_do_not_break_thread():
    rt = FakeRuntime()
    rt.input.fail("click", times=1)
    player = MacroPlayer(
        on_change=lambda: (_ for _ in ()).throw(RuntimeError("cb")),
        on_error=lambda m: (_ for _ in ()).throw(RuntimeError("cb")),
        on_event=lambda e: (_ for _ in ()).throw(RuntimeError("cb")),
        runtime=rt)
    macro = _script_macro([{"type": "click", "x": 1, "y": 1, "button": "left"}])
    player.play(macro)
    assert join_thread(player._thread)
    assert not player.running


def test_macro_player_pause_resume_and_toggle_pause():
    rt = FakeRuntime(blocking=True)
    events = []
    player = MacroPlayer(on_event=events.append, runtime=rt)
    macro = _script_macro([{"type": "wait", "seconds": 0.06},
                           {"type": "move", "x": 1, "y": 2}])
    player.play(macro)
    assert wait_until(lambda: bool(rt.sleeper.sleep_calls))
    player.pause()
    assert player.paused is True and player.paused_reason == "user"
    assert any(e.kind == "pause" for e in events)
    time.sleep(0.02)
    assert rt.input.calls == [] and player.running
    player.toggle_pause()  # resume
    assert join_thread(player._thread)
    assert rt.input.calls == [("move", 1, 2)]
    assert not player.paused

    # 非运行状态控制调用安全
    player.pause()
    player.resume()
    assert player.step() is False
    player.toggle_pause()  # no-op


def test_macro_player_start_paused_and_step_controls():
    rt = FakeRuntime(blocking=True)
    events = []
    player = MacroPlayer(on_event=events.append, runtime=rt)
    macro = _script_macro([{"type": "move", "x": 1, "y": 1},
                           {"type": "click", "x": 2, "y": 2, "button": "left"}])
    player.play(macro, loop=1, options=RunOptions(step_mode=True))
    assert wait_until(lambda: player.paused and player.step_count == 0)
    assert player.paused_reason == "step"
    assert rt.input.calls == []
    assert any(e.kind == "pause" and e.detail.get("reason") == "step" for e in events)
    assert player.step() is True
    assert wait_until(lambda: player.paused and player.step_count == 1)
    assert rt.input.calls == [("move", 1, 1)]
    assert any(e.kind == "step" for e in events)
    player.resume()
    assert join_thread(player._thread)
    assert rt.input.calls == [("move", 1, 1), ("click", 2, 2, "left")]
    assert events[-1].status == "finished"

    # start_paused 时以用户暂停启动
    rt2 = FakeRuntime(blocking=True)
    player2 = MacroPlayer(runtime=rt2)
    player2.play(macro, options=RunOptions(start_paused=True))
    assert wait_until(lambda: player2.paused)
    assert player2.paused_reason == "user"
    player2.toggle_pause()
    assert join_thread(player2._thread)
    assert len(rt2.input.calls) == 2


def test_macro_player_toggle_starts_or_stops():
    rt = FakeRuntime(blocking=True)
    player = MacroPlayer(runtime=rt)
    macro = _script_macro([{"type": "wait", "seconds": 0.01}])
    player.toggle(macro)
    assert player.running
    player.toggle(macro)
    assert wait_until(lambda: not player.running)
    assert join_thread(player._thread)


def test_macro_player_window_binding_activation_and_waiting():
    rt = FakeRuntime(blocking=True)
    rt.window.foreground = False
    rt.window.activate_result = False
    events = []
    player = MacroPlayer(on_event=events.append, runtime=rt)
    binding = {"hwnd": 100, "title": "记事本", "require_foreground": True}
    macro = _script_macro([{"type": "move", "x": 1, "y": 2}])
    player.play(macro, binding=binding)
    assert wait_until(lambda: player.waiting_window)
    assert rt.input.calls == []
    assert any(e.kind == "warning" and "无法自动激活" in e.summary for e in events)
    assert any(e.kind == "wait_window" for e in events)
    assert any(call[0] == "activate" for call in rt.window.calls)
    rt.window.foreground = True
    assert join_thread(player._thread)
    assert rt.input.calls == [("move", 1, 2)]
    assert any(e.kind == "window_ready" for e in events)
    assert events[-1].status == "finished"


def test_macro_player_dry_run_and_empty_macro():
    rt = FakeRuntime()
    events = []
    player = MacroPlayer(on_event=events.append, runtime=rt)
    macro = _script_macro([{"type": "move", "x": 1, "y": 2},
                           {"type": "wait", "seconds": 5}])
    player.play(macro, options=RunOptions(dry_run=True))
    assert join_thread(player._thread)
    assert rt.input.calls == [] and rt.sleeper.sleep_calls == []
    assert player.mode == "dry_run"
    assert all(e.mode == "dry_run" for e in events)
    assert events[0].detail["mode"] == "dry_run"
    assert events[-1].status == "finished"

    rt2 = FakeRuntime()
    events2 = []
    player2 = MacroPlayer(on_event=events2.append, runtime=rt2)
    empty = _script_macro([])
    player2.play(empty)
    assert join_thread(player2._thread)
    assert events2[-1].status == "finished"
    assert rt2.input.calls == []


def test_macro_player_recording_events_and_repeat_macro_callback():
    rt = FakeRuntime()
    macro = SimpleNamespace(id="rec1", name="录制宏", commands=[], events=[
        {"type": "click", "t": 0, "x": 3, "y": 4, "button": "left", "pressed": True},
        {"type": "click", "t": 1, "x": 3, "y": 4, "button": "left", "pressed": False},
    ])
    events_out = []
    player = MacroPlayer(on_event=events_out.append, runtime=rt)
    player.play(macro, loop=1)
    assert join_thread(player._thread)
    assert rt.input.calls == [("press_button", 3, 4, "left"),
                              ("release_button", 3, 4, "left")]
    assert events_out[-1].status == "finished"


def test_macro_player_run_with_empty_binding_and_find_failure():
    rt = FakeRuntime()
    player = MacroPlayer(runtime=rt)
    # 绑定窗口找不到时，不阻止无前台要求的回放
    binding = {"hwnd": 999, "title": "不存在", "dx": 1, "dy": 1,
               "require_foreground": False}
    macro = _script_macro([{"type": "move", "x": 1, "y": 1}])
    player.play(macro, binding=binding)
    assert join_thread(player._thread)
    assert rt.input.calls == [("move", 2, 2)]
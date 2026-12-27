"""执行器：命令执行、干跑、失败策略、循环/条件、断点/单步、窗口绑定与事件回放。"""

import itertools
import sys
import threading
import time

import pytest

from app import config, runner, vision
from app.commands import count_commands
from app.diagnostics import RunEvent
from app.runner import (CommandExecutionError, RunOptions, RunState,
                        RunStoppedOnError, ScriptRunner)
from app.version import APP_VERSION
from tests.helpers import (FakeRuntime, FakeSleeper, join_thread,
                           make_screen_with_patches, make_template_array,
                           wait_until, write_png)


@pytest.fixture(autouse=True)
def origin_zero(monkeypatch):
    monkeypatch.setattr(vision, "screen_origin", lambda: (0, 0))


def make_state(options=None, binding=None, macro_id="m1", run_id="run1"):
    options = options or RunOptions()
    return RunState(run_id=run_id, macro_id=macro_id, macro_name="测试脚本",
                    options=options, binding=binding)


def run_simple(commands, options=None, rt=None, binding=None, state=None):
    rt = rt or FakeRuntime()
    events = []
    errors = []
    state = state or make_state(options=options, binding=binding)
    runner_obj = ScriptRunner(rt, emit_callback=events.append,
                              on_error=errors.append)
    exit_reason = runner_obj.run_commands(commands, state, cycle=1)
    return {
        "rt": rt, "events": events, "errors": errors, "state": state,
        "runner": runner_obj, "exit_reason": exit_reason,
        "kinds": [e.kind for e in events],
    }


def _template_commands_setup(tmp_path, patches, extra_commands):
    tpl_arr = make_template_array()
    write_png(config.TEMPLATES_DIR / "tpl.png")
    screen = make_screen_with_patches([(tpl_arr, pos) for pos in patches])
    return FakeRuntime(screen=screen)


def _img_cmd(**overrides):
    cmd = {"type": "image", "image": "templates/tpl.png", "region": "",
           "threshold": 0.95, "action": "click", "button": "left",
           "offset_x": 0, "offset_y": 0, "timeout": 0.0}
    cmd.update(overrides)
    return cmd


# ------------------------------------------------------------------ 基础执行

def test_run_basic_commands_records_calls_and_redacts_text():
    commands = [
        {"type": "move", "x": 10, "y": 20},
        {"type": "click", "x": 30, "y": 40, "button": "right"},
        {"type": "scroll", "x": 50, "y": 60, "dx": 1, "dy": -2},
        {"type": "text", "text": "secret-password"},
        {"type": "key", "combo": "ctrl+s"},
        {"type": "wait", "seconds": 0.25},
    ]
    result = run_simple(commands)
    rt = result["rt"]
    assert rt.input.calls == [
        ("move", 10, 20),
        ("click", 30, 40, "right"),
        ("scroll", 50, 60, 1, -2),
        ("type_text", "secret-password"),
        ("press_combo", "ctrl+s"),
    ]
    assert rt.sleeper.sleep_calls == [(0.25, 1.0)]
    state = result["state"]
    assert state.step_count == 6
    assert state.status == "running"
    assert state.loop_stack == []
    assert result["exit_reason"] == ""
    assert result["kinds"].count("command_start") == 6
    assert result["kinds"].count("command_end") == 6
    assert all(e.status == "ok" for e in result["events"] if e.kind == "command_end")
    for ev in result["events"]:
        assert "secret-password" not in ev.summary
        assert "secret-password" not in str(ev.detail)
    assert result["errors"] == []
    assert [e.seq for e in result["events"]] == list(range(1, 13))
    assert "第 6 步" in state.progress_text()


def test_callbacks_raising_do_not_break_execution():
    rt = FakeRuntime()
    seen = []

    def bad_emit(ev):
        seen.append(ev)
        raise RuntimeError("回调坏了")

    def bad_error(message):
        raise RuntimeError("错误回调坏了")

    state = make_state()
    script_runner = ScriptRunner(rt, emit_callback=bad_emit, on_error=bad_error)
    rt.input.fail("click", times=1)
    assert script_runner.run_commands([{"type": "click", "x": 1, "y": 2,
                                        "button": "left"}], state)
    assert state.status == "failed"
    assert any(ev.kind == "error" for ev in seen)


def test_dry_run_zero_input_and_no_wait_but_still_checks_run_path(monkeypatch):
    tpl_arr = make_template_array()
    write_png(config.TEMPLATES_DIR / "tpl.png")
    rt = FakeRuntime(screen=make_screen_with_patches([(tpl_arr, (15, 12))]))

    def forbidden_popen(*a, **k):
        raise AssertionError("干跑不应启动进程")

    monkeypatch.setattr(runner.subprocess, "Popen", forbidden_popen)
    commands = [
        {"type": "move", "x": 1, "y": 2},
        {"type": "click", "x": 3, "y": 4, "button": "left"},
        {"type": "scroll", "x": 5, "y": 6, "dx": 0, "dy": -1},
        {"type": "text", "text": "abc"},
        {"type": "key", "combo": "enter"},
        {"type": "wait", "seconds": 30},
        {"type": "run", "path": sys.executable, "args": "--version"},
        _img_cmd(),
    ]
    result = run_simple(commands, options=RunOptions(dry_run=True), rt=rt)
    state = result["state"]
    assert state.status == "running", (state.exit_reason, result["errors"])
    assert rt.input.calls == []
    assert rt.sleeper.sleep_calls == []
    assert rt.screen.grabs == 1
    assert state.step_count == 8
    ends = [e for e in result["events"] if e.kind == "command_end"]
    assert len(ends) == 8 and all(e.detail.get("simulated") for e in ends)
    match = [e for e in result["events"] if e.kind == "image_match"][0]
    assert match.detail["simulated"] is True and match.detail["ref"] == "templates/tpl.png"
    assert "干跑" in state.progress_text()


def test_dry_run_missing_template_spots_problem_without_timeout_wait():
    tpl_arr = make_template_array()
    write_png(config.TEMPLATES_DIR / "tpl.png")
    rt = FakeRuntime(screen=make_screen_with_patches([], size=(60, 90)))
    result = run_simple([_img_cmd(timeout=5.0)], options=RunOptions(dry_run=True), rt=rt)
    assert result["state"].status == "failed"
    assert result["state"].exit_reason.startswith("命令「图像识别点击」执行失败")
    assert "干跑不等待超时" in result["state"].exit_reason
    assert "尝试 1 次" in result["state"].exit_reason
    assert rt.screen.grabs == 1
    assert rt.sleeper.sleep_calls == []
    assert result["errors"] and result["kinds"].count("error") == 1


# ------------------------------------------------------------------ 失败策略

def test_failure_policy_stop_reports_error_and_halts():
    rt = FakeRuntime()
    rt.input.fail("click", times=1, message="鼠标被占用")
    commands = [
        {"type": "move", "x": 1, "y": 1},
        {"type": "click", "x": 2, "y": 2, "button": "left"},
        {"type": "move", "x": 3, "y": 3},
    ]
    result = run_simple(commands, rt=rt)
    state = result["state"]
    assert state.status == "failed"
    assert "鼠标被占用" in state.exit_reason
    assert result["errors"] == [state.exit_reason]
    assert rt.input.calls == [("move", 1, 1), ("click", 2, 2, "left")]
    error = [e for e in result["events"] if e.kind == "error"][0]
    assert error.level == "error" and error.path == [1]
    assert "鼠标被占用" in error.detail["error"]
    assert error.attempt == 1
    assert result["kinds"][-1] == "error"


def test_failure_policy_continue_reports_and_runs_later_commands():
    rt = FakeRuntime()
    rt.input.fail("click", times=1, message="一次失败")
    commands = [
        {"type": "click", "x": 2, "y": 2, "button": "left"},
        {"type": "move", "x": 3, "y": 3},
    ]
    result = run_simple(commands, options=RunOptions(failure_policy="continue"), rt=rt)
    state = result["state"]
    assert state.status == "running"
    assert result["exit_reason"] == ""
    assert len(result["errors"]) == 1
    assert rt.input.calls == [("click", 2, 2, "left"), ("move", 3, 3)]
    assert result["kinds"].count("error") == 1
    assert result["kinds"].count("command_end") == 1  # 成功的 move


def test_failure_policy_retry_succeeds_after_two_retries():
    rt = FakeRuntime()
    rt.input.fail("click", times=2, message="暂时失败")
    options = RunOptions(failure_policy="retry", retry_count=2, retry_delay=0.5)
    result = run_simple([{"type": "click", "x": 2, "y": 2, "button": "left"}],
                        options=options, rt=rt)
    assert result["state"].status == "running"
    assert len(rt.input.calls) == 3
    assert rt.sleeper.sleep_calls == [(0.5, 1.0), (0.5, 1.0)]
    retries = [e for e in result["events"] if e.kind == "retry"]
    assert len(retries) == 2
    assert [e.attempt for e in retries] == [1, 2]
    assert "第 2 次重试" in retries[-1].summary
    ends = [e for e in result["events"] if e.kind == "command_end"]
    assert len(ends) == 1 and ends[0].attempt == 3 and ends[0].status == "ok"
    assert result["errors"] == []


def test_failure_policy_retry_exhausted_stops_with_error():
    rt = FakeRuntime()
    rt.input.fail("click", times=10, message="一直失败")
    options = RunOptions(failure_policy="retry", retry_count=1, retry_delay=0.25)
    result = run_simple([
        {"type": "click", "x": 2, "y": 2, "button": "left"},
        {"type": "move", "x": 9, "y": 9},
    ], options=options, rt=rt)
    state = result["state"]
    assert state.status == "failed"
    assert len(rt.input.calls) == 2  # 原始 1 次 + 重试 1 次，后面的 move 未执行
    assert rt.sleeper.sleep_calls == [(0.25, 1.0)]
    assert result["kinds"].count("retry") == 1
    error = [e for e in result["events"] if e.kind == "error"][0]
    assert error.attempt == 2
    assert len(result["errors"]) == 1


def test_retry_interrupted_by_stop_event_during_retry_delay():
    class StopDuringRetrySleeper(FakeSleeper):
        def sleep(self, seconds, stop_event=None, pause_event=None, speed=1.0):
            self.sleep_calls.append((seconds, speed))
            if stop_event is not None:
                stop_event.set()
            return False

    rt = FakeRuntime()
    rt.sleeper = StopDuringRetrySleeper()
    rt.input.fail("click", times=10)
    options = RunOptions(failure_policy="retry", retry_count=3, retry_delay=1.0)
    result = run_simple([{"type": "click", "x": 1, "y": 1, "button": "left"}],
                        options=options, rt=rt)
    assert result["state"].status == "stopped"
    assert result["state"].exit_reason == "用户停止"
    assert len(rt.input.calls) == 1
    assert result["kinds"].count("retry") == 1
    assert result["kinds"].count("error") == 0


# ------------------------------------------------------------------ 循环 / 条件 / 图像

def test_nested_loop_and_if_branches_with_image_matches():
    tpl_a = make_template_array()
    tpl_b = make_template_array(color=(30, 180, 90))
    write_png(config.TEMPLATES_DIR / "a.png")
    write_png(config.TEMPLATES_DIR / "b.png", color=(30, 180, 90))
    screen = make_screen_with_patches([(tpl_a, (10, 10)), (tpl_b, (45, 25))])
    rt = FakeRuntime(screen=screen)
    commands = [{
        "type": "loop", "times": 2, "children": [
            {"type": "click", "x": 100, "y": 100, "button": "left"},
            {"type": "if", "image": "templates/a.png", "region": "",
             "threshold": 0.95, "then": [{"type": "move", "x": 1, "y": 1}],
             "else": [{"type": "move", "x": 2, "y": 2}]},
            {"type": "if", "image": "templates/b.png", "region": "",
             "threshold": 0.95, "then": [{"type": "move", "x": 3, "y": 3}],
             "else": [{"type": "move", "x": 4, "y": 4}]},
        ],
    }]
    result = run_simple(commands, rt=rt)
    state = result["state"]
    assert state.status == "running", (state.exit_reason, result["errors"])
    assert state.loop_stack == []
    assert count_commands(commands) == 8  # 静态树含 then/else 两支
    assert state.step_count == 11         # 动态执行只走命中的分支
    assert rt.input.calls == [
        ("click", 100, 100, "left"), ("move", 1, 1), ("move", 3, 3),
        ("click", 100, 100, "left"), ("move", 1, 1), ("move", 3, 3),
    ]
    assert rt.screen.grabs == 4
    conditions = [e for e in result["events"] if e.kind == "condition"]
    assert len(conditions) == 4 and all(e.detail["result"] is True for e in conditions)
    assert any(e.path == [0, "children", 1, "then", 0] for e in result["events"])
    assert any(e.path == [0, "children", 2, "then", 0] for e in result["events"])
    assert state.progress_text().startswith("第 11 步")


def test_if_condition_false_runs_else_without_error():
    write_png(config.TEMPLATES_DIR / "tpl.png")
    rt = FakeRuntime(screen=make_screen_with_patches([], size=(60, 90)))
    commands = [{"type": "if", "image": "templates/tpl.png", "region": "",
                 "threshold": 0.99, "then": [{"type": "move", "x": 1, "y": 1}],
                 "else": [{"type": "move", "x": 2, "y": 2}]}]
    result = run_simple(commands, rt=rt)
    assert result["state"].status == "running"
    assert result["errors"] == []
    assert rt.input.calls == [("move", 2, 2)]
    cond = [e for e in result["events"] if e.kind == "condition"][0]
    assert cond.detail["result"] is False
    assert "不成立" in cond.summary


def test_image_click_offsets_region_and_move_action():
    tpl_arr = make_template_array()
    write_png(config.TEMPLATES_DIR / "tpl.png")
    screen = make_screen_with_patches([(tpl_arr, (10, 10)), (tpl_arr, (50, 30))])
    rt = FakeRuntime(screen=screen)
    commands = [
        _img_cmd(offset_x=2, offset_y=-1, button="right",
                 region="5,5,40,30"),
        _img_cmd(action="move", region="45,25,80,50"),
    ]
    result = run_simple(commands, rt=rt)
    assert result["state"].status == "running", result["errors"]
    # 第一张图：中心 (14,13)+偏移(2,-1) = (16,12)；第二张图中心 (54,33)
    assert rt.input.calls == [("click", 16, 12, "right"), ("move", 54, 33)]
    matches = [e for e in result["events"] if e.kind == "image_match"]
    assert len(matches) == 2 and all(e.detail["simulated"] is False for e in matches)


def test_image_missing_template_file_and_corrupt_template_error():
    rt = FakeRuntime()
    result = run_simple([{"type": "image", "image": "templates/nope.png",
                          "region": "", "threshold": 0.9, "action": "click",
                          "button": "left", "offset_x": 0, "offset_y": 0,
                          "timeout": 0}], rt=rt)
    assert result["state"].status == "failed"
    assert "模板文件不存在" in result["state"].exit_reason
    assert rt.input.calls == []

    config.TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
    (config.TEMPLATES_DIR / "bad.png").write_bytes(b"not-an-image")
    rt2 = FakeRuntime()
    result2 = run_simple([{"type": "image", "image": "templates/bad.png",
                           "region": "", "threshold": 0.9, "action": "click",
                           "button": "left", "offset_x": 0, "offset_y": 0,
                           "timeout": 0}], rt=rt2)
    assert result2["state"].status == "failed"
    assert "无法读取模板" in result2["state"].exit_reason


def test_if_missing_or_corrupt_template_is_error_not_false():
    write_png(config.TEMPLATES_DIR / "tpl.png")
    rt = FakeRuntime()
    commands = [{"type": "if", "image": "templates/nope.png", "region": "",
                 "threshold": 0.9, "then": [{"type": "move", "x": 1, "y": 1}],
                 "else": [{"type": "move", "x": 2, "y": 2}]}]
    result = run_simple(commands, rt=rt)
    assert result["state"].status == "failed"
    assert "模板文件不存在" in result["state"].exit_reason
    assert rt.input.calls == []
    assert result["kinds"].count("condition") == 0

    (config.TEMPLATES_DIR / "bad.png").write_bytes(b"broken")
    rt2 = FakeRuntime()
    commands[0]["image"] = "templates/bad.png"
    result2 = run_simple(commands, rt=rt2)
    assert result2["state"].status == "failed"
    assert "无法读取模板" in result2["state"].exit_reason
    assert rt2.input.calls == []


def test_image_region_smaller_than_template_and_invalid_ref_errors():
    tpl_arr = make_template_array()
    write_png(config.TEMPLATES_DIR / "tpl.png")
    rt = FakeRuntime(screen=make_screen_with_patches([(tpl_arr, (10, 10))]))
    result = run_simple([_img_cmd(region="0,0,4,4")], rt=rt)
    assert result["state"].status == "failed"
    assert "搜索区域" in result["state"].exit_reason
    assert result["state"].exit_reason.count("小于模板") == 1
    assert rt.screen.grabs == 0

    rt2 = FakeRuntime()
    result2 = run_simple([_img_cmd(image="C:/abs/tpl.png")], rt=rt2)
    assert result2["state"].status == "failed"
    assert "模板引用不能是绝对路径" in result2["state"].exit_reason


def test_image_timeout_zero_and_screen_grab_failure():
    write_png(config.TEMPLATES_DIR / "tpl.png")
    rt = FakeRuntime(screen=make_screen_with_patches([], size=(60, 90)))
    result = run_simple([_img_cmd(timeout=0.0)], rt=rt)
    assert result["state"].status == "failed"
    assert "未找到模板" in result["state"].exit_reason
    assert "尝试 1 次" in result["state"].exit_reason
    assert rt.screen.grabs == 1

    rt2 = FakeRuntime(screen=make_screen_with_patches([(make_template_array(), (5, 5))]))
    rt2.screen.fail_grab = "截屏接口异常"
    result2 = run_simple([_img_cmd()], rt=rt2)
    assert result2["state"].status == "failed"
    assert "截屏接口异常" in result2["state"].exit_reason


def test_image_timeout_deadline_breaks_loop_with_fake_clock(monkeypatch):
    write_png(config.TEMPLATES_DIR / "tpl.png")
    rt = FakeRuntime(screen=make_screen_with_patches([], size=(60, 90)))
    counter = itertools.count()
    monkeypatch.setattr(runner.time, "perf_counter", lambda: float(next(counter)))
    result = run_simple([_img_cmd(timeout=0.2)], rt=rt)
    assert result["state"].status == "failed"
    assert "未找到模板" in result["state"].exit_reason
    assert "尝试 1 次" in result["state"].exit_reason
    assert rt.screen.grabs == 1
    assert rt.sleeper.sleep_calls == []


def test_image_failure_continue_allows_following_command():
    write_png(config.TEMPLATES_DIR / "tpl.png")
    rt = FakeRuntime(screen=make_screen_with_patches([], size=(60, 90)))
    result = run_simple([_img_cmd(), {"type": "move", "x": 7, "y": 8}],
                        options=RunOptions(failure_policy="continue"), rt=rt)
    assert result["state"].status == "running"
    assert rt.input.calls == [("move", 7, 8)]
    assert len(result["errors"]) == 1 and "未找到模板" in result["errors"][0]


def test_match_template_returning_none_is_reported_as_error(monkeypatch):
    write_png(config.TEMPLATES_DIR / "tpl.png")
    rt = FakeRuntime(screen=make_screen_with_patches([], size=(60, 90)))
    monkeypatch.setattr(runner.vision, "match_template", lambda *a, **k: None)
    result = run_simple([_img_cmd()], rt=rt)
    assert result["state"].status == "failed"
    assert "无法用于匹配" in result["state"].exit_reason


# ------------------------------------------------------------------ 断点 / 单步 / 暂停 / 急停

def test_breakpoint_pauses_before_command_and_resume_continues():
    rt = FakeRuntime(blocking=True)
    options = RunOptions(breakpoints={(1,)})
    state = make_state(options=options)
    events = []
    script_runner = ScriptRunner(rt, emit_callback=events.append)
    commands = [{"type": "move", "x": 1, "y": 1},
                {"type": "move", "x": 2, "y": 2}]
    thread = threading.Thread(target=script_runner.run_commands,
                              args=(commands, state, 1))
    thread.start()
    assert wait_until(lambda: state.pause_event.is_set())
    assert rt.input.calls == [("move", 1, 1)]  # 第一条已执行，第二条前暂停
    assert state.current_path == (1,)
    assert state.paused_reason == "breakpoint"
    bp_events = [e for e in events if e.kind == "breakpoint"]
    assert len(bp_events) == 1 and bp_events[0].path == [1]
    assert bp_events[0].detail["reason"] == "breakpoint"
    time.sleep(0.01)
    assert len(rt.input.calls) == 1
    state.pause_event.clear()
    assert join_thread(thread)
    assert rt.input.calls == [("move", 1, 1), ("move", 2, 2)]
    assert state.paused_reason == ""
    assert state.step_count == 2


def test_step_mode_executes_one_command_per_step_then_finishes():
    rt = FakeRuntime(blocking=True)
    options = RunOptions(step_mode=True)
    state = make_state(options=options)
    events = []
    script_runner = ScriptRunner(rt, emit_callback=events.append)
    commands = [{"type": "move", "x": 1, "y": 1},
                {"type": "click", "x": 2, "y": 2, "button": "left"},
                {"type": "move", "x": 3, "y": 3}]
    thread = threading.Thread(target=script_runner.run_commands,
                              args=(commands, state, 1))
    thread.start()
    assert wait_until(lambda: state.pause_event.is_set())
    assert state.paused_reason == "step" and state.step_count == 0
    assert rt.input.calls == []
    assert events[0].kind == "pause" and events[0].detail["reason"] == "step"

    state.step_once = True
    state.pause_event.clear()
    assert wait_until(lambda: state.step_count == 1 and state.pause_event.is_set())
    assert state.current_path == (1,) and state.paused_reason == "step"
    assert rt.input.calls == [("move", 1, 1)]

    state.step_once = True
    state.pause_event.clear()
    assert wait_until(lambda: state.step_count == 2 and state.pause_event.is_set())
    assert rt.input.calls[-1] == ("click", 2, 2, "left")
    assert state.current_path == (2,)

    state.step_once = True
    state.pause_event.clear()
    assert join_thread(thread)
    assert state.step_count == 3
    assert rt.input.calls[-1] == ("move", 3, 3)
    assert len(events) == len(commands) * 2 + 3  # 每条 2 个事件 + 3 次暂停


def test_user_pause_flag_blocks_until_cleared_and_stop_wins_while_paused():
    rt = FakeRuntime(blocking=True)
    state = make_state()
    state.pause_event.set()
    events = []
    script_runner = ScriptRunner(rt, emit_callback=events.append)
    thread = threading.Thread(target=script_runner.run_commands,
                              args=([{"type": "move", "x": 1, "y": 1}], state, 1))
    thread.start()
    assert wait_until(lambda: state.pause_event.is_set() and state.current_path == (0,))
    time.sleep(0.02)
    assert rt.input.calls == [] and state.paused_reason == "user"
    state.pause_event.clear()
    assert join_thread(thread)
    assert rt.input.calls == [("move", 1, 1)]

    # 暂停状态下急停：不再执行该命令
    rt2 = FakeRuntime(blocking=True)
    state2 = make_state(options=RunOptions(step_mode=True))
    script_runner2 = ScriptRunner(rt2)
    thread2 = threading.Thread(target=script_runner2.run_commands,
                               args=([{"type": "move", "x": 5, "y": 5}], state2, 1))
    thread2.start()
    assert wait_until(lambda: state2.pause_event.is_set())
    state2.stop_event.set()
    state2.pause_event.clear()
    assert join_thread(thread2)
    assert rt2.input.calls == []
    assert state2.status == "stopped" and state2.exit_reason == "用户停止"


def test_stop_interrupts_long_wait_immediately():
    rt = FakeRuntime(blocking=True)
    state = make_state()
    script_runner = ScriptRunner(rt)
    commands = [{"type": "wait", "seconds": 5.0}, {"type": "move", "x": 1, "y": 1}]
    thread = threading.Thread(target=script_runner.run_commands, args=(commands, state, 1))
    started = time.monotonic()
    thread.start()
    assert wait_until(lambda: bool(rt.sleeper.sleep_calls))
    state.stop_event.set()
    assert join_thread(thread, timeout=1.0)
    assert time.monotonic() - started < 1.0
    assert state.status == "stopped" and state.exit_reason == "用户停止"
    assert rt.input.calls == []


def test_pause_during_wait_then_resume_continues():
    rt = FakeRuntime(blocking=True)
    state = make_state()
    script_runner = ScriptRunner(rt)
    commands = [{"type": "wait", "seconds": 0.05}, {"type": "move", "x": 9, "y": 9}]
    thread = threading.Thread(target=script_runner.run_commands, args=(commands, state, 1))
    thread.start()
    assert wait_until(lambda: bool(rt.sleeper.sleep_calls))
    state.pause_event.set()
    state.paused_reason = "user"
    time.sleep(0.02)
    assert thread.is_alive() and rt.input.calls == []
    state.pause_event.clear()
    state.paused_reason = ""
    assert join_thread(thread)
    assert rt.input.calls == [("move", 9, 9)]


def test_snapshot_deepcopy_in_macro_player_is_separate_in_runner_direct():
    # 执行器直接接收命令列表时按原对象执行；快照由 MacroPlayer 在 play 时完成
    rt = FakeRuntime()
    commands = [{"type": "move", "x": 1, "y": 1}]
    result = run_simple(commands, rt=rt)
    assert rt.input.calls == [("move", 1, 1)] and result["state"].step_count == 1


# ------------------------------------------------------------------ 窗口绑定

def test_window_binding_base_offset_uses_live_client_origin():
    rt = FakeRuntime()
    rt.window.origins[100] = (130, 120)
    binding = {"hwnd": 100, "title": "记事本", "base_x": 100, "base_y": 100,
               "require_foreground": False}
    result = run_simple([{"type": "click", "x": 10, "y": 20, "button": "left"}],
                        rt=rt, binding=binding)
    assert result["state"].status == "running", result["errors"]
    assert rt.input.calls == [("click", 40, 40, "left")]


def test_window_binding_re_resolves_hwnd_and_falls_back_to_dx_dy():
    rt = FakeRuntime()
    rt.window.existing = {555}
    rt.window.origins[555] = (50, 60)
    rt.window.find_default = 555
    binding = {"hwnd": 100, "title": "重新查找窗口", "base_x": 40, "base_y": 50,
               "require_foreground": False}
    result = run_simple([{"type": "move", "x": 5, "y": 6}], rt=rt, binding=binding)
    assert result["state"].status == "running", result["errors"]
    assert binding["hwnd"] == 555
    assert rt.input.calls == [("move", 15, 16)]

    rt2 = FakeRuntime()
    binding2 = {"hwnd": 100, "dx": 5, "dy": -3, "require_foreground": False}
    result2 = run_simple([{"type": "move", "x": 10, "y": 20}], rt=rt2, binding=binding2)
    assert result2["state"].status == "running"
    assert rt2.input.calls == [("move", 15, 17)]


def test_window_binding_waits_for_foreground_and_emits_events():
    rt = FakeRuntime(blocking=True)
    rt.window.foreground = False
    binding = {"hwnd": 100, "title": "记事本", "require_foreground": True}
    state = make_state(binding=binding)
    events = []
    script_runner = ScriptRunner(rt, emit_callback=events.append)
    thread = threading.Thread(target=script_runner.run_commands,
                              args=([{"type": "move", "x": 1, "y": 2}], state, 1))
    thread.start()
    assert wait_until(lambda: state.waiting_window)
    assert rt.input.calls == []
    assert any(e.kind == "wait_window" and e.level == "warning" for e in events)
    rt.window.foreground = True
    assert join_thread(thread)
    assert not state.waiting_window
    assert rt.input.calls == [("move", 1, 2)]
    assert any(e.kind == "window_ready" for e in events)


# ------------------------------------------------------------------ 启动程序

def test_resolve_run_target_and_dry_run_path_validation(tmp_path):
    rt = FakeRuntime()
    script_runner = ScriptRunner(rt)
    target, absolute, args = script_runner._resolve_run_target(
        {"type": "run", "path": '"%s"' % sys.executable, "args": "--version"})
    assert target == sys.executable and absolute
    assert args == ["--version"]

    text_file = tmp_path / "note.txt"
    text_file.write_text("x", encoding="utf-8")
    target2, absolute2, args2 = script_runner._resolve_run_target(
        {"type": "run", "path": str(text_file), "args": ""})
    assert target2 == str(text_file) and absolute2 == str(text_file.resolve())
    assert args2 == []

    with pytest.raises(CommandExecutionError, match="未选择"):
        script_runner._resolve_run_target({"type": "run", "path": "", "args": ""})
    with pytest.raises(CommandExecutionError, match="找不到"):
        script_runner._resolve_run_target(
            {"type": "run", "path": str(tmp_path / "missing.exe"), "args": ""})

    result = run_simple([{"type": "run", "path": str(text_file), "args": ""}],
                        options=RunOptions(dry_run=True), rt=rt)
    assert result["state"].status == "running"

    result2 = run_simple([{"type": "run", "path": str(tmp_path / "missing.exe"),
                           "args": ""}], options=RunOptions(dry_run=True), rt=FakeRuntime())
    assert result2["state"].status == "failed"
    assert "找不到程序或文件" in result2["state"].exit_reason


def test_run_command_uses_popen_or_startfile_fallback(tmp_path, monkeypatch):
    rt = FakeRuntime()
    state = make_state()
    script_runner = ScriptRunner(rt)
    popen_calls = []

    def fake_popen(args, cwd=None):
        popen_calls.append((args, cwd))
        return object()

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen)
    script_runner._cmd_run({"type": "run", "path": sys.executable, "args": "--version"},
                           (0,), state, 0, 0)
    assert popen_calls == [([sys.executable, "--version"], str(config.DATA_DIR.parent.parent))
                           ] or popen_calls[0][0] == [sys.executable, "--version"]

    # Popen 失败时退回 ShellExecute
    start_calls = []
    monkeypatch.setattr(runner.subprocess, "Popen",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("no popen")))
    monkeypatch.setattr(runner.os, "startfile", lambda target: start_calls.append(target),
                        raising=False)
    script_runner._cmd_run({"type": "run", "path": sys.executable, "args": ""},
                           (0,), state, 0, 0)
    assert start_calls == [sys.executable]

    # 非 exe 文件直接走 ShellExecute
    text_file = tmp_path / "doc.txt"
    text_file.write_text("x", encoding="utf-8")
    script_runner._cmd_run({"type": "run", "path": str(text_file), "args": ""},
                           (0,), state, 0, 0)
    assert start_calls[-1] == str(text_file)

    # 两条路都失败时抛出明确错误
    monkeypatch.setattr(runner.os, "startfile",
                        lambda target: (_ for _ in ()).throw(OSError("no shell")),
                        raising=False)
    with pytest.raises(CommandExecutionError, match="启动程序失败"):
        script_runner._cmd_run({"type": "run", "path": sys.executable, "args": ""},
                               (0,), state, 0, 0)


# ------------------------------------------------------------------ 录制事件回放

def test_run_events_dispatches_and_logs_loggable_events():
    rt = FakeRuntime()
    events_data = [
        {"type": "move", "t": 0, "x": 1, "y": 2},
        {"type": "click", "t": 10, "x": 3, "y": 4, "button": "left", "pressed": True},
        {"type": "click", "t": 20, "x": 5, "y": 6, "button": "left", "pressed": False},
        {"type": "scroll", "t": 30, "x": 7, "y": 8, "dx": 1, "dy": -3},
        {"type": "key", "t": 40, "key_type": "char", "char": "a", "pressed": True},
        {"type": "key", "t": 50, "key_type": "char", "char": "a", "pressed": False},
        {"type": "text", "t": 60, "text": "secret"},
    ]
    events = []
    state = make_state()
    script_runner = ScriptRunner(rt, emit_callback=events.append)
    assert script_runner.run_events(events_data, state, cycle=1) == ""
    assert rt.input.calls == [
        ("move", 1, 2), ("press_button", 3, 4, "left"),
        ("release_button", 5, 6, "left"), ("scroll", 7, 8, 1, -3),
        ("press_key", "a"), ("release_key", "a"), ("type_text", "secret"),
    ]
    assert rt.sleeper.sleep_calls == [(0.01, 1.0)] * 6
    assert state.step_count == 7
    starts = [e for e in events if e.kind == "command_start"]
    ends = [e for e in events if e.kind == "command_end"]
    assert len(starts) == 6 and len(ends) == 6
    assert all(e.status == "ok" for e in ends)
    for ev in events:
        assert "secret" not in ev.summary
    assert any("共 6 个字符" in e.summary for e in starts)
    assert any("鼠标左键按下" in e.summary for e in starts)


def test_run_events_dry_run_skips_input_and_sleep():
    rt = FakeRuntime()
    events = []
    state = make_state(options=RunOptions(dry_run=True))
    script_runner = ScriptRunner(rt, emit_callback=events.append)
    events_data = [
        {"type": "move", "t": 0, "x": 1, "y": 2},
        {"type": "click", "t": 500, "x": 3, "y": 4, "button": "left", "pressed": True},
        {"type": "text", "t": 1000, "text": "abc"},
    ]
    assert script_runner.run_events(events_data, state, cycle=1) == ""
    assert rt.input.calls == [] and rt.sleeper.sleep_calls == []
    assert state.step_count == 3
    ends = [e for e in events if e.kind == "command_end"]
    assert len(ends) == 2 and all(e.detail.get("simulated") for e in ends)


def test_run_events_failure_policy_retry_and_stop():
    rt = FakeRuntime()
    rt.input.fail("press_button", times=1, message="按下失败")
    events = []
    errors = []
    state = make_state(options=RunOptions(failure_policy="retry", retry_count=1,
                                          retry_delay=0.25))
    script_runner = ScriptRunner(rt, emit_callback=events.append, on_error=errors.append)
    data = [
        {"type": "click", "t": 0, "x": 3, "y": 4, "button": "left", "pressed": True},
        {"type": "move", "t": 10, "x": 9, "y": 9},
    ]
    assert script_runner.run_events(data, state, cycle=1) == ""
    assert state.status != "failed"
    assert [c for c in rt.input.calls if c[0] == "press_button"] == [
        ("press_button", 3, 4, "left"), ("press_button", 3, 4, "left")]
    assert any(e.kind == "retry" for e in events)
    assert rt.sleeper.sleep_calls == [(0.25, 1.0), (0.01, 1.0)]
    assert errors == []

    rt2 = FakeRuntime()
    rt2.input.fail("release_button", times=5, message="松开失败")
    errors2 = []
    events2 = []
    state2 = make_state()
    script_runner2 = ScriptRunner(rt2, emit_callback=events2.append,
                                  on_error=errors2.append)
    data2 = [
        {"type": "click", "t": 0, "x": 1, "y": 1, "button": "left", "pressed": False},
        {"type": "text", "t": 10, "text": "after"},
    ]
    exit_reason = script_runner2.run_events(data2, state2, cycle=1)
    assert state2.status == "failed"
    assert "松开失败" in exit_reason and exit_reason in errors2
    assert rt2.input.calls == [("release_button", 1, 1, "left")]
    error_ev = [e for e in events2 if e.kind == "error"][0]
    assert error_ev.level == "error"


def test_run_events_invalid_key_and_unknown_type_raise_clear_errors():
    rt = FakeRuntime()
    state = make_state()
    events = []
    script_runner = ScriptRunner(rt, emit_callback=events.append)
    exit_reason = script_runner.run_events(
        [{"type": "key", "t": 0, "key_type": "weird", "pressed": True}], state, 1)
    assert state.status == "failed"
    assert "无法还原录制按键事件" in exit_reason
    assert any(e.kind == "error" for e in events)

    state2 = make_state()
    script_runner2 = ScriptRunner(rt)
    exit_reason2 = script_runner2.run_events(
        [{"type": "unknown", "t": 0}], state2, 1)
    assert state2.status == "failed"
    assert "不支持的录制事件类型" in exit_reason2

    state3 = make_state()
    script_runner3 = ScriptRunner(rt)
    # 未知事件类型不在 log_this 中，但失败仍会上报；未知按键事件同样走错误策略
    assert "不支持的录制事件类型" in script_runner3.run_events(
        [{"type": "unknown", "t": 0}], state3, 1)


def test_run_events_step_mode_is_not_applied_but_stop_works():
    rt = FakeRuntime()
    state = make_state(options=RunOptions(step_mode=True))
    script_runner = ScriptRunner(rt)
    data = [{"type": "move", "t": 0, "x": 1, "y": 1},
            {"type": "move", "t": 1, "x": 2, "y": 2}]
    assert script_runner.run_events(data, state, cycle=1) == ""
    assert rt.input.calls == [("move", 1, 1), ("move", 2, 2)]
    assert state.paused_reason == ""

    rt2 = FakeRuntime()
    state2 = make_state()
    state2.stop_event.set()
    script_runner2 = ScriptRunner(rt2)
    script_runner2.run_events([{"type": "move", "t": 0, "x": 1, "y": 1}], state2, 1)
    assert rt2.input.calls == []
    assert state2.status == "stopped"


def test_build_run_start_detail_and_progress_text():
    rt = FakeRuntime()
    state = make_state(options=RunOptions(dry_run=True, failure_policy="retry",
                                          retry_count=3, retry_delay=0.2,
                                          breakpoints={(0,), (1, 0)}),
                       binding={"title": "记事本"})
    state.total_commands = 4
    state.loop_stack = [{"total": 3, "current": 2, "infinite": False},
                        {"total": 0, "current": 5, "infinite": True}]
    state.current_summary = "移动到 (1, 2)"
    script_runner = ScriptRunner(rt)
    detail = script_runner.build_run_start_detail(state, "记事本")
    assert detail["app_version"] == APP_VERSION
    assert detail["macro_name"] == "测试脚本" and detail["mode"] == "dry_run"
    assert detail["binding"] == "记事本" and detail["total_commands"] == 4
    assert detail["options"]["failure_policy"] == "retry"
    assert detail["options"]["breakpoint_count"] == 2
    state.step_count = 3
    progress = state.progress_text()
    assert "干跑" in progress and "第 3 步" in progress
    assert "循环 2/3" in progress and "移动到 (1, 2)" in progress

    state.loop_stack = [{"total": 0, "current": 4, "infinite": True}]
    assert "无限循环第 4 轮" in state.progress_text()
    state.options = RunOptions()
    state.step_count = 0
    state.current_summary = ""
    state.loop_stack = []
    assert state.progress_text() == ""
    assert state.dry_run is False


def test_run_options_clamps_and_sanitizes():
    options = RunOptions(failure_policy="weird", retry_count=99, retry_delay=-5,
                         breakpoints=[[0, "children"], (1,)])
    assert options.failure_policy == "stop"
    assert options.retry_count == 10 and options.retry_delay == 0.0
    assert options.breakpoints == {(0, "children"), (1,)}
    assert options.mode == "run"
    assert RunOptions(dry_run=True).mode == "dry_run"
    assert RunOptions(retry_count=-3).retry_count == 0


def test_run_commands_sets_state_status_stopped_when_stop_before_start():
    rt = FakeRuntime()
    state = make_state()
    state.stop_event.set()
    script_runner = ScriptRunner(rt)
    assert script_runner.run_commands([{"type": "move", "x": 1, "y": 1}], state, 1) == "用户停止"
    assert state.status == "stopped"
    assert rt.input.calls == []


def test_loop_infinite_can_be_stopped():
    rt = FakeRuntime(blocking=True)
    state = make_state()
    script_runner = ScriptRunner(rt)
    commands = [{"type": "loop", "times": 0, "children": [
        {"type": "wait", "seconds": 0.005}]}]
    thread = threading.Thread(target=script_runner.run_commands, args=(commands, state, 1))
    thread.start()
    assert wait_until(lambda: bool(rt.sleeper.sleep_calls))
    time.sleep(0.01)
    state.stop_event.set()
    assert join_thread(thread)
    assert state.status == "stopped"
    assert state.loop_stack == []
    assert rt.sleeper.sleep_calls
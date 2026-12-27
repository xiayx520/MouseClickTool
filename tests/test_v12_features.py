"""v1.2.0 变量、控制流、子脚本、剪贴板、进程与调试集成测试。"""

import os
import sys
import threading
import types

import pytest

from app import command_registry, commands, expressions, runner
from app.engine import MacroPlayer
from app.models import Macro
from app.runner import CommandExecutionError, RunOptions, RunState, ScriptRunner
from tests.helpers import FakeRuntime, join_thread, wait_until


def make_state(macro_id="root", macro_name="根脚本", options=None,
               params=None, root_args=None, run_id="run1"):
    return RunState(
        run_id=run_id, macro_id=macro_id, macro_name=macro_name,
        options=options or RunOptions(), macro_params=list(params or []),
        root_args=dict(root_args or {}))


def run_script(cmds, runtime=None, options=None, scripts=None,
               params=None, root_args=None, macro_id="root",
               macro_name="根脚本"):
    rt = runtime or FakeRuntime()
    events = []
    errors = []
    script_runner = ScriptRunner(rt, emit_callback=events.append,
                                 on_error=errors.append)
    if scripts is not None:
        script_runner.set_scripts(scripts)
    state = make_state(macro_id, macro_name, options, params, root_args)
    result = script_runner.run_commands(cmds, state)
    scope = state.var_scopes[0] if state.var_scopes else None
    return types.SimpleNamespace(
        runtime=rt, runner=script_runner, state=state, events=events,
        errors=errors, result=result, scope=scope,
        values=scope.values if scope else {},
        kinds=[e.kind for e in events])


def test_variables_templates_loop_builtins_and_field_types():
    cmds = [
        {"type": "set", "name": "n", "expression": "0"},
        {"type": "loop", "times": 3, "children": [
            {"type": "set", "name": "n", "expression": "n + 1"},
            {"type": "set", "name": "info",
             "expression": "script_name + ':' + str(loop_iteration) + ':' + str(call_depth)"},
            {"type": "text", "text": "第${n}次-${info}"},
            {"type": "wait", "seconds": "${n * 0.1}"},
            {"type": "move", "x": "${n * 10}", "y": "100"},
            {"type": "set", "name": "run_tag", "expression": "run_id"},
        ]},
    ]
    out = run_script(cmds)
    assert out.state.status == "running" and out.result == "", out.errors
    assert out.values["n"] == 3
    assert out.values["run_tag"] == "run1"
    assert out.values["info"] == "根脚本:3:0"
    assert out.runtime.input.calls == [
        ("type_text", "第1次-根脚本:1:0"),
        ("move", 10, 100),
        ("type_text", "第2次-根脚本:2:0"),
        ("move", 20, 100),
        ("type_text", "第3次-根脚本:3:0"),
        ("move", 30, 100),
    ]
    secs = [s for s, _ in out.runtime.sleeper.sleep_calls]
    assert secs == pytest.approx([0.1, 0.2, 0.3])
    assert all(factor == 1.0 for _, factor in out.runtime.sleeper.sleep_calls)


def test_if_expr_branches_and_boolean_coercion():
    cmds = [
        {"type": "set", "name": "flag", "expression": "True"},
        {"type": "if_expr", "condition": "flag", "then": [
            {"type": "text", "text": "yes"}], "else": [{"type": "text", "text": "no"}]},
        {"type": "if_expr", "condition": "1 > 2", "then": [
            {"type": "text", "text": "bad"}], "else": [{"type": "text", "text": "else"}]},
        {"type": "set", "name": "b", "expression": "1"},
        {"type": "wait", "seconds": "${b}"},
    ]
    out = run_script(cmds)
    assert out.result == "" and out.state.status == "running"
    assert out.runtime.input.calls == [("type_text", "yes"), ("type_text", "else")]
    assert out.values["b"] == 1
    assert any(e.kind == "condition" and e.detail["result"] is True for e in out.events)


def test_while_break_continue_result_and_limits():
    cmds = [
        {"type": "set", "name": "i", "expression": "0"},
        {"type": "set", "name": "total", "expression": "0"},
        {"type": "while", "condition": "i < 10", "max_iterations": 100, "children": [
            {"type": "set", "name": "i", "expression": "i + 1"},
            {"type": "if_expr", "condition": "i == 2", "then": [
                {"type": "continue"}], "else": []},
            {"type": "if_expr", "condition": "i == 5", "then": [
                {"type": "break"}], "else": []},
            {"type": "set", "name": "total", "expression": "total + i"},
        ]},
    ]
    out = run_script(cmds)
    assert out.state.status == "running" and out.result == ""
    assert out.values["i"] == 5 and out.values["total"] == 8
    loop_ends = [e for e in out.events
                 if e.kind == "command_end" and e.command_type in ("break", "continue")]
    assert len(loop_ends) == 2  # i=2 continue，i=5 break
    # 循环命令自身只计一次步数，内部命令正常累计
    assert any(e.detail.get("control") == "BreakLoop" for e in out.events)
    assert any(e.detail.get("control") == "ContinueLoop" for e in out.events)

    # 单条 command 的 max_iterations 限制
    limited = [{"type": "set", "name": "x", "expression": "0"},
               {"type": "while", "condition": "True", "max_iterations": 3, "children": [
                   {"type": "set", "name": "x", "expression": "x + 1"}]}]
    out2 = run_script(limited)
    assert out2.state.status == "failed"
    assert "最大迭代次数（3）" in out2.state.exit_reason
    assert any("While 循环" in msg for msg in out2.errors)

    # 全局设置 max_while_iterations 上限更低时以更小值为准
    out3 = run_script(limited, options=RunOptions(max_while_iterations=2))
    assert out3.state.status == "failed"
    assert "最大迭代次数（2）" in out3.state.exit_reason


def test_max_steps_guard_stops_runaway_loop():
    cmds = [{"type": "while", "condition": "True", "max_iterations": 1000, "children": [
        {"type": "wait", "seconds": 0.0},
    ]}]
    out = run_script(cmds, options=RunOptions(max_steps=100))
    assert out.state.status == "failed"
    assert "最大步数限制" in out.state.exit_reason
    assert out.state.step_count == 101
    assert any(e.kind == "error" and "最大步数" in e.summary for e in out.events)


def test_break_and_continue_outside_loop_static_and_runtime():
    errors, _ = command_registry.validate_command_tree(
        [{"type": "break"}, {"type": "continue"}])
    assert len(errors) == 2 and all("只能在循环内使用" in e for e in errors)
    ok_errors, _ = command_registry.validate_command_tree(
        [{"type": "loop", "times": 1, "children": [{"type": "break"}]},
         {"type": "while", "condition": "False", "max_iterations": 1, "children": [{"type": "continue"}]}])
    assert ok_errors == []
    # 直接调用 handler / 运行跳过树校验时仍执行运行时保护
    out = run_script([{"type": "break"}])
    assert out.state.status == "failed" and "只能在循环内使用" in out.state.exit_reason


def test_top_level_return_stops_engine_loop_and_expression_error():
    rt = FakeRuntime()
    raw_events = []
    player = MacroPlayer(on_event=raw_events.append, runtime=rt)
    macro = Macro(id="m1", name="返回测试", created="", duration=0,
                  commands=[{"type": "move", "x": 1, "y": 2},
                            {"type": "return", "value": "1 + 2"},
                            {"type": "move", "x": 5, "y": 6}])
    player.play(macro, loop=5)
    assert join_thread(player._thread)
    assert rt.input.calls == [("move", 1, 2)]
    assert player.state.returned is True and player.state.return_value == 3
    assert player.state.status == "finished"
    assert raw_events[-1].detail["status"] == "finished"
    starts = [e for e in raw_events if e.kind == "command_start"]
    assert len(starts) == 2
    # 顶层 return 表达式错误不改变正常失败路径
    bad = run_script([{"type": "return", "value": "1 / 0"}])
    assert bad.state.status == "failed" and "除数为零" in bad.state.exit_reason


def test_call_subscript_args_return_scope_isolation_and_events():
    child = {"id": "child", "name": "子脚本", "kind": "script",
             "params": [
                 {"name": "n", "type": "int", "required": True, "default": None},
                 {"name": "label", "type": "str", "default": "默认", "required": False},
             ],
             "commands": [
                 {"type": "set", "name": "local", "expression": "n * 2"},
                 {"type": "if_expr", "condition": "local > 4", "then": [
                     {"type": "set", "name": "local", "expression": "local + 1"}],
                  "else": []},
                 {"type": "set", "name": "tag", "expression": "label"},
                 {"type": "return", "value": "local"},
                 {"type": "set", "name": "unreachable", "expression": "1"},
             ]}
    root_cmds = [
        {"type": "set", "name": "a", "expression": "base"},
        {"type": "call", "script_id": "child", "args": {"n": "a"}, "result_var": "r1"},
        {"type": "text", "text": "结果${r1}"},
        {"type": "call", "script_id": "child",
         "args": {"n": "1", "label": "'小'"}, "result_var": "r2"},
        {"type": "text", "text": "${r2}"},
    ]
    root = {"id": "root", "name": "根脚本", "kind": "script", "commands": root_cmds}
    out = run_script(root_cmds, scripts=[root, child], params=[
        {"name": "base", "type": "int", "default": 3, "required": False},
    ])
    assert out.state.status == "running" and out.result == "", out.errors
    assert out.values["r1"] == 7 and out.values["r2"] == 2
    assert "local" not in out.values and "tag" not in out.values
    assert out.runtime.input.calls == [("type_text", "结果7"), ("type_text", "2")]
    assert len(out.state.call_stack) == 1 and out.state.call_stack[0]["script_id"] == "root"
    assert out.state.current_script_id == "root"
    call_events = [e for e in out.events if e.kind == "call"]
    assert len(call_events) == 2
    assert call_events[0].detail["script_id"] == "child"
    assert call_events[0].detail["call_depth"] == 1
    child_starts = [e for e in out.events
                    if e.kind == "command_start" and e.detail.get("script_id") == "child"]
    assert len(child_starts) == 9  # 首次 5 条（进入 then），第二次 4 条（走 else）
    assert all(e.detail["call_stack"] == ["root", "child"] for e in child_starts)
    assert any(e.kind == "call_return" and e.detail["has_value"] for e in out.events)

    # 子脚本无法读取调用者的局部变量
    leaky = {"id": "leaky", "name": "越界", "kind": "script", "commands": [
        {"type": "text", "text": "${a}"}], "params": []}
    root2 = [{"type": "set", "name": "a", "expression": "1"},
             {"type": "call", "script_id": "leaky", "args": {}}]
    out2 = run_script(root2, scripts=[{"id": "root", "name": "根脚本", "commands": root2},
                                      leaky])
    assert out2.state.status == "failed"
    assert "未定义变量：a" in out2.state.exit_reason

    # 必填参数缺失、未知参数、参数表达式错误
    root3 = [{"type": "call", "script_id": "child", "args": {}}]
    out3 = run_script(root3, scripts=[child])
    assert out3.state.status == "failed" and "缺少必填参数" in out3.state.exit_reason
    root4 = [{"type": "call", "script_id": "child", "args": {"n": "1", "bad": "2"}}]
    out4 = run_script(root4, scripts=[child])
    assert out4.state.status == "failed" and "未知参数" in out4.state.exit_reason
    root5 = [{"type": "call", "script_id": "child", "args": {"n": "1 / 0"}}]
    out5 = run_script(root5, scripts=[child])
    assert out5.state.status == "failed" and "参数「n」" in out5.state.exit_reason
    root6 = [{"type": "call", "script_id": "missing", "args": {}}]
    out6 = run_script(root6, scripts=[])
    assert out6.state.status == "failed" and "找不到子脚本" in out6.state.exit_reason


def test_call_depth_cycle_and_child_break_guard():
    root_self = {"id": "root", "name": "根脚本", "kind": "script",
                 "commands": [{"type": "call", "script_id": "root", "args": {}}]}
    out = run_script(root_self["commands"], scripts=[root_self])
    assert out.state.status == "failed" and "循环调用" in out.state.exit_reason

    child1 = {"id": "c1", "name": "一", "kind": "script",
              "commands": [{"type": "call", "script_id": "c2", "args": {}}]}
    child2 = {"id": "c2", "name": "二", "kind": "script",
              "commands": [{"type": "text", "text": "deep"}]}
    root_deep = {"id": "root", "name": "根脚本", "kind": "script",
                 "commands": [{"type": "call", "script_id": "c1", "args": {}}]}
    ok = run_script(root_deep["commands"], scripts=[root_deep, child1, child2],
                    options=RunOptions(max_call_depth=2))
    assert ok.state.status == "running" and ok.runtime.input.calls == [("type_text", "deep")]
    too_deep = run_script(root_deep["commands"], scripts=[root_deep, child1, child2],
                          options=RunOptions(max_call_depth=1))
    assert too_deep.state.status == "failed" and "调用深度超过上限（1）" in too_deep.state.exit_reason

    breaker = {"id": "breaker", "name": "跳出", "kind": "script",
               "commands": [{"type": "break"}]}
    root_loop = {"id": "root", "name": "根脚本", "kind": "script",
                 "commands": [
                     {"type": "set", "name": "count", "expression": "0"},
                     {"type": "loop", "times": 2, "children": [
                         {"type": "call", "script_id": "breaker", "args": {}},
                     ]},
                     {"type": "set", "name": "after", "expression": "1"},
                 ]}
    out_break = run_script(root_loop["commands"], scripts=[root_loop, breaker])
    assert out_break.state.status == "failed"
    assert "只能在循环内使用" in out_break.state.exit_reason
    assert "after" not in out_break.values


def test_child_breakpoints_and_pause_metadata():
    child = {"id": "child", "name": "子脚本", "kind": "script", "commands": [
        {"type": "move", "x": 1, "y": 1},
        {"type": "move", "x": 2, "y": 2},
    ]}
    root_cmds = [{"type": "call", "script_id": "child", "args": {}}]
    root = {"id": "root", "name": "根脚本", "kind": "script", "commands": root_cmds}
    rt = FakeRuntime(blocking=True)
    events = []
    script_runner = ScriptRunner(rt, emit_callback=events.append)
    script_runner.set_scripts([root, child])
    options = RunOptions(breakpoints={(1,)}, script_breakpoints={"child": {(1,)}})
    state = make_state("root", "根脚本", options)
    thread = threading.Thread(target=script_runner.run_commands, args=(root_cmds, state))
    thread.start()
    assert wait_until(lambda: state.pause_event.is_set())
    assert state.paused_reason == "breakpoint"
    assert state.current_script_id == "child"
    assert [f["script_id"] for f in state.call_stack] == ["root", "child"]
    assert state.current_path == (1,)
    assert state.step_count == 2
    state.pause_event.clear()
    assert join_thread(thread)
    assert state.status == "running"
    assert rt.input.calls == [("move", 1, 1), ("move", 2, 2)]
    bp_event = next(e for e in events if e.kind == "breakpoint")
    assert bp_event.detail["script_id"] == "child"
    assert bp_event.detail["call_stack"] == ["root", "child"]


def test_dry_run_computes_without_side_effects():
    child = {"id": "child", "name": "子脚本", "kind": "script", "commands": [
        {"type": "set", "name": "local", "expression": "5"},
        {"type": "return", "value": "local"},
    ]}
    cmds = [
        {"type": "set", "name": "x", "expression": "2"},
        {"type": "clipboard_set", "text": "${x}"},
        {"type": "clipboard_get", "var": "clip"},
        {"type": "run", "path": sys.executable, "args": "--version",
         "wait": True, "timeout": 3, "output_var": "out"},
        {"type": "call", "script_id": "child", "args": {}, "result_var": "ret"},
        {"type": "text", "text": "${clip}:${out}:${ret}"},
        {"type": "wait", "seconds": 2},
    ]
    root = {"id": "root", "name": "根脚本", "commands": cmds}
    out = run_script(cmds, scripts=[root, child], options=RunOptions(dry_run=True))
    assert out.state.status == "running"
    assert out.values["clip"] == "" and out.values["out"] == "" and out.values["ret"] == 5
    assert out.runtime.clipboard.sets == [] and out.runtime.clipboard.text == ""
    assert out.runtime.clipboard.gets == 0
    assert out.runtime.process.calls == []
    assert out.runtime.input.calls == []
    assert out.runtime.sleeper.sleep_calls == []
    side_effect_ends = [e for e in out.events if e.kind == "command_end"
                        and e.status == "ok"
                        and e.command_type in ("clipboard_set", "clipboard_get",
                                               "run", "text", "wait")]
    assert {e.command_type for e in side_effect_ends} == {
        "clipboard_set", "clipboard_get", "run", "text", "wait"}
    assert all(e.detail.get("simulated") is True for e in side_effect_ends)


def test_clipboard_commands_success_and_failures():
    out = run_script([
        {"type": "clipboard_set", "text": "你好${1 + 1}"},
        {"type": "clipboard_get", "var": "c"},
        {"type": "text", "text": "${c}"},
    ])
    assert out.state.status == "running"
    assert out.runtime.clipboard.sets == ["你好2"]
    assert out.values["c"] == "你好2"
    assert out.runtime.input.calls == [("type_text", "你好2")]

    rt = FakeRuntime()
    rt.clipboard.fail_set = "写入被拒绝"
    out2 = run_script([{"type": "clipboard_set", "text": "x"}], rt)
    assert out2.state.status == "failed" and "写入剪贴板失败" in out2.state.exit_reason
    rt2 = FakeRuntime()
    rt2.clipboard.fail_get = "读取被拒绝"
    out3 = run_script([{"type": "clipboard_get", "var": "c"}], rt2)
    assert out3.state.status == "failed" and "读取剪贴板失败" in out3.state.exit_reason


def test_run_wait_output_truncation_and_errors(tmp_path, monkeypatch):
    out = run_script([
        {"type": "run", "path": sys.executable, "args": "--version",
         "wait": False, "timeout": 5, "fail_on_nonzero": False,
         "output_var": "out"},
        {"type": "text", "text": "值:${out}"},
    ])
    assert out.state.status == "running", out.errors
    assert out.runtime.process.calls and out.runtime.process.calls[0]["wait"] is True
    # FakeProcess 默认 stdout 为空
    assert out.values["out"] == ""
    assert any(e.kind == "process_exit" and e.detail["returncode"] == 0 for e in out.events)

    rt = FakeRuntime()
    rt.process.result = {"stdout": "hello", "returncode": 0}
    out2 = run_script([
        {"type": "run", "path": sys.executable, "args": "",
         "wait": True, "timeout": 5, "output_var": "o"},
        {"type": "text", "text": "${o}"},
    ], rt)
    assert out2.state.status == "running" and out2.values["o"] == "hello"
    assert rt.input.calls == [("type_text", "hello")]

    rt_trunc = FakeRuntime()
    rt_trunc.process.result = {"stdout": "abc", "returncode": 0, "truncated": True}
    out3 = run_script([{"type": "run", "path": sys.executable, "args": "",
                        "wait": True, "output_var": "o"}], rt_trunc)
    assert out3.state.status == "running" and out3.values["o"] == "abc"
    assert any(e.kind == "warning" and e.detail.get("truncated") for e in out3.events)

    rt_fail = FakeRuntime()
    rt_fail.process.result = {"returncode": 2, "stdout": "bad"}
    out4 = run_script([{"type": "run", "path": sys.executable, "args": "",
                        "wait": True, "fail_on_nonzero": True}], rt_fail)
    assert out4.state.status == "failed" and "退出码非 0：2" in out4.state.exit_reason

    rt_timeout = FakeRuntime()
    rt_timeout.process.result = {"timed_out": True}
    out5 = run_script([{"type": "run", "path": sys.executable, "args": "",
                        "wait": True, "timeout": 0.5}], rt_timeout)
    assert out5.state.status == "failed" and "超时" in out5.state.exit_reason
    assert rt_timeout.process.calls[0]["timeout"] == 0.5

    rt_stop = FakeRuntime()
    rt_stop.process.result = {"stopped": True}
    out6 = run_script([{"type": "run", "path": sys.executable, "args": "",
                        "wait": True, "output_var": "o"}], rt_stop)
    assert out6.state.status == "running" and "o" not in out6.values

    file_path = tmp_path / "doc.txt"
    file_path.write_text("x", encoding="utf-8")
    out7 = run_script([{"type": "run", "path": str(file_path), "args": "",
                        "wait": True}])
    assert out7.state.status == "failed" and "仅可等待可执行程序" in out7.state.exit_reason
    out8 = run_script([{"type": "run", "path": str(file_path), "args": "",
                        "wait": True}], options=RunOptions(dry_run=True))
    assert out8.state.status == "failed" and "仅可等待可执行程序" in out8.state.exit_reason

    # OSError 时回退到 detached 启动（保留旧行为）
    rt_err = FakeRuntime()
    rt_err.process.error = OSError("launch failed")
    popen_calls = []

    class FakeProc:
        pid = 9

    def fake_popen(args, cwd=None, **kwargs):
        popen_calls.append((args, cwd))
        return FakeProc()

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen)
    out9 = run_script([{"type": "run", "path": sys.executable, "args": "",
                        "wait": True}], rt_err)
    assert out9.state.status == "running" and len(popen_calls) == 1

    # path 与 args 等标量字段都支持模板渲染
    popen_calls.clear()
    run_script([
        {"type": "set", "name": "exe", "expression": repr(sys.executable)},
        {"type": "set", "name": "arg", "expression": "'--version'"},
        {"type": "run", "path": "${exe}", "args": "${arg}"},
    ])
    assert popen_calls
    assert popen_calls[0][0][0] == sys.executable
    assert popen_calls[0][0][-1] == "--version"


def test_script_parameters_for_root_and_sensitive_display():
    params = [
        {"name": "n", "type": "int", "required": True},
        {"name": "secret", "type": "str", "default": "pw", "sensitive": True},
    ]
    out = run_script([
        {"type": "text", "text": "${n}"},
        {"type": "set", "name": "joined", "expression": "str(n) + secret"},
    ], params=params, root_args={"n": 4})
    assert out.state.status == "running", out.errors
    assert out.scope.display_value("secret") == "***"
    assert out.scope.display_value("n") == 4
    assert out.runtime.input.calls == [("type_text", "4")]
    assert out.values["joined"] == "4pw"

    missing = run_script([{"type": "text", "text": "x"}], params=params)
    assert missing.state.status == "failed" and "缺少必填参数" in missing.state.exit_reason
    assert missing.errors and "缺少必填参数" in missing.errors[0]


def test_runtime_field_resolution_errors_and_options_normalization():
    out = run_script([
        {"type": "set", "name": "ratio", "expression": "1.5"},
        {"type": "move", "x": "${ratio}", "y": 0},
    ])
    assert out.state.status == "failed" and "字段 x 解析失败" in out.state.exit_reason

    out2 = run_script([
        {"type": "set", "name": "btn", "expression": "'bad'"},
        {"type": "click", "x": 1, "y": 1, "button": "${btn}"},
    ])
    assert out2.state.status == "failed" and "鼠标键取值无效" in out2.state.exit_reason

    out3 = run_script([
        {"type": "set", "name": "n", "expression": "'bad'"},
    ], params=[{"name": "n", "type": "int", "default": 0}])
    assert out3.state.status == "failed" and "变量赋值失败" in out3.state.exit_reason

    opts = RunOptions(script_breakpoints={"a": [[0], (1, "children", 0)]},
                      max_steps=1, max_call_depth=0, max_while_iterations=0,
                      process_output_limit=1, breakpoints=[[0, "then"]])
    assert opts.script_breakpoints == {"a": {(0,), (1, "children", 0)}}
    assert opts.breakpoints == {(0, "then")}
    assert opts.max_steps == 100 and opts.max_call_depth == 1
    assert opts.max_while_iterations == 1 and opts.process_output_limit == 1024
    log = opts.to_log_dict()
    assert log["script_breakpoint_count"] == 2
    assert log["breakpoint_count"] == 1
    assert log["max_steps"] == 100 and log["max_call_depth"] == 1


def test_commands_describe_and_log_summary_for_v12_commands():
    assert commands.new_command("while")["children"] == []
    assert commands.new_command("if_expr")["else"] == []
    call = commands.new_command("call")
    assert call["args"] == {} and call["script_id"] == "" and call["result_var"] == ""
    run_cmd = commands.new_command("run")
    assert run_cmd["wait"] is False and run_cmd["timeout"] == 30.0
    assert run_cmd["fail_on_nonzero"] is False and run_cmd["output_var"] == ""
    assert "设置变量 x" in command_registry.describe(
        {"type": "set", "name": "x", "expression": "1 + 2"})
    assert "值已脱敏" in command_registry.log_summary(
        {"type": "set", "name": "x", "expression": "1 + 2"})
    assert "脱敏" in command_registry.log_summary(
        {"type": "clipboard_set", "text": "secret"})
    assert "脱敏" in command_registry.log_summary(
        {"type": "return", "value": "secret"})
    assert "调用子脚本" in command_registry.describe(
        {"type": "call", "script_id": "c1", "args": {"a": "1"}})
    assert "调用子脚本" in command_registry.log_summary(
        {"type": "call", "script_id": "c1", "args": {"a": "1"}})
    assert "当" in command_registry.describe(
        {"type": "while", "condition": "x < 3", "children": [{}]})
    assert "如果" in command_registry.describe({"type": "if_expr", "condition": "x"})
    assert "跳出" in command_registry.describe({"type": "break"})
    assert "下一次" in command_registry.describe({"type": "continue"})
    assert "返回空值" in command_registry.describe({"type": "return", "value": ""})
    assert "返回" in command_registry.describe({"type": "return", "value": "x"})
    assert "读取剪贴板" in command_registry.describe(
        {"type": "clipboard_get", "var": "c"})
    assert "等待退出" in command_registry.describe(
        {"type": "run", "path": "a.exe", "args": "", "wait": True,
         "output_var": "o"})
    assert "等待退出" in command_registry.log_summary(
        {"type": "run", "path": "a.exe", "args": "x", "wait": True,
         "output_var": "o"})
    # 容器分支遍历包含 while / if_expr
    tree = [{"type": "while", "condition": "True", "max_iterations": 2,
             "children": [{"type": "if_expr", "condition": "True",
                           "then": [{"type": "break"}], "else": []}]}]
    labels = [label for label, _path in commands.container_branches(tree)]
    assert any("当循环" in label for label in labels)
    assert any("表达式条件" in label and "成立时" in label for label in labels)


def test_expression_placeholder_validation_in_command_registry():
    errors, _ = command_registry.validate_command(
        {"type": "move", "x": "${1 +}", "y": "${}"})
    assert any("字段 x" in e for e in errors) and any("字段 y" in e for e in errors)
    errors2, _ = command_registry.validate_command(
        {"type": "set", "name": "x", "expression": "1 / 0"})
    assert errors2 == []  # 语法合法，运行时才报错
    errors3, _ = command_registry.validate_command(
        {"type": "set", "name": "if", "expression": "1"})
    assert errors3 and "保留字" in errors3[0]
    errors4, _ = command_registry.validate_command(
        {"type": "call", "script_id": "x", "args": {"bad": 1, "if": "1", "n": "1 +"},
         "result_var": "if"})
    assert errors4 and any("bad" in e for e in errors4)
    assert any("保留字" in e for e in errors4)
    errors5, _ = command_registry.validate_command(
        {"type": "while", "condition": "", "max_iterations": 0}, runtime=True)
    assert errors5 and any("表达式不能为空" in e for e in errors5)
    assert any("不能小于 1" in e for e in errors5)
    errors6, _ = command_registry.validate_command(
        {"type": "run", "path": "", "args": "", "wait": "yes",
         "timeout": -1, "fail_on_nonzero": 1, "output_var": "if"})
    assert len(errors6) >= 4
    errors7, _ = command_registry.validate_command(
        {"type": "run", "path": "x.exe", "args": "", "wait": "${flag}",
         "timeout": "${t}", "output_var": "${var}"})
    assert len(errors7) == 1 and "变量名非法" in errors7[0]  # wait/timeout 允许表达式，output_var 必须是变量名
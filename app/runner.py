"""脚本与录制事件执行器：调试控制、干跑、失败策略、变量、控制流和子脚本调用。"""

import copy
import logging
import os
import shlex
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field

from . import command_registry, expressions, template_store, vision
from .diagnostics import RunEvent
from .input_keys import key_from_event
from .version import APP_VERSION

LOGGER = logging.getLogger(__name__)


class CommandExecutionError(Exception):
    """命令执行失败的统一异常类型。"""


class RunStoppedOnError(Exception):
    """失败策略为 stop 时，用于中断整次运行。"""


class _ControlSignal(Exception):
    """控制流信号：不参与失败重试，也不记录为命令错误。"""


class BreakLoop(_ControlSignal):
    pass


class ContinueLoop(_ControlSignal):
    pass


class ReturnSignal(_ControlSignal):
    def __init__(self, value=None):
        super().__init__("return")
        self.value = value


@dataclass
class RunOptions:
    dry_run: bool = False
    step_mode: bool = False
    start_paused: bool = False
    failure_policy: str = "stop"      # stop / continue / retry
    retry_count: int = 0
    retry_delay: float = 0.0
    breakpoints: set = field(default_factory=set)
    # v1.2.0：子脚本断点（script_id -> 相对路径集合）与运行保护上限
    script_breakpoints: dict = field(default_factory=dict)
    max_steps: int = 100000
    max_call_depth: int = 8
    max_while_iterations: int = 10000
    process_output_limit: int = 65536

    def __post_init__(self):
        self.breakpoints = set(tuple(p) for p in (self.breakpoints or ()))
        if self.failure_policy not in ("stop", "continue", "retry"):
            self.failure_policy = "stop"
        self.retry_count = max(0, min(10, int(self.retry_count or 0)))
        self.retry_delay = max(0.0, float(self.retry_delay or 0.0))
        normalized = {}
        for script_id, paths in (self.script_breakpoints or {}).items():
            normalized[str(script_id)] = set(tuple(p) for p in (paths or ()))
        self.script_breakpoints = normalized
        self.max_steps = max(100, int(100000 if self.max_steps is None else self.max_steps))
        self.max_call_depth = max(1, int(8 if self.max_call_depth is None else self.max_call_depth))
        self.max_while_iterations = max(
            1, int(10000 if self.max_while_iterations is None else self.max_while_iterations))
        self.process_output_limit = max(
            1024, int(65536 if self.process_output_limit is None else self.process_output_limit))

    @property
    def mode(self):
        return "dry_run" if self.dry_run else "run"

    def to_log_dict(self):
        return {
            "dry_run": self.dry_run,
            "step_mode": self.step_mode,
            "failure_policy": self.failure_policy,
            "retry_count": self.retry_count,
            "retry_delay": self.retry_delay,
            "breakpoint_count": len(self.breakpoints),
            "script_breakpoint_count": sum(
                len(v) for v in self.script_breakpoints.values()),
            "max_steps": self.max_steps,
            "max_call_depth": self.max_call_depth,
            "max_while_iterations": self.max_while_iterations,
            "process_output_limit": self.process_output_limit,
        }


@dataclass
class RunState:
    run_id: str
    macro_id: str
    macro_name: str
    options: RunOptions
    binding: dict = None
    stop_event: threading.Event = field(default_factory=threading.Event)
    pause_event: threading.Event = field(default_factory=threading.Event)
    speed: float = 1.0
    current_path: tuple = ()
    current_summary: str = ""
    current_type: str = ""
    step_count: int = 0
    total_commands: int = 0
    cycle: int = 0
    loop_stack: list = field(default_factory=list)
    paused_reason: str = ""
    waiting_window: bool = False
    step_once: bool = False
    exit_reason: str = ""
    status: str = "running"
    # v1.2.0：顶层参数、调用栈、变量帧与返回值
    macro_params: list = field(default_factory=list)
    root_args: dict = field(default_factory=dict)
    call_stack: list = field(default_factory=list)
    var_scopes: list = field(default_factory=list)
    current_script_id: str = ""
    current_script_name: str = ""
    returned: bool = False
    return_value: object = None

    @property
    def dry_run(self):
        return self.options.dry_run

    @property
    def paused(self):
        return self.pause_event.is_set()

    def call_depth(self):
        return max(0, len(self.call_stack) - 1)

    def progress_text(self):
        parts = []
        if self.options.dry_run:
            parts.append("干跑")
        if self.step_count:
            parts.append("第 %d 步" % self.step_count)
        if self.call_stack and len(self.call_stack) > 1:
            parts.append("调用深度 %d" % (len(self.call_stack) - 1))
        if self.loop_stack:
            record = None
            for item in reversed(self.loop_stack):
                if item.get("total"):
                    record = item
                    break
            if record:
                parts.append("循环 %d/%d" % (record.get("current", 0),
                                             record.get("total", 0)))
            elif self.loop_stack[-1].get("infinite"):
                parts.append("无限循环第 %d 轮" % self.loop_stack[-1].get("current", 0))
        if self.current_summary:
            parts.append(self.current_summary)
        return " · ".join(parts)


class ScriptRunner:
    """在后台线程中执行命令树或录制事件，所有副作用都经 runtime 注入。"""

    def __init__(self, runtime, emit_callback=None, on_error=None):
        self.runtime = runtime
        self.input = runtime.input
        self.screen = runtime.screen
        self.window = runtime.window
        self.sleeper = runtime.sleeper
        self.emit_callback = emit_callback
        self.on_error = on_error
        self.state = None
        self._seq = 0
        self._seq_lock = threading.Lock()
        self._scripts = {}

    # ------------------------------------------------------------ 脚本快照
    def set_scripts(self, scripts):
        """保存全部脚本的深拷贝快照，供 call 命令按 id 查找。"""
        result = {}
        for item in scripts or []:
            if hasattr(item, "to_dict"):
                data = item.to_dict()
            elif isinstance(item, dict):
                data = item
            else:
                continue
            script_id = str(data.get("id", "") or "")
            if not script_id:
                continue
            result[script_id] = {
                "id": script_id,
                "name": str(data.get("name", "") or ""),
                "commands": copy.deepcopy(data.get("commands", []) or []),
                "params": copy.deepcopy(data.get("params", []) or []),
            }
        self._scripts = result
        return result

    def register_script(self, script):
        """增量登记单个脚本（直接调用 runner 的测试/兼容入口）。"""
        self.set_scripts(list(self._scripts.values()) + [script])

    # ------------------------------------------------------------ 事件
    def attach(self, state):
        """绑定本次 RunState；同一轮运行跨循环复用序号，新一轮从 1 开始。"""
        if self.state is not state:
            with self._seq_lock:
                self._seq = 0
        self.state = state

    def _emit(self, kind, level="info", summary="", status="",
              path=None, command_type="", elapsed_ms=0, attempt=1,
              detail=None):
        state = self.state
        if state is None:
            return None
        with self._seq_lock:
            self._seq += 1
            seq = self._seq
        extra = dict(detail or {})
        extra.setdefault("script_id", state.current_script_id or state.macro_id)
        extra.setdefault("call_depth", state.call_depth())
        extra.setdefault("call_stack",
                         [frame.get("script_id", "") for frame in state.call_stack])
        ev = RunEvent(
            kind=kind, run_id=state.run_id, seq=seq,
            ts=time.time(), level=level,
            macro_id=state.macro_id, macro_name=state.macro_name,
            mode=state.options.mode,
            cycle=state.cycle,
            path=list(state.current_path if path is None else path),
            command_type=command_type or state.current_type,
            summary=summary, status=status, elapsed_ms=int(elapsed_ms),
            attempt=attempt, detail=extra,
        )
        self._deliver(ev)
        return ev

    def emit_control(self, kind, summary="", detail=None, level="info"):
        """供主线程记录暂停/继续等控制事件。"""
        state = self.state
        if state is None:
            return None
        return self._emit(kind, level=level, summary=summary, detail=detail)

    def _deliver(self, ev):
        if not self.emit_callback:
            return
        try:
            self.emit_callback(ev)
        except Exception:
            LOGGER.exception("运行事件回调失败")

    def _report_error(self, message):
        if self.on_error:
            try:
                self.on_error(message)
            except Exception:
                LOGGER.exception("错误回调失败")

    # ------------------------------------------------------------ 变量作用域
    def _env_for(self, scope, state):
        record = state.loop_stack[-1] if state.loop_stack else None
        iteration = int(record.get("current", 0) or 0) if record else 0
        return scope.env({"loop_iteration": iteration})

    def _current_scope(self, state):
        if not state.var_scopes:
            scope = expressions.VariableScope(
                state.macro_id, state.macro_name, 0)
            scope.builtins["run_id"] = state.run_id
            scope.init_params(state.macro_params, state.root_args or {})
            state.var_scopes.append(scope)
        return state.var_scopes[-1]

    def _current_loop_depth(self, state):
        base = state.call_stack[-1].get("loop_base", 0) if state.call_stack else 0
        return max(0, len(state.loop_stack) - base)

    def _new_scope(self, state, script_id, script_name, params, args, depth):
        scope = expressions.VariableScope(script_id, script_name, depth)
        scope.builtins["run_id"] = state.run_id
        scope.init_params(params, args)
        return scope

    def _eval_expr(self, expression, state, where="表达式"):
        scope = self._current_scope(state)
        try:
            return expressions.evaluate(str(expression), self._env_for(scope, state))
        except expressions.ExpressionError as exc:
            raise CommandExecutionError("%s错误：%s" % (where, exc))

    # ------------------------------------------------------------ 入口
    def run_commands(self, commands, state, cycle=1):
        self.attach(state)
        state.cycle = cycle
        state.returned = False
        state.return_value = None
        state.var_scopes = []
        state.call_stack = [{
            "script_id": state.macro_id,
            "script_name": state.macro_name,
            "call_path": [],
            "loop_base": 0,
        }]
        state.current_script_id = state.macro_id
        state.current_script_name = state.macro_name
        try:
            self._current_scope(state)
        except expressions.ExpressionError as exc:
            message = "脚本参数初始化失败：%s" % exc
            state.status = "failed"
            state.exit_reason = message
            self._report_error(message)
            return message
        try:
            self._exec_block(commands, (), state)
        except ReturnSignal as sig:
            # 顶层 return：正常结束本次运行（含外层循环）
            state.returned = True
            state.return_value = sig.value
            state.exit_reason = ""
            if state.stop_event.is_set():
                state.status = "stopped"
                state.exit_reason = "用户停止"
            return state.exit_reason
        except RunStoppedOnError as exc:
            state.status = "failed"
            state.exit_reason = str(exc)
            return state.exit_reason
        finally:
            if state.call_stack:
                state.current_script_id = state.macro_id
                state.current_script_name = state.macro_name
        if state.stop_event.is_set():
            state.status = "stopped"
            state.exit_reason = "用户停止"
        return state.exit_reason

    def run_events(self, events, state, cycle=1):
        self.attach(state)
        state.cycle = cycle
        prev_t = 0.0
        try:
            for index, ev in enumerate(events):
                if state.stop_event.is_set():
                    break
                delay = (float(ev.get("t", 0)) - prev_t) / 1000.0
                prev_t = float(ev.get("t", 0))
                if not state.dry_run and delay > 0:
                    if not self._sleep(delay, state):
                        break
                if not self._wait_ready(state):
                    break
                self._run_event_with_policy(ev, index, state)
        except RunStoppedOnError as exc:
            state.status = "failed"
            state.exit_reason = str(exc)
            return state.exit_reason
        if state.stop_event.is_set():
            state.status = "stopped"
            state.exit_reason = "用户停止"
        return state.exit_reason

    # ------------------------------------------------------------ 调试等待
    def _wait_paused(self, state):
        while state.pause_event.is_set():
            if state.stop_event.is_set():
                return False
            self.sleeper.tick(0.02)
        return not state.stop_event.is_set()

    def _breakpoints_for(self, state):
        if state.call_stack:
            script_id = state.call_stack[-1].get("script_id", "")
        else:
            script_id = state.macro_id
        if script_id and script_id != state.macro_id:
            return state.options.script_breakpoints.get(script_id, set())
        return state.options.breakpoints

    def _before_command(self, path, cmd, state):
        if state.stop_event.is_set():
            return False
        options = state.options
        reason = ""
        if tuple(path) in self._breakpoints_for(state):
            reason = "breakpoint"
        elif options.step_mode and not state.step_once:
            reason = "step"
        if reason:
            state.paused_reason = reason
            state.pause_event.set()
            self._emit(
                "breakpoint" if reason == "breakpoint" else "pause",
                summary="命中断点，已暂停" if reason == "breakpoint" else "单步暂停",
                detail={"reason": reason, "path": list(path)},
                path=path, command_type=cmd.get("type", ""))
        if state.pause_event.is_set():
            if not state.paused_reason:
                state.paused_reason = "user"
            if not self._wait_paused(state):
                return False
        state.step_once = False
        state.paused_reason = ""
        return not state.stop_event.is_set()

    def _wait_ready(self, state):
        """等待暂停解除与目标窗口前台条件；返回 False 表示停止。"""
        if state.stop_event.is_set():
            return False
        if state.pause_event.is_set():
            if not state.paused_reason:
                state.paused_reason = "user"
            if not self._wait_paused(state):
                return False
            # 如果在命令执行途中被暂停再单步，单次令牌不跨过下一个命令边界
            state.step_once = False
            state.paused_reason = ""
        binding = state.binding
        if not binding or not binding.get("require_foreground") or state.dry_run:
            return True
        while True:
            if state.stop_event.is_set():
                return False
            if state.pause_event.is_set():
                if not self._wait_paused(state):
                    return False
            hwnd = self._resolve_hwnd(binding)
            if hwnd and self.window.is_foreground(hwnd):
                if state.waiting_window:
                    state.waiting_window = False
                    self._emit("window_ready", summary="目标窗口已激活",
                               detail={"title": binding.get("title", "")})
                return True
            if not state.waiting_window:
                state.waiting_window = True
                self._emit("wait_window", level="warning",
                           summary="等待目标窗口激活…",
                           detail={"title": binding.get("title", "")})
            self.sleeper.tick(0.05)

    def _resolve_hwnd(self, binding):
        hwnd = binding.get("hwnd")
        if hwnd and self.window.is_window(hwnd):
            return hwnd
        hwnd = self.window.find(binding.get("title", ""))
        binding["hwnd"] = hwnd
        return hwnd

    def _current_offset(self, state):
        binding = state.binding
        if not binding:
            return 0, 0
        if "base_x" in binding and "base_y" in binding:
            hwnd = self._resolve_hwnd(binding)
            origin = self.window.client_origin(hwnd) if hwnd else None
            if origin is not None:
                return (int(origin[0]) - int(binding["base_x"]),
                        int(origin[1]) - int(binding["base_y"]))
        return int(binding.get("dx", 0)), int(binding.get("dy", 0))

    def _sleep(self, seconds, state):
        if state.dry_run:
            return True
        try:
            return self.sleeper.sleep(seconds, state.stop_event,
                                      state.pause_event, state.speed)
        except Exception:
            LOGGER.exception("等待发生异常")
            return False

    # ------------------------------------------------------------ 命令树
    def _exec_block(self, items, base_path, state):
        if not isinstance(items, list):
            raise CommandExecutionError("命令分支不是列表")
        for index, cmd in enumerate(items):
            if state.stop_event.is_set():
                return "stopped"
            path = tuple(base_path) + (index,)
            state.current_path = path
            state.current_type = cmd.get("type", "") if isinstance(cmd, dict) else ""
            summary = command_registry.log_summary(cmd) if isinstance(cmd, dict) else "无效命令"
            state.current_summary = summary
            if not self._before_command(path, cmd, state):
                return "stopped"
            status = self._execute_with_policy(cmd, path, state)
            if status == "stopped":
                return "stopped"
        return "done"

    def _execute_with_policy(self, cmd, path, state):
        options = state.options
        state.step_count += 1
        step_no = state.step_count
        summary = command_registry.log_summary(cmd) if isinstance(cmd, dict) else "无效命令"
        cmd_type = cmd.get("type", "") if isinstance(cmd, dict) else ""
        if state.step_count > options.max_steps:
            message = "命令「%s」执行失败：超过最大步数限制（%d 步）" % (
                command_registry.type_label(cmd_type), options.max_steps)
            self._emit("error", level="error", path=path, command_type=cmd_type,
                       summary="超过最大步数限制", status="error",
                       detail={"step": step_no, "error": message,
                               "path": list(path)})
            self._report_error(message)
            state.exit_reason = message
            raise RunStoppedOnError(message)
        self._emit("command_start", summary=summary, path=path,
                   command_type=cmd_type,
                   detail={"step": step_no, "path": list(path)})
        started = time.perf_counter()
        attempts = 1 + options.retry_count if options.failure_policy == "retry" else 1
        for attempt in range(1, attempts + 1):
            if state.stop_event.is_set():
                self._emit("command_end", status="stopped", path=path,
                           command_type=cmd_type, summary=summary,
                           elapsed_ms=(time.perf_counter() - started) * 1000,
                           attempt=attempt, detail={"step": step_no})
                return "stopped"
            try:
                self._dispatch_command(cmd, path, state)
                if state.stop_event.is_set():
                    self._emit("command_end", status="stopped", path=path,
                               command_type=cmd_type, summary=summary,
                               elapsed_ms=(time.perf_counter() - started) * 1000,
                               attempt=attempt, detail={"step": step_no})
                    return "stopped"
                detail = {"step": step_no}
                if state.dry_run:
                    detail["simulated"] = True
                self._emit("command_end", status="ok", path=path,
                           command_type=cmd_type, summary=summary,
                           elapsed_ms=(time.perf_counter() - started) * 1000,
                           attempt=attempt, detail=detail)
                return "ok"
            except _ControlSignal as sig:
                detail = {"step": step_no, "control": type(sig).__name__}
                if isinstance(sig, ReturnSignal):
                    detail["has_value"] = sig.value is not None
                self._emit("command_end", status="ok", path=path,
                           command_type=cmd_type, summary=summary,
                           elapsed_ms=(time.perf_counter() - started) * 1000,
                           attempt=attempt, detail=detail)
                raise
            except RunStoppedOnError:
                raise
            except Exception as exc:
                if state.stop_event.is_set():
                    return "stopped"
                message = "命令「%s」执行失败：%s" % (
                    command_registry.type_label(cmd_type), exc)
                if attempt < attempts:
                    self._emit("retry", level="warning", path=path,
                               command_type=cmd_type,
                               summary="「%s」失败，准备第 %d 次重试" % (
                                   command_registry.type_label(cmd_type), attempt),
                               attempt=attempt,
                               detail={"step": step_no, "error": message})
                    if not self._sleep(options.retry_delay, state):
                        return "stopped"
                    if not self._wait_ready(state):
                        return "stopped"
                    continue
                self._emit("error", level="error", path=path,
                           command_type=cmd_type,
                           summary="命令「%s」执行失败" % command_registry.type_label(cmd_type),
                           status="error", elapsed_ms=(time.perf_counter() - started) * 1000,
                           attempt=attempt,
                           detail={"step": step_no, "error": message,
                                   "path": list(path)})
                self._report_error(message)
                if options.failure_policy == "continue":
                    return "continue"
                state.exit_reason = message
                raise RunStoppedOnError(message)
        return "stopped"

    def _resolve_command_fields(self, cmd, state):
        """对所有非 RAW 标量字段做 ${...} 模板解析并按字段类型转值。"""
        cmd_type = cmd.get("type")
        spec = command_registry.get_spec(cmd_type) or {}
        resolved = dict(cmd)
        scope = self._current_scope(state)
        env = self._env_for(scope, state)
        for field in spec.get("fields", []):
            key = field["key"]
            if key in command_registry.RAW_FIELD_KEYS:
                continue
            value = cmd.get(key, field.get("default"))
            if isinstance(value, str) and "${" in value:
                try:
                    resolved[key] = expressions.resolve_field(
                        value, field.get("kind", "str"), env, key)
                except expressions.ExpressionError as exc:
                    raise CommandExecutionError("字段 %s 解析失败：%s" % (key, exc))
        return resolved

    def _dispatch_command(self, cmd, path, state):
        if not isinstance(cmd, dict):
            raise CommandExecutionError("命令必须是对象")
        resolved = self._resolve_command_fields(cmd, state)
        command_registry.validate_runtime(
            resolved, loop_depth=self._current_loop_depth(state))
        if not self._wait_ready(state):
            return
        cmd_type = resolved.get("type")
        handler_name = command_registry.handler_for(cmd_type)
        handler = getattr(self, handler_name, None) if handler_name else None
        if handler is None:
            raise CommandExecutionError("未实现的命令类型：%s" % cmd_type)
        ox, oy = self._current_offset(state)
        handler(resolved, path, state, ox, oy)

    # ------------------------------------------------------------ 各命令处理
    def _cmd_move(self, cmd, path, state, ox, oy):
        x = int(cmd.get("x", 0)) + ox
        y = int(cmd.get("y", 0)) + oy
        if state.dry_run:
            return
        self.input.move(x, y)

    def _cmd_click(self, cmd, path, state, ox, oy):
        x = int(cmd.get("x", 0)) + ox
        y = int(cmd.get("y", 0)) + oy
        if state.dry_run:
            return
        self.input.click(x, y, cmd.get("button", "left"))

    def _cmd_scroll(self, cmd, path, state, ox, oy):
        x = int(cmd.get("x", 0)) + ox
        y = int(cmd.get("y", 0)) + oy
        if state.dry_run:
            return
        self.input.scroll(x, y, int(cmd.get("dx", 0)), int(cmd.get("dy", 0)))

    def _cmd_text(self, cmd, path, state, ox, oy):
        if state.dry_run:
            return
        self.input.type_text(str(cmd.get("text", "")))

    def _cmd_key(self, cmd, path, state, ox, oy):
        if state.dry_run:
            return
        self.input.press_combo(str(cmd.get("combo", "")))

    def _cmd_wait(self, cmd, path, state, ox, oy):
        seconds = max(0.0, float(cmd.get("seconds", 0)))
        if state.dry_run:
            return
        if not self._sleep(seconds, state):
            return

    # ------------------------------------------------------------ 变量 / 控制流
    def _cmd_set(self, cmd, path, state, ox, oy):
        name = str(cmd.get("name", ""))
        value = self._eval_expr(cmd.get("expression", ""), state, "变量表达式")
        try:
            self._current_scope(state).assign(name, value)
        except expressions.ExpressionError as exc:
            raise CommandExecutionError("变量赋值失败：%s" % exc)

    def _cmd_while(self, cmd, path, state, ox, oy):
        children = cmd.get("children", [])
        if not isinstance(children, list):
            raise CommandExecutionError("循环体不是列表")
        configured = int(cmd.get("max_iterations", state.options.max_while_iterations))
        limit = min(configured, state.options.max_while_iterations)
        record = {"total": 0, "current": 0, "infinite": True, "kind": "while"}
        state.loop_stack.append(record)
        try:
            while True:
                if state.stop_event.is_set():
                    return
                condition = self._eval_expr(cmd.get("condition", ""), state, "while 条件")
                if not bool(condition):
                    break
                if record["current"] >= limit:
                    raise CommandExecutionError(
                        "While 循环超过最大迭代次数（%d）" % limit)
                record["current"] += 1
                try:
                    self._exec_block(children, tuple(path) + ("children",), state)
                except ContinueLoop:
                    continue
                except BreakLoop:
                    break
                if state.stop_event.is_set():
                    return
        finally:
            state.loop_stack.pop()

    def _cmd_break(self, cmd, path, state, ox, oy):
        if self._current_loop_depth(state) <= 0:
            raise CommandExecutionError("break 只能在循环内使用")
        raise BreakLoop()

    def _cmd_continue(self, cmd, path, state, ox, oy):
        if self._current_loop_depth(state) <= 0:
            raise CommandExecutionError("continue 只能在循环内使用")
        raise ContinueLoop()

    def _cmd_if_expr(self, cmd, path, state, ox, oy):
        value = self._eval_expr(cmd.get("condition", ""), state, "条件表达式")
        exists = bool(value)
        self._emit("condition", summary="表达式条件：%s" % ("成立" if exists else "不成立"),
                   path=path, command_type="if_expr",
                   detail={"result": exists, "expression": cmd.get("condition", "")})
        branch = "then" if exists else "else"
        if state.stop_event.is_set():
            return
        self._exec_block(cmd.get(branch, []), tuple(path) + (branch,), state)

    def _cmd_return(self, cmd, path, state, ox, oy):
        expression = str(cmd.get("value", "") or "").strip()
        value = None
        if expression:
            value = self._eval_expr(expression, state, "返回值表达式")
        raise ReturnSignal(value)

    def _cmd_call(self, cmd, path, state, ox, oy):
        script_id = str(cmd.get("script_id", "") or "").strip()
        if not script_id:
            raise CommandExecutionError("尚未选择要调用的子脚本")
        script = self._scripts.get(script_id)
        if script is None:
            raise CommandExecutionError("找不到子脚本：%s" % script_id)
        if len(state.call_stack) > state.options.max_call_depth:
            raise CommandExecutionError(
                "子脚本调用深度超过上限（%d）" % state.options.max_call_depth)
        active_ids = [frame.get("script_id") for frame in state.call_stack]
        if script_id in active_ids:
            raise CommandExecutionError(
                "检测到子脚本循环调用：%s" % script.get("name", script_id))
        caller_scope = self._current_scope(state)
        env = self._env_for(caller_scope, state)
        args_raw = cmd.get("args", {})
        if not isinstance(args_raw, dict):
            raise CommandExecutionError("字段 args 必须是参数名到表达式的映射")
        resolved_args = {}
        for arg_name, expression in args_raw.items():
            try:
                resolved_args[arg_name] = expressions.evaluate(str(expression), env)
            except expressions.ExpressionError as exc:
                raise CommandExecutionError("参数「%s」表达式错误：%s" % (arg_name, exc))
        new_depth = len(state.call_stack)
        try:
            child_scope = self._new_scope(
                state, script_id, script.get("name", ""),
                script.get("params", []), resolved_args, new_depth)
        except expressions.ExpressionError as exc:
            raise CommandExecutionError("子脚本参数错误：%s" % exc)
        frame = {
            "script_id": script_id,
            "script_name": script.get("name", ""),
            "call_path": list(path),
            "loop_base": len(state.loop_stack),
        }
        state.call_stack.append(frame)
        state.var_scopes.append(child_scope)
        state.current_script_id = script_id
        state.current_script_name = script.get("name", "")
        self._emit("call", summary="调用子脚本「%s」" % script.get("name", script_id),
                   path=path, command_type="call",
                   detail={"script_id": script_id, "script_name": script.get("name", ""),
                           "call_depth": new_depth})
        result = None
        try:
            try:
                self._exec_block(script.get("commands", []), (), state)
            except ReturnSignal as sig:
                result = sig.value
                self._emit("call_return", summary="子脚本「%s」返回" % script.get("name", script_id),
                           path=path, command_type="call",
                           detail={"script_id": script_id,
                                   "has_value": result is not None})
        finally:
            state.var_scopes.pop()
            state.call_stack.pop()
            parent_scope = self._current_scope(state)
            state.current_script_id = parent_scope.script_id
            state.current_script_name = parent_scope.script_name
            state.current_path = tuple(path)
            state.current_type = "call"
        result_var = str(cmd.get("result_var", "") or "").strip()
        if result_var:
            try:
                parent_scope.assign(result_var, result)
            except expressions.ExpressionError as exc:
                raise CommandExecutionError("返回值赋值失败：%s" % exc)

    # ------------------------------------------------------------ 剪贴板
    def _cmd_clipboard_set(self, cmd, path, state, ox, oy):
        if state.dry_run:
            return
        text = str(cmd.get("text", ""))
        try:
            self.runtime.clipboard.set_text(text)
        except Exception as exc:
            raise CommandExecutionError("写入剪贴板失败：%s" % exc)

    def _cmd_clipboard_get(self, cmd, path, state, ox, oy):
        var = str(cmd.get("var", ""))
        if state.dry_run:
            value = ""
        else:
            try:
                value = self.runtime.clipboard.get_text()
            except Exception as exc:
                raise CommandExecutionError("读取剪贴板失败：%s" % exc)
            if value is None:
                value = ""
        try:
            self._current_scope(state).assign(var, str(value))
        except expressions.ExpressionError as exc:
            raise CommandExecutionError("剪贴板变量赋值失败：%s" % exc)

    # ------------------------------------------------------------ 启动程序
    def _cmd_run(self, cmd, path, state, ox, oy):
        target, absolute, args = self._resolve_run_target(cmd)
        wait_requested = bool(cmd.get("wait", False))
        output_var = str(cmd.get("output_var", "") or "").strip()
        fail_nonzero = bool(cmd.get("fail_on_nonzero", False))
        effective_wait = wait_requested or bool(output_var) or fail_nonzero
        if state.dry_run:
            if effective_wait and not self._is_waitable_target(target):
                raise CommandExecutionError("仅可等待可执行程序（.exe/.com/.bat/.cmd）退出")
            if output_var:
                try:
                    self._current_scope(state).assign(output_var, "")
                except expressions.ExpressionError as exc:
                    raise CommandExecutionError("输出变量赋值失败：%s" % exc)
            return
        if not effective_wait:
            self._launch_detached(target, absolute, args)
            return
        if not self._is_waitable_target(target):
            raise CommandExecutionError("仅可等待可执行程序（.exe/.com/.bat/.cmd）退出")
        cwd = os.path.dirname(absolute) if absolute else None
        timeout = max(0.01, float(cmd.get("timeout", 30.0) or 30.0))
        output_limit = state.options.process_output_limit
        try:
            result = self.runtime.process.run(
                target, args, cwd=cwd, wait=True, timeout=timeout,
                stop_event=state.stop_event, output_limit=output_limit)
        except OSError as exc:
            try:
                self._launch_detached(target, absolute, args)
            except OSError:
                raise CommandExecutionError("启动程序失败：%s" % exc)
            return
        if result.get("stopped"):
            return
        if result.get("timed_out"):
            raise CommandExecutionError("等待程序退出超时（%.1f 秒），已终止进程" % timeout)
        returncode = result.get("returncode")
        stdout = str(result.get("stdout", "") or "")
        if output_var:
            try:
                self._current_scope(state).assign(output_var, stdout)
            except expressions.ExpressionError as exc:
                raise CommandExecutionError("输出变量赋值失败：%s" % exc)
        if result.get("truncated"):
            self._emit("warning", level="warning",
                       summary="程序输出超过上限（%d 字符），已截断" % output_limit,
                       path=path, command_type="run",
                       detail={"truncated": True, "limit": output_limit})
        self._emit("process_exit", summary="程序已退出（退出码 %s）" % returncode,
                   path=path, command_type="run",
                   detail={"returncode": returncode,
                           "truncated": bool(result.get("truncated"))})
        if fail_nonzero and returncode not in (0, None):
            raise CommandExecutionError("程序退出码非 0：%s" % returncode)

    @staticmethod
    def _is_waitable_target(target):
        ext = os.path.splitext(str(target))[1].lower()
        return ext in (".exe", ".com", ".bat", ".cmd")

    def _launch_detached(self, target, absolute, args):
        ext = os.path.splitext(target)[1].lower()
        if ext == ".lnk" or ext not in (".exe", ".com", ".bat", ".cmd"):
            self._startfile(target)
            return
        cwd = os.path.dirname(absolute) if absolute else None
        try:
            subprocess.Popen([target] + args, cwd=cwd)
        except OSError as exc:
            try:
                self._startfile(target)
            except OSError:
                raise CommandExecutionError("启动程序失败：%s" % exc)

    def _resolve_run_target(self, cmd):
        path_value = str(cmd.get("path", "")).strip()
        if not path_value:
            raise CommandExecutionError("未选择要启动的程序")
        if len(path_value) >= 2 and path_value[0] == path_value[-1] and path_value[0] in "\"'":
            path_value = path_value[1:-1].strip()
        path_value = os.path.expandvars(os.path.expanduser(path_value))
        args_text = str(cmd.get("args", "") or "").strip()
        try:
            arg_list = shlex.split(args_text, posix=False) if args_text else []
        except ValueError:
            arg_list = [args_text] if args_text else []
        arg_list = [a[1:-1] if len(a) >= 2 and a[0] == a[-1] == '"' else a
                    for a in arg_list]
        resolved = path_value
        if not os.path.isabs(resolved) and not os.path.exists(resolved):
            found = shutil.which(resolved)
            if found:
                resolved = found
        if not os.path.exists(resolved):
            raise CommandExecutionError("找不到程序或文件：%s" % path_value)
        absolute = os.path.abspath(resolved) if os.path.isabs(resolved) else None
        return resolved, absolute, arg_list

    def _startfile(self, target):
        try:
            startfile = getattr(os, "startfile", None)
            if startfile is None:
                raise OSError("当前系统不支持 ShellExecute")
            startfile(target)
        except OSError as exc:
            raise CommandExecutionError("启动程序失败：%s" % exc)

    def _load_template_for(self, cmd):
        ref = str(cmd.get("image", "") or "").strip()
        if not ref:
            raise CommandExecutionError("未选择模板截图")
        try:
            path = template_store.resolve_template_ref(ref)
        except template_store.TemplateError as exc:
            raise CommandExecutionError("模板引用非法：%s" % exc)
        if not path.is_file():
            raise CommandExecutionError("模板文件不存在：%s" % ref)
        try:
            template = self.screen.load_template(path)
        except Exception as exc:
            raise CommandExecutionError("无法读取模板「%s」：%s" % (ref, exc))
        if template is None or getattr(template, "size", 0) == 0:
            raise CommandExecutionError("模板图片无效：%s" % ref)
        return ref, template

    def _parse_region_for(self, cmd, template):
        try:
            region = command_registry.parse_region_text(cmd.get("region", ""))
        except ValueError as exc:
            raise CommandExecutionError(str(exc))
        if region is not None:
            th, tw = template.shape[:2]
            rw, rh = region[2] - region[0], region[3] - region[1]
            if rw < tw or rh < th:
                raise CommandExecutionError(
                    "搜索区域(%d×%d)小于模板(%d×%d)，请扩大搜索区域或清除区域"
                    % (rw, rh, tw, th))
        return region

    def _match_template(self, cmd, template, state):
        region = self._parse_region_for(cmd, template)
        threshold = float(cmd.get("threshold", 0.9))
        hit = vision.match_template(
            self.screen.grab(), template, threshold=None, region=region)
        if hit is None:
            raise CommandExecutionError("模板无法用于匹配（尺寸异常或画面无有效特征）")
        return hit, threshold, region

    def _cmd_image(self, cmd, path, state, ox, oy):
        ref, template = self._load_template_for(cmd)
        region = self._parse_region_for(cmd, template)
        threshold = float(cmd.get("threshold", 0.9))
        timeout = max(0.0, float(cmd.get("timeout", 0.0) or 0.0))
        deadline = time.perf_counter() + timeout
        best_score = None
        attempts = 0
        match = None
        while True:
            if state.stop_event.is_set():
                return
            if not self._wait_ready(state):
                return
            screen = self.screen.grab()
            hit = vision.match_template(
                screen, template, threshold=None, region=region)
            attempts += 1
            if hit is None:
                raise CommandExecutionError(
                    "模板无法用于匹配（尺寸异常或画面无有效特征）")
            if best_score is None or hit[2] > best_score:
                best_score = hit[2]
            if hit[2] >= threshold:
                match = hit
                break
            if state.dry_run or timeout <= 0 or time.perf_counter() >= deadline:
                break
            if not self._sleep(0.3, state):
                return
        if match is None:
            raise CommandExecutionError(
                "未找到模板「%s」（最佳相似度 %.3f，阈值 %.2f，尝试 %d 次%s）"
                % (ref, best_score if best_score is not None else 0.0,
                   threshold, attempts, "，干跑不等待超时" if state.dry_run else ""))
        x, y, score = match
        h, w = template.shape[:2]
        cx = x + w // 2 + int(cmd.get("offset_x", 0))
        cy = y + h // 2 + int(cmd.get("offset_y", 0))
        self._emit("image_match", summary="图像命中「%s」（相似度 %.3f）" % (ref, score),
                   path=path, command_type="image",
                   detail={"ref": ref, "score": score, "attempts": attempts,
                           "x": x, "y": y, "center_x": cx, "center_y": cy,
                           "simulated": state.dry_run})
        if state.dry_run:
            return
        if cmd.get("action", "click") == "click":
            self.input.click(cx, cy, cmd.get("button", "left"))
        else:
            self.input.move(cx, cy)

    def _cmd_if(self, cmd, path, state, ox, oy):
        ref, template = self._load_template_for(cmd)
        hit, threshold, _region = self._match_template(cmd, template, state)
        exists = hit[2] >= threshold
        self._emit("condition", summary="条件判断「%s」：%s（相似度 %.3f）" % (
            ref, "成立" if exists else "不成立", hit[2]),
            path=path, command_type="if",
            detail={"ref": ref, "score": hit[2], "threshold": threshold,
                    "result": exists})
        branch = "then" if exists else "else"
        if state.stop_event.is_set():
            return
        self._exec_block(cmd.get(branch, []), tuple(path) + (branch,), state)

    def _cmd_loop(self, cmd, path, state, ox, oy):
        times = int(cmd.get("times", 1) or 0)
        children = cmd.get("children", [])
        if not isinstance(children, list):
            raise CommandExecutionError("循环体不是列表")
        record = {"total": times, "current": 0, "infinite": times == 0}
        state.loop_stack.append(record)
        try:
            if times == 0:
                while not state.stop_event.is_set():
                    record["current"] += 1
                    try:
                        self._exec_block(children, tuple(path) + ("children",), state)
                    except ContinueLoop:
                        continue
                    except BreakLoop:
                        break
                    if state.stop_event.is_set():
                        return
            else:
                for i in range(1, times + 1):
                    if state.stop_event.is_set():
                        return
                    record["current"] = i
                    try:
                        self._exec_block(children, tuple(path) + ("children",), state)
                    except ContinueLoop:
                        continue
                    except BreakLoop:
                        break
                    if state.stop_event.is_set():
                        return
        finally:
            state.loop_stack.pop()

    # ------------------------------------------------------------ 录制事件
    def _event_summary(self, ev):
        kind = ev.get("type")
        if kind == "click":
            label = {"left": "左键", "right": "右键", "middle": "中键"}.get(
                ev.get("button", "left"), "左键")
            action = "按下" if ev.get("pressed") else "松开"
            return "鼠标%s%s (%s, %s)" % (
                label, action, ev.get("x", 0), ev.get("y", 0))
        if kind == "key":
            key = ev.get("char") or ev.get("name") or "按键"
            return "键盘%s %s" % ("按下" if ev.get("pressed") else "松开", key)
        if kind == "scroll":
            return "滚轮滚动 (%s, %s)" % (ev.get("dx", 0), ev.get("dy", 0))
        if kind == "text":
            return "输入文本（脱敏，共 %d 个字符）" % len(str(ev.get("text", "")))
        if kind == "move":
            return "移动鼠标 (%s, %s)" % (ev.get("x", 0), ev.get("y", 0))
        return "未知事件"

    def _run_event_with_policy(self, ev, index, state):
        kind = ev.get("type")
        log_this = kind in ("click", "key", "scroll", "text")
        summary = self._event_summary(ev)
        state.current_path = ()
        state.current_type = kind or ""
        state.current_summary = summary
        state.step_count = index + 1
        if log_this:
            self._emit("command_start", summary=summary,
                       path=[], command_type=kind or "",
                       detail={"step": index + 1, "event_index": index})
        options = state.options
        attempts = 1 + options.retry_count if options.failure_policy == "retry" else 1
        started = time.perf_counter()
        for attempt in range(1, attempts + 1):
            if state.stop_event.is_set():
                return
            try:
                self._dispatch_event(ev, state)
                if log_this:
                    detail = {"step": index + 1, "event_index": index}
                    if state.dry_run:
                        detail["simulated"] = True
                    self._emit("command_end", status="ok", path=[],
                               command_type=kind or "", summary=summary,
                               elapsed_ms=(time.perf_counter() - started) * 1000,
                               attempt=attempt, detail=detail)
                return
            except RunStoppedOnError:
                raise
            except Exception as exc:
                if state.stop_event.is_set():
                    return
                message = "录制事件「%s」执行失败：%s" % (summary, exc)
                if attempt < attempts:
                    self._emit("retry", level="warning", summary="事件失败，准备重试",
                               attempt=attempt, detail={"error": message})
                    if not self._sleep(options.retry_delay, state):
                        return
                    continue
                self._emit("error", level="error", summary="录制事件执行失败",
                           status="error", attempt=attempt,
                           elapsed_ms=(time.perf_counter() - started) * 1000,
                           detail={"error": message, "event_index": index})
                self._report_error(message)
                if options.failure_policy == "continue":
                    return
                raise RunStoppedOnError(message)

    def _dispatch_event(self, ev, state):
        kind = ev.get("type")
        if state.dry_run:
            return
        ox, oy = self._current_offset(state)
        if kind == "move":
            self.input.move(int(ev["x"]) + ox, int(ev["y"]) + oy)
        elif kind == "click":
            x = int(ev["x"]) + ox
            y = int(ev["y"]) + oy
            if ev.get("pressed"):
                self.input.press_button(x, y, ev.get("button", "left"))
            else:
                self.input.release_button(x, y, ev.get("button", "left"))
        elif kind == "scroll":
            self.input.scroll(int(ev["x"]) + ox, int(ev["y"]) + oy,
                              int(ev.get("dx", 0)), int(ev.get("dy", 0)))
        elif kind == "key":
            key = key_from_event(ev)
            if key is None:
                raise CommandExecutionError("无法还原录制按键事件")
            if ev.get("pressed"):
                self.input.press_key(key)
            else:
                self.input.release_key(key)
        elif kind == "text":
            self.input.type_text(str(ev.get("text", "")))
        else:
            raise CommandExecutionError("不支持的录制事件类型：%s" % kind)

    def build_run_start_detail(self, state, binding_summary=""):
        return {
            "app_version": APP_VERSION,
            "macro_id": state.macro_id,
            "macro_name": state.macro_name,
            "mode": state.options.mode,
            "binding": binding_summary,
            "options": state.options.to_log_dict(),
            "total_commands": state.total_commands,
        }
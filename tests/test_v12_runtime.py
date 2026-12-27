"""v1.2.0 运行适配层：Win32 剪贴板（模拟 API）与子进程提供者真实行为。"""

import subprocess
import sys
import threading
import time
import types

import pytest

from app import runtime


class FakeFunction:
    def __init__(self, fn):
        self.fn = fn
        self.calls = []
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        self.calls.append(args)
        return self.fn(*args)


class FakeClipboardAPI:
    def __init__(self):
        self.pointer = 0x1000
        self.text = "剪贴板内容"
        self.open_results = [True]
        self.empty_ok = True
        self.alloc_handle = 0x2000
        self.lock_pointer = self.pointer
        self.set_ok = 0x2000
        self.data_handle = 0x3000
        self.copied = None
        self.user32 = types.SimpleNamespace()
        self.kernel32 = types.SimpleNamespace()
        self.user32.OpenClipboard = FakeFunction(self._open)
        self.user32.CloseClipboard = FakeFunction(lambda: True)
        self.user32.GetClipboardData = FakeFunction(lambda fmt: self.data_handle)
        self.user32.SetClipboardData = FakeFunction(self._set_data)
        self.user32.EmptyClipboard = FakeFunction(lambda: self.empty_ok)
        self.kernel32.GlobalAlloc = FakeFunction(lambda flags, size: self.alloc_handle)
        self.kernel32.GlobalLock = FakeFunction(lambda handle: self.lock_pointer)
        self.kernel32.GlobalUnlock = FakeFunction(lambda handle: True)
        self.kernel32.GlobalFree = FakeFunction(lambda handle: 0)

        def sizeof(kind):
            return 2

        def create_buffer(text):
            return text.encode("utf-16-le")

        def memmove(dst, src, size):
            self.copied = bytes(src[:size]).decode("utf-16-le").rstrip("\x00")

        def wstring_at(ptr):
            return self.text

        self.ctypes = types.SimpleNamespace(
            c_wchar=2, sizeof=sizeof, create_unicode_buffer=create_buffer,
            memmove=memmove, wstring_at=wstring_at)

    def _open(self, hwnd):
        if len(self.open_results) > 1:
            return self.open_results.pop(0)
        return self.open_results[0]

    def _set_data(self, fmt, handle):
        if self.set_ok:
            self.set_data_args = (fmt, handle)
        return self.set_ok


def _provider(monkeypatch, api):
    provider = runtime.Win32Clipboard()
    monkeypatch.setattr(provider, "_api", lambda: (
        api.ctypes, api.user32, api.kernel32))
    monkeypatch.setattr(runtime.time, "sleep", lambda seconds: None)
    return provider


def test_win32_clipboard_get_text_retry_empty_and_errors(monkeypatch):
    api = FakeClipboardAPI()
    api.open_results = [False, False, True]
    provider = _provider(monkeypatch, api)
    assert provider.get_text() == "剪贴板内容"
    open_calls = api.user32.OpenClipboard.calls
    assert len(open_calls) == 3 and open_calls[0] == (None,)
    assert api.user32.GetClipboardData.calls == [(13,)]
    assert api.kernel32.GlobalLock.calls == [(0x3000,)]
    assert api.kernel32.GlobalUnlock.calls == [(0x3000,)]
    assert len(api.user32.CloseClipboard.calls) == 1

    api.data_handle = 0
    assert provider.get_text() == ""
    api.data_handle = 0x3000
    api.lock_pointer = 0
    assert provider.get_text() == ""
    assert api.kernel32.GlobalUnlock.calls == [(0x3000,)]

    api.open_results = [False] * 20
    with pytest.raises(RuntimeError, match="无法打开剪贴板"):
        provider.get_text()
    assert len(api.user32.OpenClipboard.calls) == 25


def test_win32_clipboard_set_text_success_and_failures(monkeypatch):
    api = FakeClipboardAPI()
    provider = _provider(monkeypatch, api)
    provider.set_text("你好")
    assert api.copied == "你好"
    assert api.user32.EmptyClipboard.calls == [()]
    assert api.set_data_args == (13, 0x2000)
    assert len(api.user32.CloseClipboard.calls) == 1
    assert len(api.kernel32.GlobalUnlock.calls) == 1

    # 空文本与 None 只清空剪贴板
    api.copied = None
    provider.set_text("")
    assert api.copied is None
    api.data_handle = 0
    provider.set_text(None)
    assert api.copied is None

    api.set_ok = 0
    with pytest.raises(RuntimeError, match="写入剪贴板失败"):
        provider.set_text("x")
    assert api.kernel32.GlobalFree.calls == [(0x2000,)]

    api.set_ok = 0x2000
    api.empty_ok = False
    with pytest.raises(RuntimeError, match="清空剪贴板失败"):
        provider.set_text("x")

    api.empty_ok = True
    api.alloc_handle = 0
    with pytest.raises(RuntimeError, match="内存分配失败"):
        provider.set_text("x")

    api.alloc_handle = 0x2000
    api.lock_pointer = 0
    with pytest.raises(RuntimeError, match="内存锁定失败"):
        provider.set_text("x")
    assert (0x2000,) in api.kernel32.GlobalFree.calls


def test_subprocess_provider_capture_truncation_and_non_wait():
    provider = runtime.SubprocessProcessProvider()
    result = provider.run(sys.executable, ["-c", "print('hello'); print('world')"],
                          wait=True, timeout=10, output_limit=1024)
    assert result["returncode"] == 0
    assert "hello" in result["stdout"] and "world" in result["stdout"]
    assert result["truncated"] is False
    assert result["timed_out"] is False and result["stopped"] is False
    assert isinstance(result["pid"], int)

    result_cn = provider.run(
        sys.executable,
        ["-c", "import sys; sys.stdout.reconfigure(encoding='utf-8'); print('中文输出')"],
        wait=True, timeout=10)
    assert result_cn["returncode"] == 0 and "中文输出" in result_cn["stdout"]

    trunc = provider.run(
        sys.executable,
        ["-c", "print('abcdefghij'); print('klmnopqrst')"],
        wait=True, timeout=10, output_limit=6)
    assert trunc["truncated"] is True
    assert len(trunc["stdout"]) <= 6 and trunc["stdout"].startswith("abcdef")

    detached = provider.run(
        sys.executable, ["-c", "import time; time.sleep(0.05)"], wait=False)
    assert isinstance(detached["pid"], int)
    assert detached["returncode"] is None and detached["stdout"] == ""

    rc = provider.run(sys.executable, ["-c", "import sys; sys.exit(3)"],
                      wait=True, timeout=10)
    assert rc["returncode"] == 3


def test_subprocess_provider_timeout_and_stop_cleanup():
    provider = runtime.SubprocessProcessProvider()
    started = time.perf_counter()
    timed_out = provider.run(
        sys.executable, ["-c", "import time; time.sleep(10)"],
        wait=True, timeout=0.2)
    elapsed = time.perf_counter() - started
    assert timed_out["timed_out"] is True
    assert timed_out["stopped"] is False
    assert timed_out["returncode"] is not None
    assert elapsed < 5

    stop_event = threading.Event()
    timer = threading.Timer(0.2, stop_event.set)
    timer.start()
    started = time.perf_counter()
    try:
        stopped = provider.run(
            sys.executable, ["-c", "import time; time.sleep(10)"],
            wait=True, timeout=30, stop_event=stop_event)
    finally:
        timer.cancel()
    assert stopped["stopped"] is True
    assert stopped["timed_out"] is False
    assert stopped["returncode"] is not None
    assert time.perf_counter() - started < 5


def test_terminate_tree_fallbacks(monkeypatch):
    class FakeProc:
        def __init__(self, poll_value=None, pid=4321, fail_kill=False):
            self._poll = poll_value
            self.pid = pid
            self.fail_kill = fail_kill
            self.killed = False

        def poll(self):
            return self._poll

        def kill(self):
            if self.fail_kill:
                raise OSError("already gone")
            self.killed = True
            self._poll = -9

    already = FakeProc(poll_value=0)
    runtime.SubprocessProcessProvider.terminate_tree(already)
    assert already.killed is False

    kill_calls = []

    def fake_run(cmd, **kwargs):
        kill_calls.append(cmd)
        return types.SimpleNamespace(returncode=0)

    monkeypatch.setattr(runtime.subprocess, "run", fake_run)
    monkeypatch.setattr(runtime.subprocess, "_mswindows", True, raising=False)
    proc = FakeProc()
    runtime.SubprocessProcessProvider.terminate_tree(proc)
    assert kill_calls and kill_calls[0][:2] == ["taskkill", "/PID"]
    assert "/T" in kill_calls[0] and "/F" in kill_calls[0]
    assert proc.killed is False

    def failing_run(cmd, **kwargs):
        raise OSError("taskkill missing")

    monkeypatch.setattr(runtime.subprocess, "run", failing_run)
    proc2 = FakeProc()
    runtime.SubprocessProcessProvider.terminate_tree(proc2)
    assert proc2.killed is True

    proc3 = FakeProc(fail_kill=True)
    runtime.SubprocessProcessProvider.terminate_tree(proc3)
    assert proc3.killed is False

    monkeypatch.setattr(runtime.subprocess, "_mswindows", False, raising=False)
    proc4 = FakeProc(pid=0)
    runtime.SubprocessProcessProvider.terminate_tree(proc4)
    assert proc4.killed is True

    # 基类接口约束
    with pytest.raises(NotImplementedError):
        runtime.ClipboardProvider().get_text()
    with pytest.raises(NotImplementedError):
        runtime.ProcessProvider().run("x")
"""Windows 窗口工具：用假 user32 验证枚举、客户区坐标与激活逻辑。"""

import ctypes
import os
from ctypes import wintypes

import pytest

from app import win_utils


class FakeUser32:
    def __init__(self):
        self.windows = {}
        self.foreground = 0
        self.iconic = set()
        self.origins = {}
        self.rects = {}
        self.classes = {}
        self.activate_result = True
        self.activate_raises = False
        self.shown = []

    def IsWindow(self, hwnd):
        return hwnd in self.windows

    def IsWindowVisible(self, hwnd):
        return self.windows[hwnd].get("visible", True)

    def IsIconic(self, hwnd):
        return hwnd in self.iconic

    def GetForegroundWindow(self):
        return self.foreground

    def GetWindowTextLengthW(self, hwnd):
        return len(self.windows[hwnd].get("title", ""))

    def GetWindowTextW(self, hwnd, buffer, length):
        title = self.windows[hwnd].get("title", "")
        buffer.value = title
        return len(title)

    def GetClassNameW(self, hwnd, buffer, length):
        value = self.classes.get(hwnd, "")
        buffer.value = value
        return len(value)

    def GetWindowThreadProcessId(self, hwnd, ptr):
        pid = self.windows[hwnd].get("pid", 0)
        ctypes.cast(ptr, ctypes.POINTER(wintypes.DWORD)).contents.value = pid
        return 1

    def ClientToScreen(self, hwnd, ptr):
        origin = self.origins.get(hwnd)
        if origin is None:
            return 0
        point = ctypes.cast(ptr, ctypes.POINTER(wintypes.POINT)).contents
        point.x, point.y = origin[0], origin[1]
        return 1

    def GetClientRect(self, hwnd, ptr):
        rect = self.rects.get(hwnd)
        if rect is None:
            return 0
        target = ctypes.cast(ptr, ctypes.POINTER(wintypes.RECT)).contents
        target.left, target.top, target.right, target.bottom = rect
        return 1

    def SetForegroundWindow(self, hwnd):
        if self.activate_raises:
            raise OSError("拒绝激活")
        return self.activate_result

    def ShowWindow(self, hwnd, command):
        self.shown.append((hwnd, command))
        return 1

    def EnumWindows(self, callback, lparam):
        for hwnd in list(self.windows):
            callback(hwnd, lparam)
        return 1


@pytest.fixture
def fake_user32(monkeypatch):
    fake = FakeUser32()
    fake.windows = {
        1: {"title": "记事本", "pid": 100, "visible": True},
        2: {"title": "隐藏窗口", "pid": 101, "visible": False},
        3: {"title": "", "pid": 102, "visible": True},
        4: {"title": "   ", "pid": 103, "visible": True},
        5: {"title": "自己的窗口", "pid": os.getpid(), "visible": True},
        6: {"title": "计算器", "pid": 104, "visible": True},
    }
    monkeypatch.setattr(win_utils, "user32", fake)
    return fake


def test_list_windows_and_find_window(fake_user32):
    windows = win_utils.list_windows(exclude_pid=os.getpid())
    assert windows == [(1, "记事本"), (6, "计算器")]
    assert win_utils.list_windows(exclude_pid=None) == [
        (1, "记事本"), (6, "计算器")]  # 默认排除当前进程
    assert win_utils.list_windows(exclude_pid=0) == [
        (1, "记事本"), (5, "自己的窗口"), (6, "计算器")]
    assert win_utils.find_window("记事本") == 1
    assert win_utils.find_window("不存在") is None
    assert win_utils.find_window("") is None


def test_window_class_and_state_queries(fake_user32):
    fake_user32.classes = {1: "Notepad", 6: "Calc"}
    assert win_utils.window_class(1) == "Notepad"
    assert win_utils.window_class(6) == "Calc"
    assert win_utils.window_class(99) == ""
    assert win_utils.window_class(2) == ""  # 类名为空时返回空串
    assert win_utils.is_window(1) is True
    assert win_utils.is_window(0) is False
    assert win_utils.is_window(99) is False
    assert win_utils.is_foreground(1) is False
    fake_user32.foreground = 1
    assert win_utils.is_foreground(1) is True
    assert win_utils.is_foreground(6) is False
    assert win_utils.is_foreground(0) is False


def test_client_origin_and_size(fake_user32):
    fake_user32.origins = {1: (10, 20), 6: (-30001, 0), 5: (-10, 30)}
    assert win_utils.client_origin(1) == (10, 20)
    assert win_utils.client_origin(6) is None      # 最小化/离屏哨兵坐标
    assert win_utils.client_origin(5) == (-10, 30)
    assert win_utils.client_origin(2) is None      # ClientToScreen 失败
    assert win_utils.client_origin(99) is None     # 窗口不存在
    fake_user32.iconic.add(1)
    assert win_utils.client_origin(1) is None
    fake_user32.iconic.clear()

    fake_user32.rects = {1: (0, 0, 800, 600), 6: (10, 10, 5, 8)}
    assert win_utils.client_size(1) == (800, 600)
    assert win_utils.client_size(6) == (0, 0)
    assert win_utils.client_size(2) == (0, 0)


def test_activate_window_restores_minimized_and_handles_failure(fake_user32):
    assert win_utils.activate_window(99) is False
    fake_user32.activate_result = True
    assert win_utils.activate_window(1) is True
    assert fake_user32.shown == []
    fake_user32.iconic.add(1)
    assert win_utils.activate_window(1) is True
    assert fake_user32.shown == [(1, win_utils.SW_RESTORE)]
    fake_user32.activate_result = False
    assert win_utils.activate_window(1) is False
    fake_user32.activate_raises = True
    assert win_utils.activate_window(1) is False
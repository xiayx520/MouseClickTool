"""Windows 窗口枚举、客户区位置与前台状态查询（ctypes 实现，无额外依赖）。"""

import ctypes
import os
from ctypes import wintypes

user32 = ctypes.windll.user32

user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND,
                                            ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.ClientToScreen.restype = wintypes.BOOL
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetClientRect.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL

SW_RESTORE = 9


def list_windows(exclude_pid=None):
    """返回可见且有标题的顶层窗口 [(hwnd, title), ...]。"""
    if exclude_pid is None:
        exclude_pid = os.getpid()
    result = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        title = buffer.value.strip()
        if not title:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if exclude_pid and pid.value == exclude_pid:
            return True
        result.append((int(hwnd), title))
        return True

    user32.EnumWindows(_callback, 0)
    return result


def find_window(title):
    """按完整标题查找可见窗口，找不到返回 None。"""
    if not title:
        return None
    for hwnd, window_title in list_windows():
        if window_title == title:
            return hwnd
    return None


def window_class(hwnd):
    """返回窗口类名，失败返回空字符串。"""
    if not is_window(hwnd):
        return ""
    buffer = ctypes.create_unicode_buffer(256)
    if user32.GetClassNameW(hwnd, buffer, 256) <= 0:
        return ""
    return buffer.value


def is_window(hwnd):
    return bool(hwnd) and bool(user32.IsWindow(hwnd))


def is_foreground(hwnd):
    return bool(hwnd) and user32.GetForegroundWindow() == hwnd


def client_origin(hwnd):
    """返回窗口客户区左上角的屏幕坐标；窗口不存在或最小化时返回 None。"""
    if not is_window(hwnd) or user32.IsIconic(hwnd):
        return None
    point = wintypes.POINT(0, 0)
    if not user32.ClientToScreen(hwnd, ctypes.byref(point)):
        return None
    x, y = int(point.x), int(point.y)
    if x <= -30000 or y <= -30000:
        return None
    return x, y


def client_size(hwnd):
    """返回窗口客户区大小 (width, height)，失败返回 (0, 0)。"""
    rect = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return 0, 0
    return max(0, int(rect.right - rect.left)), max(0, int(rect.bottom - rect.top))


def activate_window(hwnd):
    """尝试把窗口恢复到前台。"""
    if not is_window(hwnd):
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    try:
        return bool(user32.SetForegroundWindow(hwnd))
    except Exception:
        return False

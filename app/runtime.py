"""可替换的运行适配层：键鼠、截图、窗口、等待、剪贴板和进程。"""

import subprocess
import threading
import time
from dataclasses import dataclass, field

from pynput import keyboard, mouse

from . import vision, win_utils
from .input_keys import BUTTONS, parse_combo


class InputDriver:
    def move(self, x, y):
        raise NotImplementedError

    def click(self, x, y, button="left"):
        raise NotImplementedError

    def press_button(self, x, y, button="left"):
        raise NotImplementedError

    def release_button(self, x, y, button="left"):
        raise NotImplementedError

    def press_key(self, key):
        raise NotImplementedError

    def release_key(self, key):
        raise NotImplementedError

    def scroll(self, x, y, dx, dy):
        raise NotImplementedError

    def type_text(self, text):
        raise NotImplementedError

    def press_combo(self, combo):
        raise NotImplementedError


class ScreenProvider:
    def grab(self):
        raise NotImplementedError

    def load_template(self, path):
        raise NotImplementedError


class WindowProvider:
    def find(self, title):
        raise NotImplementedError

    def client_origin(self, hwnd):
        raise NotImplementedError

    def client_size(self, hwnd):
        raise NotImplementedError

    def is_window(self, hwnd):
        raise NotImplementedError

    def is_foreground(self, hwnd):
        raise NotImplementedError

    def activate(self, hwnd):
        raise NotImplementedError


class Sleeper:
    def sleep(self, seconds, stop_event=None, pause_event=None, speed=1.0):
        """等待指定秒数；被停止打断返回 False，否则返回 True。"""
        raise NotImplementedError

    def tick(self, seconds=0.02):
        """暂停/断点轮询用的短等待。"""
        raise NotImplementedError


class Win32InputDriver(InputDriver):
    def __init__(self):
        self._mouse = mouse.Controller()
        self._keyboard = keyboard.Controller()

    def move(self, x, y):
        self._mouse.position = (int(x), int(y))

    def click(self, x, y, button="left"):
        self._mouse.position = (int(x), int(y))
        self._mouse.click(BUTTONS.get(button, mouse.Button.left))

    def press_button(self, x, y, button="left"):
        self._mouse.position = (int(x), int(y))
        self._mouse.press(BUTTONS.get(button, mouse.Button.left))

    def release_button(self, x, y, button="left"):
        self._mouse.position = (int(x), int(y))
        self._mouse.release(BUTTONS.get(button, mouse.Button.left))

    def press_key(self, key):
        self._keyboard.press(key)

    def release_key(self, key):
        self._keyboard.release(key)

    def scroll(self, x, y, dx, dy):
        self._mouse.position = (int(x), int(y))
        self._mouse.scroll(int(dx), int(dy))

    def type_text(self, text):
        self._keyboard.type(str(text))

    def press_combo(self, combo):
        modifiers, main = parse_combo(combo)
        if main is None:
            raise ValueError("按键组合为空或无法识别：%r" % combo)
        for mod in modifiers:
            self._keyboard.press(mod)
        try:
            self._keyboard.press(main)
            self._keyboard.release(main)
        finally:
            for mod in reversed(modifiers):
                self._keyboard.release(mod)


class Win32ScreenProvider(ScreenProvider):
    def grab(self):
        return vision.grab_screen()

    def load_template(self, path):
        return vision.load_template(str(path))


class Win32WindowProvider(WindowProvider):
    def find(self, title):
        return win_utils.find_window(title)

    def client_origin(self, hwnd):
        return win_utils.client_origin(hwnd)

    def client_size(self, hwnd):
        return win_utils.client_size(hwnd)

    def is_window(self, hwnd):
        return win_utils.is_window(hwnd)

    def is_foreground(self, hwnd):
        return win_utils.is_foreground(hwnd)

    def activate(self, hwnd):
        return win_utils.activate_window(hwnd)


class ClipboardProvider:
    def get_text(self):
        raise NotImplementedError

    def set_text(self, text):
        raise NotImplementedError


class ProcessProvider:
    def run(self, path, args=None, cwd=None, wait=True, timeout=30.0,
            stop_event=None, output_limit=65536):
        """启动进程；返回 {pid, returncode, stdout, truncated, timed_out, stopped}。"""
        raise NotImplementedError


class Win32Clipboard(ClipboardProvider):
    """Windows 剪贴板（不依赖 Tk / 剪贴板窗口句柄，可后台线程调用）。"""

    CF_UNICODETEXT = 13

    def _api(self):
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.OpenClipboard.argtypes = [wintypes.HWND]
        user32.OpenClipboard.restype = wintypes.BOOL
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = wintypes.BOOL
        user32.GetClipboardData.argtypes = [wintypes.UINT]
        user32.GetClipboardData.restype = wintypes.HANDLE
        user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        user32.SetClipboardData.restype = wintypes.HANDLE
        user32.EmptyClipboard.argtypes = []
        user32.EmptyClipboard.restype = wintypes.BOOL
        kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = wintypes.HANDLE
        kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]
        kernel32.GlobalUnlock.restype = wintypes.BOOL
        kernel32.GlobalFree.argtypes = [wintypes.HANDLE]
        kernel32.GlobalFree.restype = wintypes.HANDLE
        return ctypes, user32, kernel32

    def _open(self, user32):
        for _ in range(20):
            if user32.OpenClipboard(None):
                return True
            time.sleep(0.01)
        raise RuntimeError("无法打开剪贴板（可能被其它程序占用）")

    def get_text(self):
        ctypes, user32, kernel32 = self._api()
        self._open(user32)
        try:
            handle = user32.GetClipboardData(self.CF_UNICODETEXT)
            if not handle:
                return ""
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                return ""
            try:
                return ctypes.wstring_at(pointer)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()

    def set_text(self, text):
        ctypes, user32, kernel32 = self._api()
        text = "" if text is None else str(text)
        self._open(user32)
        try:
            if not user32.EmptyClipboard():
                raise RuntimeError("清空剪贴板失败")
            if text == "":
                return
            size = (len(text) + 1) * ctypes.sizeof(ctypes.c_wchar)
            handle = kernel32.GlobalAlloc(0x0002, size)  # GMEM_MOVEABLE
            if not handle:
                raise RuntimeError("剪贴板内存分配失败")
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                kernel32.GlobalFree(handle)
                raise RuntimeError("剪贴板内存锁定失败")
            try:
                ctypes.memmove(pointer, ctypes.create_unicode_buffer(text), size)
            finally:
                kernel32.GlobalUnlock(handle)
            if not user32.SetClipboardData(self.CF_UNICODETEXT, handle):
                kernel32.GlobalFree(handle)
                raise RuntimeError("写入剪贴板失败")
        finally:
            user32.CloseClipboard()


class SubprocessProcessProvider(ProcessProvider):
    """基于 subprocess 的进程启动 / 等待 / 输出捕获，支持急停与超时终止进程树。"""

    def __init__(self):
        self._creationflags = 0x08000000 if getattr(subprocess, "CREATE_NO_WINDOW", None) is not None else 0

    @staticmethod
    def terminate_tree(proc):
        if proc.poll() is not None:
            return
        pid = getattr(proc, "pid", None)
        if getattr(subprocess, "_mswindows", False) and pid:
            try:
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=5)
                return
            except Exception:
                pass
        try:
            proc.kill()
        except Exception:
            pass

    def run(self, path, args=None, cwd=None, wait=True, timeout=30.0,
            stop_event=None, output_limit=65536):
        command = [str(path)] + [str(a) for a in (args or [])]
        result = {"pid": None, "returncode": None, "stdout": "",
                  "truncated": False, "timed_out": False, "stopped": False}
        if not wait:
            proc = subprocess.Popen(command, cwd=cwd, creationflags=self._creationflags)
            result["pid"] = proc.pid
            return result
        proc = subprocess.Popen(
            command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            creationflags=self._creationflags)
        result["pid"] = proc.pid
        chunks = []
        state = {"total": 0, "truncated": False}
        lock = threading.Lock()

        def reader():
            try:
                for line in proc.stdout:
                    with lock:
                        if state["total"] < output_limit:
                            remain = output_limit - state["total"]
                            piece = line[:remain]
                            chunks.append(piece)
                            state["total"] += len(piece)
                            if len(piece) < len(line):
                                state["truncated"] = True
                        else:
                            state["truncated"] = True
            except Exception:
                pass

        thread = threading.Thread(target=reader, daemon=True)
        thread.start()
        deadline = time.perf_counter() + max(0.01, float(timeout or 0))
        while proc.poll() is None:
            if stop_event is not None and stop_event.is_set():
                self.terminate_tree(proc)
                result["stopped"] = True
                break
            if timeout and time.perf_counter() >= deadline:
                self.terminate_tree(proc)
                result["timed_out"] = True
                break
            time.sleep(0.02)
        try:
            proc.wait(timeout=2)
        except Exception:
            self.terminate_tree(proc)
        thread.join(timeout=1)
        with lock:
            result["stdout"] = "".join(chunks)
            result["truncated"] = state["truncated"]
        result["returncode"] = proc.poll()
        return result


class RealtimeSleeper(Sleeper):
    def sleep(self, seconds, stop_event=None, pause_event=None, speed=1.0):
        try:
            factor = max(0.5, min(2.0, float(speed or 1.0)))
        except (TypeError, ValueError):
            factor = 1.0
        remaining = max(0.0, float(seconds)) / factor
        last = time.perf_counter()
        while remaining > 0:
            if stop_event is not None and stop_event.is_set():
                return False
            if pause_event is not None and pause_event.is_set():
                last = time.perf_counter()
                time.sleep(0.02)
                continue
            now = time.perf_counter()
            remaining -= now - last
            last = now
            if remaining > 0:
                time.sleep(min(0.01, remaining))
        return not (stop_event is not None and stop_event.is_set())

    def tick(self, seconds=0.02):
        time.sleep(max(0.0, seconds))


@dataclass
class Runtime:
    input: InputDriver
    screen: ScreenProvider
    window: WindowProvider
    sleeper: Sleeper
    clipboard: ClipboardProvider = field(default_factory=Win32Clipboard)
    process: ProcessProvider = field(default_factory=SubprocessProcessProvider)


def default_runtime():
    return Runtime(
        input=Win32InputDriver(),
        screen=Win32ScreenProvider(),
        window=Win32WindowProvider(),
        sleeper=RealtimeSleeper(),
    )
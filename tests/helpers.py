"""测试用的假运行适配层与图像夹具。"""

import time

import numpy as np
from PIL import Image

from app import vision
from app.runtime import (ClipboardProvider, InputDriver, ProcessProvider, Runtime,
                         ScreenProvider, Sleeper, WindowProvider)


class FakeInput(InputDriver):
    def __init__(self):
        self.calls = []
        self.failures = {}

    def fail(self, method, times=1, message="模拟输入失败"):
        self.failures[method] = [int(times), message]

    def _hit(self, method, *args):
        self.calls.append((method,) + args)
        item = self.failures.get(method)
        if item and item[0] > 0:
            item[0] -= 1
            raise RuntimeError(item[1])

    def move(self, x, y):
        self._hit("move", x, y)

    def click(self, x, y, button="left"):
        self._hit("click", x, y, button)

    def press_button(self, x, y, button="left"):
        self._hit("press_button", x, y, button)

    def release_button(self, x, y, button="left"):
        self._hit("release_button", x, y, button)

    def press_key(self, key):
        self._hit("press_key", key)

    def release_key(self, key):
        self._hit("release_key", key)

    def scroll(self, x, y, dx, dy):
        self._hit("scroll", x, y, dx, dy)

    def type_text(self, text):
        self._hit("type_text", text)

    def press_combo(self, combo):
        self._hit("press_combo", combo)


class FakeScreen(ScreenProvider):
    def __init__(self, screen=None):
        self.screen = (np.zeros((60, 90, 3), dtype=np.uint8)
                       if screen is None else screen)
        self.grabs = 0
        self.loaded = []
        self.fail_load = None
        self.fail_grab = None

    def grab(self):
        self.grabs += 1
        if self.fail_grab:
            raise RuntimeError(self.fail_grab)
        return self.screen

    def load_template(self, path):
        self.loaded.append(str(path))
        if self.fail_load:
            raise RuntimeError(self.fail_load)
        return vision.load_template(path)


class FakeWindow(WindowProvider):
    def __init__(self):
        self.hwnd = 100
        self.existing = {100}
        self.origins = {100: (100, 100)}
        self.sizes = {100: (800, 600)}
        self.foreground = True
        self.activate_result = True
        self.titles = {}
        self.find_default = None
        self.calls = []

    def find(self, title):
        self.calls.append(("find", title))
        if title in self.titles:
            return self.titles[title]
        return self.find_default

    def client_origin(self, hwnd):
        self.calls.append(("client_origin", hwnd))
        return self.origins.get(hwnd)

    def client_size(self, hwnd):
        self.calls.append(("client_size", hwnd))
        return self.sizes.get(hwnd, (0, 0))

    def is_window(self, hwnd):
        return hwnd in self.existing

    def is_foreground(self, hwnd):
        self.calls.append(("is_foreground", hwnd))
        if callable(self.foreground):
            return bool(self.foreground(hwnd))
        return bool(self.foreground)

    def activate(self, hwnd):
        self.calls.append(("activate", hwnd))
        return self.activate_result


class FakeSleeper(Sleeper):
    """记录等待调用的假等待器；blocking=True 时提供可暂停/急停的真实短等待。"""

    def __init__(self, blocking=False):
        self.blocking = blocking
        self.sleep_calls = []
        self.tick_calls = 0

    def sleep(self, seconds, stop_event=None, pause_event=None, speed=1.0):
        self.sleep_calls.append((seconds, speed))
        if not self.blocking:
            if stop_event is not None and stop_event.is_set():
                return False
            return True
        try:
            factor = max(0.5, min(2.0, float(speed or 1.0)))
        except (TypeError, ValueError):
            factor = 1.0
        remaining = max(0.0, float(seconds)) / factor
        last = time.monotonic()
        while remaining > 0:
            if stop_event is not None and stop_event.is_set():
                return False
            now = time.monotonic()
            if pause_event is not None and pause_event.is_set():
                last = now
                time.sleep(0.002)
                continue
            remaining -= now - last
            last = now
            if remaining > 0:
                time.sleep(min(0.002, remaining))
        return not (stop_event is not None and stop_event.is_set())

    def tick(self, seconds=0.02):
        self.tick_calls += 1
        if self.blocking:
            time.sleep(min(0.003, max(0.0, float(seconds))))


class FakeClipboard(ClipboardProvider):
    def __init__(self, text=""):
        self.text = text
        self.sets = []
        self.gets = 0
        self.fail_get = None
        self.fail_set = None

    def get_text(self):
        self.gets += 1
        if self.fail_get:
            raise RuntimeError(self.fail_get)
        return self.text

    def set_text(self, text):
        if self.fail_set:
            raise RuntimeError(self.fail_set)
        self.sets.append(text)
        self.text = "" if text is None else str(text)


class FakeProcess(ProcessProvider):
    def __init__(self):
        self.calls = []
        self.result = None
        self.error = None

    def run(self, path, args=None, cwd=None, wait=True, timeout=30.0,
            stop_event=None, output_limit=65536):
        call = {"path": path, "args": list(args or []), "cwd": cwd,
                "wait": wait, "timeout": timeout, "output_limit": output_limit}
        self.calls.append(call)
        if self.error:
            raise self.error
        base = {"pid": 123, "returncode": 0, "stdout": "",
                "truncated": False, "timed_out": False, "stopped": False}
        if self.result:
            base.update(self.result)
        return base


class FakeRuntime(Runtime):
    def __init__(self, screen=None, blocking=False):
        self.input = FakeInput()
        self.screen = FakeScreen(screen)
        self.window = FakeWindow()
        self.sleeper = FakeSleeper(blocking=blocking)
        self.clipboard = FakeClipboard()
        self.process = FakeProcess()
        super().__init__(self.input, self.screen, self.window, self.sleeper,
                         self.clipboard, self.process)


def make_template_array(color=(220, 40, 40), size=(8, 6)):
    """生成有纹理的模板数组，避免平坦图像无法匹配。"""
    w, h = size
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    for y in range(h):
        for x in range(w):
            arr[y, x] = (
                (color[0] + x * 9 + y * 3) % 256,
                (color[1] + x * 5 + y * 11) % 256,
                (color[2] + x * 13 + y * 7) % 256,
            )
    return arr


def make_screen_with_patches(patches, size=(60, 90)):
    """生成背景 + 指定位置模板块的合成屏幕。"""
    h, w = size
    yy, xx = np.mgrid[0:h, 0:w]
    screen = np.stack([
        (xx * 3 + yy * 5) % 180 + 20,
        (xx * 7 + yy * 2) % 180 + 20,
        (xx * 11 + yy * 13) % 180 + 20,
    ], axis=-1).astype(np.uint8)
    for arr, (x, y) in patches:
        th, tw = arr.shape[:2]
        screen[y:y + th, x:x + tw] = arr
    return screen


def write_png(path, color=(220, 40, 40), size=(8, 6)):
    path.parent.mkdir(parents=True, exist_ok=True)
    arr = make_template_array(color, size)
    Image.fromarray(arr).save(str(path))
    return path


def wait_until(predicate, timeout=3.0, interval=0.005):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return bool(predicate())


def join_thread(thread, timeout=3.0):
    if thread is not None:
        thread.join(timeout)
        return not thread.is_alive()
    return True
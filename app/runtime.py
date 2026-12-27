"""可替换的运行适配层：键鼠、截图、窗口和等待。"""

import time
from dataclasses import dataclass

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


def default_runtime():
    return Runtime(
        input=Win32InputDriver(),
        screen=Win32ScreenProvider(),
        window=Win32WindowProvider(),
        sleeper=RealtimeSleeper(),
    )
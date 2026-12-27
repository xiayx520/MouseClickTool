"""运行适配层：接口抽象、Win32 委托、等待器与默认运行时装配测试。"""

import threading
import time

import pytest
from pynput import mouse

from app import runtime, vision, win_utils


def test_abstract_interfaces_raise_not_implemented():
    inp = runtime.InputDriver()
    for call in (
        lambda: inp.move(1, 2),
        lambda: inp.click(1, 2),
        lambda: inp.press_button(1, 2),
        lambda: inp.release_button(1, 2),
        lambda: inp.press_key("a"),
        lambda: inp.release_key("a"),
        lambda: inp.scroll(1, 2, 0, -1),
        lambda: inp.type_text("x"),
        lambda: inp.press_combo("ctrl+s"),
    ):
        with pytest.raises(NotImplementedError):
            call()
    screen = runtime.ScreenProvider()
    with pytest.raises(NotImplementedError):
        screen.grab()
    with pytest.raises(NotImplementedError):
        screen.load_template("x")
    win = runtime.WindowProvider()
    with pytest.raises(NotImplementedError):
        win.find("t")
    with pytest.raises(NotImplementedError):
        win.client_origin(1)
    with pytest.raises(NotImplementedError):
        win.client_size(1)
    with pytest.raises(NotImplementedError):
        win.is_window(1)
    with pytest.raises(NotImplementedError):
        win.is_foreground(1)
    with pytest.raises(NotImplementedError):
        win.activate(1)
    sleeper = runtime.Sleeper()
    with pytest.raises(NotImplementedError):
        sleeper.sleep(1)
    with pytest.raises(NotImplementedError):
        sleeper.tick()


class _FakeMouse:
    def __init__(self):
        self.position = None
        self.actions = []

    def click(self, button):
        self.actions.append(("click", self.position, button))

    def press(self, button):
        self.actions.append(("press", button))

    def release(self, button):
        self.actions.append(("release", button))

    def scroll(self, dx, dy):
        self.actions.append(("scroll", self.position, dx, dy))


class _FakeKeyboard:
    def __init__(self):
        self.actions = []

    def press(self, key):
        self.actions.append(("press", key))

    def release(self, key):
        self.actions.append(("release", key))

    def type(self, text):
        self.actions.append(("type", text))


def _driver_with_fakes():
    driver = runtime.Win32InputDriver.__new__(runtime.Win32InputDriver)
    driver._mouse = _FakeMouse()
    driver._keyboard = _FakeKeyboard()
    return driver


def test_win32_input_driver_delegates_mouse_and_keyboard():
    driver = _driver_with_fakes()
    driver.move(10, 20)
    assert driver._mouse.position == (10, 20)
    driver.click(30, 40, "right")
    assert driver._mouse.actions[-1] == ("click", (30, 40), mouse.Button.right)
    driver.press_button(1, 2, "middle")
    driver.release_button(3, 4, "left")
    driver.scroll(5, 6, -1, 3)
    assert ("press", mouse.Button.middle) in driver._mouse.actions
    assert ("release", mouse.Button.left) in driver._mouse.actions
    assert ("scroll", (5, 6), -1, 3) in driver._mouse.actions
    driver.type_text("hello")
    assert driver._keyboard.actions[-1] == ("type", "hello")
    driver.click(0, 0, "unknown")  # 未知键名回退左键
    assert driver._mouse.actions[-1][2] == mouse.Button.left


def test_win32_input_driver_press_combo_releases_modifiers():
    driver = _driver_with_fakes()
    driver.press_combo("ctrl+shift+s")
    actions = driver._keyboard.actions
    assert actions[0][0] == "press" and actions[1][0] == "press"
    assert actions[2] == ("press", "s") and actions[3] == ("release", "s")
    assert actions[4][0] == "release" and actions[5][0] == "release"
    with pytest.raises(ValueError):
        driver.press_combo("+")
    driver.press_combo("enter")
    assert driver._keyboard.actions[-2][0] == "press"


def test_win32_input_driver_releases_modifiers_on_main_failure():
    driver = _driver_with_fakes()

    def fail_press(key):
        if key == "x":
            raise RuntimeError("press failed")
        driver._keyboard.actions.append(("press", key))

    driver._keyboard.press = fail_press
    with pytest.raises(RuntimeError):
        driver.press_combo("ctrl+x")
    actions = driver._keyboard.actions
    assert actions[0][0] == "press"
    assert actions[-1][0] == "release"


def test_win32_screen_provider_delegates(monkeypatch):
    calls = {}
    monkeypatch.setattr(vision, "grab_screen", lambda: calls.setdefault("grab", "arr"))
    monkeypatch.setattr(vision, "load_template",
                        lambda path: calls.setdefault("load", "PATH:" + path))
    provider = runtime.Win32ScreenProvider()
    assert provider.grab() == "arr"
    assert provider.load_template("a.png") == "PATH:a.png"


def test_win32_window_provider_delegates(monkeypatch):
    calls = []
    monkeypatch.setattr(win_utils, "find_window", lambda title: calls.append(("find", title)) or 11)
    monkeypatch.setattr(win_utils, "client_origin", lambda hwnd: calls.append(("origin", hwnd)) or (1, 2))
    monkeypatch.setattr(win_utils, "client_size", lambda hwnd: calls.append(("size", hwnd)) or (3, 4))
    monkeypatch.setattr(win_utils, "is_window", lambda hwnd: calls.append(("is_window", hwnd)) or True)
    monkeypatch.setattr(win_utils, "is_foreground", lambda hwnd: calls.append(("fg", hwnd)) or False)
    monkeypatch.setattr(win_utils, "activate_window", lambda hwnd: calls.append(("activate", hwnd)) or True)
    provider = runtime.Win32WindowProvider()
    assert provider.find("记事本") == 11
    assert provider.client_origin(11) == (1, 2)
    assert provider.client_size(11) == (3, 4)
    assert provider.is_window(11) is True
    assert provider.is_foreground(11) is False
    assert provider.activate(11) is True
    assert calls == [("find", "记事本"), ("origin", 11), ("size", 11),
                     ("is_window", 11), ("fg", 11), ("activate", 11)]


def test_realtime_sleeper_handles_stop_speed_and_pause():
    sleeper = runtime.RealtimeSleeper()
    stop = threading.Event()
    stop.set()
    assert sleeper.sleep(0.1, stop_event=stop) is False
    assert sleeper.sleep(0.0) is True
    assert sleeper.sleep(0.001, speed=0.01) is True  # 倍速夹紧到 0.5
    assert sleeper.sleep(0.001, speed="bad") is True
    sleeper.tick(0)

    pause = threading.Event()
    pause.set()
    result = []

    def worker():
        result.append(sleeper.sleep(0.01, pause_event=pause, speed=1.0))

    thread = threading.Thread(target=worker)
    thread.start()
    time.sleep(0.03)
    assert thread.is_alive() and result == []
    pause.clear()
    thread.join(1.0)
    assert result == [True]


def test_default_runtime_assembles_win32_components():
    rt = runtime.default_runtime()
    assert isinstance(rt, runtime.Runtime)
    assert isinstance(rt.input, runtime.Win32InputDriver)
    assert isinstance(rt.screen, runtime.Win32ScreenProvider)
    assert isinstance(rt.window, runtime.Win32WindowProvider)
    assert isinstance(rt.sleeper, runtime.RealtimeSleeper)
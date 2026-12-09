"""全局热键管理（基于 pynput 键盘监听）。"""

from pynput import keyboard

# 支持的热键（下拉选项）
HOTKEY_CHOICES = ["F6", "F7", "F8", "F9", "F10", "F11", "F12"]

_KEY_MAP = {name: getattr(keyboard.Key, name.lower()) for name in HOTKEY_CHOICES}


class HotkeyManager:
    """监听一个全局热键，按下时触发回调（自动过滤长按重复）。"""

    def __init__(self, on_trigger, hotkey="F8"):
        self._on_trigger = on_trigger
        self._hotkey = hotkey
        self._target = _KEY_MAP.get(hotkey, keyboard.Key.f8)
        self._down = False
        self._listener = None
        self.paused = False        # 录入按键时暂停，避免热键误触发

    def start(self):
        if self._listener is not None:
            return
        self._listener = keyboard.Listener(
            on_press=self._on_press, on_release=self._on_release)
        self._listener.daemon = True
        self._listener.start()

    def stop(self):
        if self._listener is not None:
            self._listener.stop()
            self._listener = None

    def set_hotkey(self, name):
        self._hotkey = name
        self._target = _KEY_MAP.get(name, keyboard.Key.f8)
        self._down = False

    @property
    def hotkey(self):
        return self._hotkey

    def _on_press(self, key):
        if self.paused:
            return
        if key == self._target and not self._down:
            self._down = True
            try:
                self._on_trigger()
            except Exception:
                pass

    def _on_release(self, key):
        if key == self._target:
            self._down = False

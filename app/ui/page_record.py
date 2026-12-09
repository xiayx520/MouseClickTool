"""鼠标录制页面。"""

import time
import tkinter as tk

from .. import theme
from ..widgets import ActionBar, ToggleSwitch, big_record
from .common import PAD_X, WHITE

ICON_COLOR = "#C9D6D0"


class RecordPage(tk.Frame):
    """录制鼠标轨迹并保存为宏。"""

    def __init__(self, master, app):
        super().__init__(master, bg=WHITE)
        self.app = app
        self._last_key = None
        self._saved_name = None
        self._window_info = {}

        # 顶部：记录移动轨迹 / 记录键盘操作 开关
        top = tk.Frame(self, bg=WHITE)
        top.pack(fill="x", padx=theme.px(PAD_X), pady=(theme.px(18), 0))
        tk.Label(top, text="记录键盘操作", bg=WHITE,
                 fg=theme.COLORS["text_muted"], font=theme.font(10)).pack(
            side="right", padx=(0, theme.px(8)))
        self.key_switch = ToggleSwitch(top, value=app.settings.get("record_keys", True),
                                       command=self._on_key_switch)
        self.key_switch.pack(side="right", padx=(0, theme.px(18)))
        tk.Label(top, text="记录移动轨迹", bg=WHITE,
                 fg=theme.COLORS["text_muted"], font=theme.font(10)).pack(
            side="right", padx=(0, theme.px(8)))
        self.switch = ToggleSwitch(top, value=app.settings["record_moves"],
                                   command=self._on_switch)
        self.switch.pack(side="right")

        # 中部：大图标 + 状态文字
        center = tk.Frame(self, bg=WHITE)
        center.pack(fill="both", expand=True)
        self.icon = tk.Canvas(center, width=theme.px(200), height=theme.px(170), bg=WHITE,
                              highlightthickness=0, bd=0)
        self.icon.pack(pady=(theme.px(10), theme.px(6)))
        self.status = tk.Label(center, text="", bg=WHITE,
                               fg=theme.COLORS["text_muted"], font=theme.font(11))
        self.status.pack()
        self._draw_icon(False)

        # 底部操作条
        bar_wrap = tk.Frame(self, bg=WHITE)
        bar_wrap.pack(side="bottom", fill="x", padx=theme.px(PAD_X), pady=(0, theme.px(26)))
        self.bar = ActionBar(bar_wrap, command=self.handle_hotkey)
        self.bar.pack()

        self._on_switch(app.settings["record_moves"])

    # ------------------------------------------------------------ 内部
    def _on_switch(self, value):
        self.app.recorder.record_moves = value
        self.app.settings["record_moves"] = value
        self.app.save_settings()

    def _on_key_switch(self, value):
        self.app.recorder.record_keys = value
        self.app.settings["record_keys"] = value
        self.app.save_settings()

    def _draw_icon(self, recording):
        self.icon.delete("all")
        color = theme.COLORS["accent"] if recording else ICON_COLOR
        big_record(self.icon, theme.px(100), theme.px(85), theme.px(130), color)

    # ------------------------------------------------------------ 页面接口
    def on_show(self):
        self.tick()

    def handle_hotkey(self):
        recorder = self.app.recorder
        if recorder.recording:
            events = list(recorder.events)
            recorder.stop()
            self._finish(events)
        else:
            self.app.stop_other_engines(except_="record")
            recorder.record_moves = self.switch.value
            recorder.record_keys = self.key_switch.value
            self._saved_name = None
            self._window_info = self.app.window_info_for_save()
            recorder.start()
        self.tick()

    def _finish(self, events):
        if not events:
            self._saved_name = None
            return
        name = "录制_" + time.strftime("%Y%m%d_%H%M%S")
        duration = events[-1]["t"] if events else 0
        self.app.store.add(name, events, duration, **self._window_info)
        self._saved_name = name
        self.app.macro_page.reload()

    def tick(self):
        recorder = self.app.recorder
        recording = recorder.recording
        count = len(recorder.events)
        key_count = sum(1 for e in recorder.events
                        if e.get("type") == "key" and e.get("pressed"))
        key = (recording, count, key_count, self._saved_name)
        if key == self._last_key:
            return
        self._last_key = key
        self._draw_icon(recording)

        if recording:
            self.status.config(
                text="正在录制…  已记录 %d 个动作（含 %d 次按键）" % (count, key_count),
                fg=theme.COLORS["accent"])
        elif self._saved_name:
            self.status.config(
                text="录制完成，已保存宏「%s」（共 %d 个动作）" % (self._saved_name, count),
                fg=theme.COLORS["primary"])
        else:
            self.status.config(text="没有已录制记录，按下面的提示开始录制吧",
                               fg=theme.COLORS["text_muted"])

        hotkey = self.app.hotkey_display()
        if recording:
            segments = [
                {"text": "按 "},
                {"chip": hotkey, "color": theme.COLORS["accent"]},
                {"text": " 键停止 "},
                {"text": "录制", "color": theme.COLORS["accent"]},
                {"text": "（已记录 %d 个动作）" % count},
            ]
        else:
            segments = [
                {"text": "按 "},
                {"chip": hotkey, "color": theme.COLORS["accent"]},
                {"text": " 键开始 "},
                {"text": "录制", "color": theme.COLORS["accent"]},
            ]
        self.bar.set_segments(segments)

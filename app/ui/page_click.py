"""鼠标连点页面。"""

import tkinter as tk

from .. import theme
from ..engine import BUTTON_LABELS, interval_from_settings
from ..hotkeys import HOTKEY_CHOICES
from ..widgets import ActionBar, RadioChip
from .common import PAD_X, WHITE, form_label, make_combobox

FREQ_OPTIONS = ["1次/秒", "5次/秒", "10次/秒", "20次/秒", "50次/秒", "100次/秒", "自定义模式"]
UNIT_OPTIONS = ["秒/次", "次/秒"]


class ClickPage(tk.Frame):
    """连点设置页：点击类型、频率、全局热键。"""

    def __init__(self, master, app):
        super().__init__(master, bg=WHITE)
        self.app = app
        settings = app.settings
        self._last_key = None

        body = tk.Frame(self, bg=WHITE)
        body.pack(fill="both", expand=True, padx=theme.px(PAD_X), pady=(theme.px(30), 0))
        body.grid_columnconfigure(1, weight=1)

        # 点击类型
        form_label(body, "鼠标点击类型：", 0)
        chips = tk.Frame(body, bg=WHITE)
        chips.grid(row=0, column=1, sticky="w")
        self.var_button = tk.StringVar(value=settings["click_button"])
        for text, value in (("左键", "left"), ("中键", "middle"), ("右键", "right")):
            RadioChip(chips, text, value, self.var_button).pack(
                side="left", padx=(0, theme.px(20)))
        self.var_button.trace_add("write", lambda *a: self._apply(settings=True))

        # 点击频率
        form_label(body, "鼠标点击频率：", 1)
        freq_wrap = tk.Frame(body, bg=WHITE)
        freq_wrap.grid(row=1, column=1, sticky="w")
        self.cmb_freq = make_combobox(freq_wrap, FREQ_OPTIONS, width=18)
        self.cmb_freq.set(settings["frequency"])
        self.cmb_freq.pack(side="left")
        self.cmb_freq.bind("<<ComboboxSelected>>", lambda e: self._on_freq_change())

        self.custom_frame = tk.Frame(freq_wrap, bg=WHITE)
        self.entry_custom = tk.Entry(self.custom_frame, width=7, font=theme.font(11),
                                     relief="flat", bg=theme.COLORS["surface"],
                                     fg=theme.COLORS["text"], justify="center",
                                     highlightthickness=1,
                                     highlightbackground=theme.COLORS["border"],
                                     highlightcolor=theme.COLORS["primary"])
        self.entry_custom.insert(0, settings["custom_value"])
        self.entry_custom.pack(side="left", padx=(theme.px(10), theme.px(6)), ipady=theme.px(4))
        self.cmb_unit = make_combobox(self.custom_frame, UNIT_OPTIONS, width=5)
        self.cmb_unit.set(settings["custom_unit"])
        self.cmb_unit.pack(side="left")
        self.cmb_unit.bind("<<ComboboxSelected>>", lambda e: self._apply(settings=True))
        self.entry_custom.bind("<KeyRelease>", lambda e: self._apply(settings=True))

        # 全局热键
        form_label(body, "启停全局热键：", 2)
        self.cmb_hotkey = make_combobox(body, HOTKEY_CHOICES, width=18)
        self.cmb_hotkey.set(settings["hotkey"])
        self.cmb_hotkey.grid(row=2, column=1, sticky="w")
        self.cmb_hotkey.bind("<<ComboboxSelected>>", lambda e: self._on_hotkey_change())

        # 底部操作条
        bar_wrap = tk.Frame(self, bg=WHITE)
        bar_wrap.pack(side="bottom", fill="x", padx=theme.px(PAD_X), pady=(0, theme.px(26)))
        self.bar = ActionBar(bar_wrap, command=self.handle_hotkey, badge="超级连点")
        self.bar.pack()
        self.bar.draw_badge()

        self._on_freq_change()
        self._apply()

    # ------------------------------------------------------------ 交互
    def _on_freq_change(self):
        if self.cmb_freq.get() == "自定义模式":
            self.custom_frame.pack(side="left")
        else:
            self.custom_frame.pack_forget()
        self._apply(settings=True)

    def _on_hotkey_change(self):
        hotkey = self.cmb_hotkey.get()
        self.app.set_hotkey(hotkey)
        self.app.settings["hotkey"] = hotkey
        self.app.save_settings()
        self.tick()

    def _input_interval(self):
        return interval_from_settings(self.cmb_freq.get(), self.entry_custom.get(),
                                      self.cmb_unit.get())

    def _apply(self, settings=False):
        self.app.clicker.configure(button=self.var_button.get(),
                                   interval=self._input_interval())
        if settings:
            s = self.app.settings
            s["click_button"] = self.var_button.get()
            s["frequency"] = self.cmb_freq.get()
            s["custom_value"] = self.entry_custom.get()
            s["custom_unit"] = self.cmb_unit.get()
            self.app.save_settings()
            self.tick()

    # ------------------------------------------------------------ 页面接口
    def on_show(self):
        self.tick()

    def handle_hotkey(self):
        self._apply(settings=True)
        self.app.stop_other_engines(except_="click")
        self.app.clicker.toggle()

    def tick(self):
        running = self.app.clicker.running
        key = (running, self.app.clicker.click_count,
               self.app.hotkey_display(), self.var_button.get())
        if key == self._last_key:
            return
        self._last_key = key
        hotkey = self.app.hotkey_display()
        button = BUTTON_LABELS.get(self.var_button.get(), "左键")
        if running:
            segments = [
                {"text": "按 "},
                {"chip": hotkey, "color": theme.COLORS["accent"]},
                {"text": " 键停止 连点（已点击 "},
                {"text": str(self.app.clicker.click_count), "color": theme.COLORS["accent"]},
                {"text": " 次）"},
            ]
        else:
            segments = [
                {"text": "按 "},
                {"chip": hotkey, "color": theme.COLORS["accent"]},
                {"text": " 键开始 "},
                {"text": button, "color": theme.COLORS["accent"]},
                {"text": " 连点"},
            ]
        self.bar.set_segments(segments)

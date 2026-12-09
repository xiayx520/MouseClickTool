"""鼠标连点页面。"""

import tkinter as tk
from tkinter import messagebox

from .. import theme
from ..engine import BUTTON_LABELS, interval_from_settings
from ..hotkeys import HOTKEY_CHOICES
from ..widgets import ActionBar, RadioChip, ToggleSwitch
from .common import PAD_X, WHITE, form_label, make_combobox
from .region_picker import PointPicker

FREQ_OPTIONS = ["1次/秒", "5次/秒", "10次/秒", "20次/秒", "50次/秒", "100次/秒", "自定义模式"]
UNIT_OPTIONS = ["秒/次", "次/秒"]


def _safe_int(text, default=0):
    try:
        return int(float(str(text).strip()))
    except (TypeError, ValueError):
        return default


def _safe_float(text, default=0.0):
    try:
        return float(str(text).strip())
    except (TypeError, ValueError):
        return default


class ClickPage(tk.Frame):
    """连点设置页：点击类型、频率、热键与连点增强选项。"""

    def __init__(self, master, app):
        super().__init__(master, bg=WHITE)
        self.app = app
        settings = app.settings
        self._last_key = None

        body = tk.Frame(self, bg=WHITE)
        body.pack(fill="both", expand=True, padx=theme.px(PAD_X), pady=(theme.px(24), 0))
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
        self.entry_custom.pack(side="left", padx=(theme.px(10), theme.px(6)),
                               ipady=theme.px(4))
        self.cmb_unit = make_combobox(self.custom_frame, UNIT_OPTIONS, width=5)
        self.cmb_unit.set(settings["custom_unit"])
        self.cmb_unit.pack(side="left")
        self.cmb_unit.bind("<<ComboboxSelected>>", lambda e: self._apply(settings=True))
        self.entry_custom.bind("<KeyRelease>", lambda e: self._apply(settings=True))

        # 启停热键
        form_label(body, "启停全局热键：", 2)
        self.cmb_hotkey = make_combobox(body, HOTKEY_CHOICES, width=18)
        self.cmb_hotkey.set(settings["hotkey"])
        self.cmb_hotkey.grid(row=2, column=1, sticky="w")
        self.cmb_hotkey.bind("<<ComboboxSelected>>", lambda e: self._on_hotkey_change())

        # 急停热键
        form_label(body, "一键急停热键：", 3)
        stop_wrap = tk.Frame(body, bg=WHITE)
        stop_wrap.grid(row=3, column=1, sticky="w")
        self.cmb_stop_hotkey = make_combobox(stop_wrap, HOTKEY_CHOICES, width=18)
        self.cmb_stop_hotkey.set(settings.get("stop_hotkey", "F9"))
        self.cmb_stop_hotkey.pack(side="left")
        self.cmb_stop_hotkey.bind("<<ComboboxSelected>>",
                                  lambda e: self._on_stop_hotkey_change())
        tk.Label(stop_wrap, text="随时停止连点 / 录制 / 回放", bg=WHITE,
                 fg=theme.COLORS["text_muted"], font=theme.font(9)).pack(
            side="left", padx=(theme.px(8), 0))

        # 次数上限 / 开始倒计时
        form_label(body, "点击次数上限：", 4)
        row4 = tk.Frame(body, bg=WHITE)
        row4.grid(row=4, column=1, sticky="w")
        self.entry_limit = self._small_entry(row4, settings.get("click_limit", 0), 5)
        tk.Label(row4, text="次（0 = 不限）", bg=WHITE, fg=theme.COLORS["text_muted"],
                 font=theme.font(9)).pack(side="left", padx=(0, theme.px(18)))
        tk.Label(row4, text="开始倒计时：", bg=WHITE, fg=theme.COLORS["text_muted"],
                 font=theme.font(9)).pack(side="left")
        self.entry_delay = self._small_entry(row4, settings.get("click_delay", 0), 5)
        tk.Label(row4, text="秒", bg=WHITE, fg=theme.COLORS["text_muted"],
                 font=theme.font(9)).pack(side="left")

        # 随机间隔 / 按住时长 / 双击
        form_label(body, "间隔随机浮动：", 5)
        row5 = tk.Frame(body, bg=WHITE)
        row5.grid(row=5, column=1, sticky="w")
        self.entry_jitter = self._small_entry(row5, settings.get("click_jitter", 0), 5)
        tk.Label(row5, text="± %", bg=WHITE, fg=theme.COLORS["text_muted"],
                 font=theme.font(9)).pack(side="left", padx=(0, theme.px(18)))
        tk.Label(row5, text="按住时长：", bg=WHITE, fg=theme.COLORS["text_muted"],
                 font=theme.font(9)).pack(side="left")
        self.entry_hold = self._small_entry(row5, settings.get("click_hold", 0), 5)
        tk.Label(row5, text="秒", bg=WHITE, fg=theme.COLORS["text_muted"],
                 font=theme.font(9)).pack(side="left", padx=(0, theme.px(14)))
        self.switch_double = ToggleSwitch(
            row5, value=settings.get("click_double", False),
            command=lambda v: self._apply(settings=True))
        self.switch_double.pack(side="left")
        tk.Label(row5, text="双击", bg=WHITE, fg=theme.COLORS["text_muted"],
                 font=theme.font(9)).pack(side="left", padx=(theme.px(4), 0))

        # 固定坐标连点
        form_label(body, "固定坐标连点：", 6)
        row6 = tk.Frame(body, bg=WHITE)
        row6.grid(row=6, column=1, sticky="w")
        self.switch_fixed = ToggleSwitch(
            row6, value=settings.get("click_fixed", False),
            command=lambda v: self._apply(settings=True))
        self.switch_fixed.pack(side="left", padx=(0, theme.px(12)))
        tk.Label(row6, text="X：", bg=WHITE, fg=theme.COLORS["text_muted"],
                 font=theme.font(9)).pack(side="left")
        self.entry_x = self._small_entry(row6, settings.get("click_x", 0), 6)
        tk.Label(row6, text="Y：", bg=WHITE, fg=theme.COLORS["text_muted"],
                 font=theme.font(9)).pack(side="left")
        self.entry_y = self._small_entry(row6, settings.get("click_y", 0), 6)
        pick_btn = tk.Button(row6, text="拾取坐标", command=self._pick_point,
                             bg="#EAF7F0", fg=theme.COLORS["primary"],
                             activebackground="#D7EFE3", relief="flat", bd=0,
                             font=theme.font(9), padx=theme.px(8), pady=theme.px(2),
                             cursor="hand2")
        pick_btn.pack(side="left", padx=(theme.px(4), 0))

        # 底部操作条
        bar_wrap = tk.Frame(self, bg=WHITE)
        bar_wrap.pack(side="bottom", fill="x", padx=theme.px(PAD_X),
                      pady=(0, theme.px(26)))
        self.bar = ActionBar(bar_wrap, command=self.handle_hotkey, badge="超级连点")
        self.bar.pack()
        self.bar.draw_badge()

        self._on_freq_change()
        self._apply()

    # ------------------------------------------------------------ 交互
    def _small_entry(self, parent, value, width):
        entry = tk.Entry(parent, width=width, font=theme.font(10), relief="flat",
                         bg=theme.COLORS["surface"], fg=theme.COLORS["text"],
                         justify="center", highlightthickness=1,
                         highlightbackground=theme.COLORS["border"],
                         highlightcolor=theme.COLORS["primary"])
        entry.insert(0, str(value))
        entry.pack(side="left", padx=(0, theme.px(4)), ipady=theme.px(3))
        entry.bind("<KeyRelease>", lambda e: self._apply(settings=True))
        return entry

    def _on_freq_change(self):
        if self.cmb_freq.get() == "自定义模式":
            self.custom_frame.pack(side="left")
        else:
            self.custom_frame.pack_forget()
        self._apply(settings=True)

    def _on_hotkey_change(self):
        hotkey = self.cmb_hotkey.get()
        if hotkey == self.app.stop_hotkey_display():
            messagebox.showwarning("热键冲突", "启停热键不能与急停热键相同。",
                                   parent=self.app.root)
            self.cmb_hotkey.set(self.app.hotkey_display())
            return
        self.app.set_hotkey(hotkey)
        self.app.settings["hotkey"] = hotkey
        self.app.save_settings()
        self.tick()

    def _on_stop_hotkey_change(self):
        hotkey = self.cmb_stop_hotkey.get()
        if hotkey == self.app.hotkey_display():
            messagebox.showwarning("热键冲突", "急停热键不能与启停热键相同。",
                                   parent=self.app.root)
            self.cmb_stop_hotkey.set(self.app.stop_hotkey_display())
            return
        self.app.set_stop_hotkey(hotkey)
        self.app.settings["stop_hotkey"] = hotkey
        self.app.save_settings()

    def _pick_point(self):
        PointPicker(self.app.root, on_done=self._after_pick_point)

    def _after_pick_point(self, x, y):
        self.entry_x.delete(0, "end")
        self.entry_x.insert(0, str(x))
        self.entry_y.delete(0, "end")
        self.entry_y.insert(0, str(y))
        self._apply(settings=True)

    def _input_interval(self):
        return interval_from_settings(self.cmb_freq.get(), self.entry_custom.get(),
                                      self.cmb_unit.get())

    def _apply(self, settings=False):
        limit = max(0, _safe_int(self.entry_limit.get(), 0))
        delay = max(0.0, _safe_float(self.entry_delay.get(), 0.0))
        jitter = max(0.0, min(90.0, _safe_float(self.entry_jitter.get(), 0.0)))
        hold = max(0.0, min(10.0, _safe_float(self.entry_hold.get(), 0.0)))
        x = _safe_int(self.entry_x.get(), 0)
        y = _safe_int(self.entry_y.get(), 0)
        self.app.clicker.configure(
            button=self.var_button.get(),
            interval=self._input_interval(),
            limit=limit,
            start_delay=delay,
            jitter=jitter / 100.0,
            fixed=self.switch_fixed.value,
            x=x,
            y=y,
            hold=hold,
            double=self.switch_double.value,
        )
        if settings:
            s = self.app.settings
            s["click_button"] = self.var_button.get()
            s["frequency"] = self.cmb_freq.get()
            s["custom_value"] = self.entry_custom.get()
            s["custom_unit"] = self.cmb_unit.get()
            s["click_limit"] = limit
            s["click_delay"] = delay
            s["click_jitter"] = jitter
            s["click_fixed"] = self.switch_fixed.value
            s["click_x"] = x
            s["click_y"] = y
            s["click_hold"] = hold
            s["click_double"] = self.switch_double.value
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
        count = self.app.clicker.click_count
        countdown = round(self.app.clicker.countdown, 1)
        limit = self.app.clicker.limit
        key = (running, count, countdown, limit, self.app.hotkey_display(),
               self.var_button.get())
        if key == self._last_key:
            return
        self._last_key = key
        hotkey = self.app.hotkey_display()
        button = BUTTON_LABELS.get(self.var_button.get(), "左键")
        if running and countdown > 0:
            segments = [
                {"text": "按 "},
                {"chip": hotkey, "color": theme.COLORS["accent"]},
                {"text": " 键可取消 · "},
                {"text": "%.1f 秒" % countdown, "color": theme.COLORS["accent"]},
                {"text": " 后开始连点"},
            ]
        elif running:
            if limit:
                count_text = "%d / %d" % (count, limit)
            else:
                count_text = str(count)
            segments = [
                {"text": "按 "},
                {"chip": hotkey, "color": theme.COLORS["accent"]},
                {"text": " 键停止 连点（已点击 "},
                {"text": count_text, "color": theme.COLORS["accent"]},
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

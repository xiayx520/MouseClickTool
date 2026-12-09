"""窗口绑定设置：选择目标窗口，并让脚本/录制坐标跟随窗口移动。"""

import tkinter as tk
from tkinter import messagebox

from .. import theme, win_utils
from ..widgets import RoundedButton, ToggleSwitch
from .common import WHITE, make_combobox


class WindowBindDialog:
    """窗口绑定设置对话框。on_saved 在保存成功后调用。"""

    def __init__(self, app, on_saved=None):
        self.app = app
        self.on_saved = on_saved
        settings = app.settings

        self.top = tk.Toplevel(app.root)
        self.top.title("窗口绑定")
        self.top.configure(bg=WHITE)
        self.top.transient(app.root)
        self.top.resizable(False, False)
        self.top.geometry("%dx%d" % (theme.px(620), theme.px(330)))

        wrap = tk.Frame(self.top, bg=WHITE)
        wrap.pack(fill="both", expand=True, padx=theme.px(20), pady=theme.px(16))
        wrap.grid_columnconfigure(1, weight=1)

        tk.Label(wrap, text="窗口绑定", bg=WHITE, fg=theme.COLORS["primary"],
                 font=theme.font(12, True)).grid(row=0, column=0, columnspan=3,
                                                 sticky="w", pady=(0, theme.px(10)))
        tk.Label(wrap, text="启用后，录制 / 脚本中的鼠标坐标会跟随目标窗口移动，"
                            "不再因窗口位置变化而错位。", bg=WHITE,
                 fg=theme.COLORS["text_muted"], font=theme.font(9), anchor="w",
                 justify="left", wraplength=theme.px(500)).grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(0, theme.px(12)))

        tk.Label(wrap, text="启用窗口绑定：", bg=WHITE, fg=theme.COLORS["text"],
                 font=theme.font(10), anchor="e").grid(
            row=2, column=0, sticky="e", padx=(0, theme.px(8)), pady=theme.px(6))
        self.switch = ToggleSwitch(wrap, value=bool(settings.get("bind_window")),
                                   canvas_bg=WHITE)
        self.switch.grid(row=2, column=1, sticky="w", pady=theme.px(6))

        tk.Label(wrap, text="目标窗口：", bg=WHITE, fg=theme.COLORS["text"],
                 font=theme.font(10), anchor="e").grid(
            row=3, column=0, sticky="e", padx=(0, theme.px(8)), pady=theme.px(6))
        row3 = tk.Frame(wrap, bg=WHITE)
        row3.grid(row=3, column=1, columnspan=2, sticky="we", pady=theme.px(6))
        self.cmb = make_combobox(row3, [], width=28, font_size=10)
        self.cmb.pack(side="left", fill="x", expand=True)
        self.cmb.bind("<<ComboboxSelected>>", lambda e: self._update_status())
        RoundedButton(row3, "刷新", command=self._refresh, width=56, height=28,
                      radius=7, bg="#8FA79C", canvas_bg=WHITE).pack(
            side="left", padx=(theme.px(6), 0))

        self.status_label = tk.Label(wrap, text="", bg=WHITE,
                                     fg=theme.COLORS["text_muted"],
                                     font=theme.font(9), anchor="w")
        self.status_label.grid(row=4, column=1, columnspan=2, sticky="w",
                               pady=(0, theme.px(6)))

        tk.Label(wrap, text="仅当目标窗口在前台时执行：", bg=WHITE,
                 fg=theme.COLORS["text"], font=theme.font(10), anchor="e").grid(
            row=5, column=0, sticky="e", padx=(0, theme.px(8)), pady=theme.px(6))
        self.fg_switch = ToggleSwitch(
            wrap, value=bool(settings.get("window_require_foreground", True)),
            canvas_bg=WHITE)
        self.fg_switch.grid(row=5, column=1, sticky="w", pady=theme.px(6))

        tk.Label(wrap, text="提示：首次播放某个宏/脚本时，会以目标窗口当前位置作为坐标基准；"
                            "之后窗口移动，回放会自动补偿偏移。",
                 bg=WHITE, fg=theme.COLORS["text_muted"], font=theme.font(8),
                 anchor="w", justify="left", wraplength=theme.px(500)).grid(
            row=6, column=0, columnspan=3, sticky="w", pady=(theme.px(8), 0))

        btns = tk.Frame(wrap, bg=WHITE)
        btns.grid(row=7, column=0, columnspan=3, sticky="e", pady=(theme.px(16), 0))
        RoundedButton(btns, "取消", command=self.top.destroy, width=70, height=30,
                      radius=7, bg="#8FA79C", canvas_bg=WHITE).pack(
            side="right", padx=(theme.px(6), 0))
        RoundedButton(btns, "保存", command=self._save, width=70, height=30,
                      radius=7).pack(side="right")

        self._refresh()
        self._center()
        self.top.grab_set()
        self.top.focus_force()

    def _center(self):
        self.top.update_idletasks()
        w, h = self.top.winfo_width(), self.top.winfo_height()
        x = self.app.root.winfo_x() + (self.app.root.winfo_width() - w) // 2
        y = self.app.root.winfo_y() + (self.app.root.winfo_height() - h) // 3
        self.top.geometry("+%d+%d" % (max(0, x), max(0, y)))

    def _refresh(self):
        entries = []
        seen = set()
        skip_classes = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                        "Windows.UI.Core.CoreWindow",
                        "ApplicationManager_ImmersiveShellWindow"}
        skip_titles = {"Program Manager", "Microsoft Text Input Application",
                       "NVIDIA GeForce Overlay", "no_active_wnd"}
        for hwnd, title in win_utils.list_windows():
            if title in seen or title in skip_titles:
                continue
            seen.add(title)
            if win_utils.window_class(hwnd) in skip_classes:
                continue
            width, height = win_utils.client_size(hwnd)
            if width < 80 or height < 40:      # 过滤输入法/系统小窗口
                continue
            entries.append((width * height, title))
        entries.sort(reverse=True)             # 大窗口（通常是游戏/浏览器）排前面
        titles = [title for _area, title in entries]
        current = self.cmb.get().strip() or str(
            self.app.settings.get("window_title", "")).strip()
        if current and current not in titles:
            titles.insert(0, current)
        self.cmb["values"] = titles
        if current in titles:
            self.cmb.set(current)
        else:
            self.cmb.set("")
        self._update_status()

    def _update_status(self):
        title = self.cmb.get().strip()
        if not title:
            self.status_label.config(text="未选择窗口", fg=theme.COLORS["text_muted"])
            return
        hwnd = win_utils.find_window(title)
        if not hwnd:
            self.status_label.config(text="窗口未找到（可能已关闭）",
                                     fg=theme.COLORS["danger"])
            return
        origin = win_utils.client_origin(hwnd)
        if origin is None:
            self.status_label.config(text="窗口已最小化", fg=theme.COLORS["danger"])
            return
        self.status_label.config(text="客户区左上角：(%d, %d)" % origin,
                                 fg=theme.COLORS["text_muted"])

    def _save(self):
        enabled = self.switch.value
        title = self.cmb.get().strip()
        if enabled:
            if not title:
                messagebox.showwarning("窗口绑定", "请先选择目标窗口。", parent=self.top)
                return
            hwnd = win_utils.find_window(title)
            if not hwnd:
                messagebox.showwarning("窗口绑定", "未找到目标窗口，请刷新后重新选择。",
                                       parent=self.top)
                return
            if win_utils.client_origin(hwnd) is None:
                messagebox.showwarning("窗口绑定", "目标窗口已最小化，请恢复后重试。",
                                       parent=self.top)
                return
        settings = self.app.settings
        settings["bind_window"] = enabled
        settings["window_title"] = title
        settings["window_require_foreground"] = self.fg_switch.value
        self.app.save_settings()
        if self.on_saved:
            self.on_saved()
        self.top.destroy()

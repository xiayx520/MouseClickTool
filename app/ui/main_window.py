"""主窗口：无边框窗口、顶部导航、页面切换、托盘与引擎调度。"""

import queue
import time
import tkinter as tk
from tkinter import messagebox

from .. import config, theme
from ..engine import ClickEngine, MacroPlayer, MouseRecorder
from ..hotkeys import HotkeyManager
from ..models import MacroStore
from ..tray import Tray
from ..widgets import IconButton, NavTab, big_mouse, draw_round_rect
from .page_click import ClickPage
from .page_macro import MacroPage
from .page_record import RecordPage
from .page_script import ScriptPage

WIDTH, HEIGHT = 760, 580
TOPBAR_H = 56


class App:
    """连点器主应用。"""

    def __init__(self, selftest=False):
        self.selftest = selftest
        self.settings = config.load_settings()
        self.store = MacroStore()
        self.queue = queue.Queue()
        self._drag_offset = None
        self._current_page = None
        self._status_text = None
        self._last_error = ""
        self._last_error_at = 0.0

        theme.enable_dpi_awareness()
        self.root = tk.Tk()
        theme.init_scale(self.root)
        self.root.title(config.APP_NAME)
        self.root.overrideredirect(True)
        self.root.resizable(False, False)
        self.root.configure(bg=theme.COLORS["primary"])
        theme.setup_ttk(self.root)
        self._center_window()
        if self.settings.get("always_on_top"):
            self.root.attributes("-topmost", True)
        self.root.protocol("WM_DELETE_WINDOW", self.quit)

        # 引擎
        self.clicker = ClickEngine(on_change=self._notify_state)
        self.recorder = MouseRecorder(on_change=self._notify_state)
        self.recorder.record_moves = self.settings["record_moves"]
        self.recorder.record_keys = self.settings.get("record_keys", True)
        self.recorder.ignore_key = str(self.settings.get("hotkey", "F8")).lower()
        self.clicker.configure(button=self.settings["click_button"])
        self.player = MacroPlayer(on_change=self._notify_state,
                                  on_error=self._notify_error)
        self.hotkeys = HotkeyManager(self._on_hotkey, self.settings["hotkey"])
        self.tray = None

        self._build_topbar()
        self._build_nav()
        self._build_pages()
        self._select(0)

        if not selftest:
            self.hotkeys.start()
            self.tray = Tray(on_show=self._tray_show,
                             on_toggle_click=self._tray_toggle_click,
                             on_quit=self._tray_quit)
            self.tray.run()

        self.root.after(150, self.root.focus_force)
        self.root.after(90, self._poll)

    # ------------------------------------------------------------ 窗口
    def _center_window(self):
        self.root.update_idletasks()
        width, height = theme.px(WIDTH), theme.px(HEIGHT)
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        x = (screen_w - width) // 2
        y = (screen_h - height) // 3
        self.root.geometry("%dx%d+%d+%d" % (width, height, x, y))

    def _build_topbar(self):
        top = tk.Frame(self.root, bg=theme.COLORS["primary"], height=theme.px(TOPBAR_H))
        top.pack(fill="x")
        top.pack_propagate(False)

        logo = tk.Canvas(top, width=theme.px(34), height=theme.px(34),
                         bg=theme.COLORS["primary"], highlightthickness=0, bd=0)
        draw_round_rect(logo, theme.px(2), theme.px(2), theme.px(32), theme.px(32),
                        theme.px(9), fill="#FFFFFF", outline="")
        big_mouse(logo, theme.px(17), theme.px(17), theme.px(22), theme.COLORS["primary"])
        logo.pack(side="left", padx=(theme.px(16), theme.px(8)), pady=theme.px(11))

        title = tk.Label(top, text=config.APP_NAME, bg=theme.COLORS["primary"],
                         fg="#FFFFFF", font=theme.font(14, True))
        title.pack(side="left", pady=(0, 1))
        version = tk.Label(top, text="v" + config.APP_VERSION, bg=theme.COLORS["primary"],
                           fg="#CDEBDC", font=theme.font(9))
        version.pack(side="left", padx=(theme.px(6), 0), pady=(3, 0))

        # 右侧窗口按钮
        close_btn = IconButton(top, "close", command=self.quit)
        close_btn.pack(side="right", padx=(theme.px(2), theme.px(12)), pady=theme.px(12))
        min_btn = IconButton(top, "min", command=self.hide_to_tray)
        min_btn.pack(side="right", padx=theme.px(2), pady=theme.px(12))
        self.pin_btn = IconButton(top, "pin", command=self._toggle_top,
                                  hover_bg=theme.COLORS["primary_dark"])
        self.pin_btn.pack(side="right", padx=theme.px(2), pady=theme.px(12))

        self.status_label = tk.Label(top, text="就绪", bg=theme.COLORS["primary"],
                                     fg="#EAF7F0", font=theme.font(10))
        self.status_label.pack(side="right", padx=theme.px(14))
        self.pin_btn.set_active(bool(self.settings.get("always_on_top")))

        # 拖动窗口
        for widget in (top, logo, title, version, self.status_label):
            widget.bind("<Button-1>", self._start_move)
            widget.bind("<B1-Motion>", self._on_move)

    def _build_nav(self):
        nav = tk.Frame(self.root, bg=theme.COLORS["nav_bg"], height=theme.px(48))
        nav.pack(fill="x")
        nav.pack_propagate(False)

        self.tabs = []
        for index, (text, kind) in enumerate(
                (("鼠标连点", "click"), ("鼠标录制", "record"), ("鼠标宏", "macro"),
                 ("脚本定制", "script"))):
            tab = NavTab(nav, text, kind,
                         command=lambda t, i=index: self._select(i))
            tab.pack(side="left", padx=(theme.px(14) if index == 0 else theme.px(6), 0))
            self.tabs.append(tab)

    def _build_pages(self):
        self.content = tk.Frame(self.root, bg=theme.COLORS["bg"])
        self.content.pack(fill="both", expand=True)

        self.click_page = ClickPage(self.content, self)
        self.record_page = RecordPage(self.content, self)
        self.macro_page = MacroPage(self.content, self)
        self.script_page = ScriptPage(self.content, self)
        self.pages = [self.click_page, self.record_page, self.macro_page, self.script_page]

    def _select(self, index):
        if self._current_page is not None:
            self._current_page.pack_forget()
        for i, tab in enumerate(self.tabs):
            tab.set_active(i == index)
        self._current_page = self.pages[index]
        self._current_page.pack(fill="both", expand=True)
        self._current_page.on_show()

    # ------------------------------------------------------------ 窗口操作
    def _start_move(self, event):
        self._drag_offset = (event.x_root - self.root.winfo_x(),
                             event.y_root - self.root.winfo_y())

    def _on_move(self, event):
        if not self._drag_offset:
            return
        x = event.x_root - self._drag_offset[0]
        y = event.y_root - self._drag_offset[1]
        self.root.geometry("+%d+%d" % (x, y))

    def _toggle_top(self):
        current = bool(self.settings.get("always_on_top"))
        self.settings["always_on_top"] = not current
        self.root.attributes("-topmost", not current)
        self.pin_btn.set_active(not current)
        self.save_settings()

    def hide_to_tray(self):
        self.root.withdraw()
        if self.tray:
            self.tray.notify(config.APP_NAME, "程序已最小化到托盘，按 F8 可继续启停")

    def _show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    # ------------------------------------------------------------ 托盘回调（非主线程）
    def _tray_show(self):
        self.queue.put(("show", None))

    def _tray_toggle_click(self):
        self.queue.put(("tray_toggle_click", None))

    def _tray_quit(self):
        self.queue.put(("quit", None))

    # ------------------------------------------------------------ 引擎协作
    def _notify_state(self):
        self.queue.put(("state", None))

    def _notify_error(self, message):
        self.queue.put(("error", message))

    def _on_hotkey(self):
        self.queue.put(("hotkey", None))

    def stop_other_engines(self, except_):
        if except_ != "click" and self.clicker.running:
            self.clicker.stop()
        if except_ != "record" and self.recorder.recording:
            self.recorder.stop()
        if except_ != "play" and self.player.running:
            self.player.stop()

    def set_hotkey(self, name):
        self.hotkeys.set_hotkey(name)
        self.recorder.ignore_key = str(name).lower()

    def hotkey_display(self):
        return self.settings.get("hotkey", "F8")

    def save_settings(self):
        config.save_settings(self.settings)

    # ------------------------------------------------------------ 事件循环
    def _poll(self):
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                self._handle_event(kind, payload)
        except queue.Empty:
            pass
        if self._current_page is not None:
            self._current_page.tick()
        self._update_status()
        self.root.after(90, self._poll)

    def _handle_event(self, kind, payload=None):
        if kind == "quit":
            self.quit()
        elif kind == "show":
            self._show_window()
        elif kind == "hotkey":
            if self._current_page:
                self._current_page.handle_hotkey()
        elif kind == "tray_toggle_click":
            self._show_window()
            self._select(0)
            self.click_page.handle_hotkey()
        elif kind == "error":
            self._show_error(payload)

    def _show_error(self, message):
        """显示脚本执行错误，同一错误短时间内只提示一次。"""
        if not message:
            return
        now = time.time()
        if message == self._last_error and now - self._last_error_at < 4.0:
            return
        self._last_error = message
        self._last_error_at = now
        messagebox.showerror("执行失败", message, parent=self.root)

    def _update_status(self):
        if self.clicker.running:
            text = "连点中 · 已点击 %d 次" % self.clicker.click_count
        elif self.recorder.recording:
            text = "录制中 · 已记录 %d 个动作" % len(self.recorder.events)
        elif self.player.running:
            text = "回放中 · %s" % self.player.current_name
        else:
            text = "就绪"
        if text != self._status_text:
            self._status_text = text
            self.status_label.config(text=text)

    # ------------------------------------------------------------ 退出
    def quit(self):
        try:
            self.clicker.stop()
            self.recorder.stop()
            self.player.stop()
            self.hotkeys.stop()
            if self.tray:
                self.tray.stop()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass


def run(selftest=False):
    """启动应用。selftest 用于自动化冒烟测试（自动关闭窗口）。"""
    app = App(selftest=selftest)
    if selftest:
        app.root.after(1500, app.quit)
    app.root.mainloop()
    return app

"""主窗口：无边框窗口、顶部导航、页面切换、托盘与引擎调度。"""

import os
import queue
import tempfile
import time
import traceback
import tkinter as tk
from tkinter import messagebox
from pathlib import Path

from .. import config, storage, theme, win_utils
from ..diagnostics import RunLogStore
from ..engine import ClickEngine, MacroPlayer, MouseRecorder
from ..hotkeys import HotkeyManager
from ..models import Macro, MacroStore
from ..tray import Tray
from ..version import SCHEMA_VERSION
from ..widgets import IconButton, NavTab, RoundedButton, big_mouse, draw_round_rect
from .common import make_combobox
from .page_click import ClickPage
from .page_macro import MacroPage
from .page_record import RecordPage
from .page_script import ScriptPage

WIDTH, HEIGHT = 760, 580
TOPBAR_H = 56
SPEED_OPTIONS = ["0.5x", "0.75x", "1x", "1.25x", "1.5x", "2x"]


class App:
    """连点器主应用。"""

    def __init__(self, selftest=False):
        self.selftest = selftest
        self.selftest_error = None
        self.queue = queue.Queue()
        self.log_store = RunLogStore()
        self._drag_offset = None
        self._current_page = None
        self._status_text = None
        self._last_error = ""
        self._last_error_at = 0.0
        self._startup_warnings = []
        self._selftest_ok = False

        theme.enable_dpi_awareness()
        self.root = tk.Tk()
        theme.init_scale(self.root)
        self.root.withdraw()

        debug_state, debug_warning = storage.load_debug_state()
        self.debug_state = debug_state
        if debug_warning:
            self._startup_warnings.append(debug_warning)

        # 先恢复/读取数据，再构建依赖设置的窗口与引擎
        self.settings = self._recover_and_load(
            "settings", lambda: config.load_settings())
        if self.settings.get("stop_hotkey") == self.settings.get("hotkey"):
            for name in ("F9", "12", "F11", "F10"):
                candidate = name if name.startswith("F") else "F" + name
                if candidate != self.settings.get("hotkey"):
                    self.settings["stop_hotkey"] = candidate
                    break
            self.save_settings()

        doc, warnings = self._recover_and_load(
            "macros", lambda: storage.load_macros_file())
        self.store = MacroStore(auto_load=False)
        self.store.macros = [Macro.from_dict(m) for m in doc.get("macros", [])]
        self.store.migration_warnings = list(warnings or [])
        if self.store.migration_warnings:
            self._startup_warnings.append(
                "旧数据已迁移，以下模板需要处理：\n" +
                "\n".join("· " + w for w in self.store.migration_warnings[:10]))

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
        self.clicker = ClickEngine(on_change=self._notify_state,
                                   on_error=self._notify_error)
        self.recorder = MouseRecorder(on_change=self._notify_state)
        self.recorder.record_moves = self.settings["record_moves"]
        self.recorder.record_keys = self.settings.get("record_keys", True)
        self._update_ignore_keys()
        self.clicker.configure(button=self.settings["click_button"])
        self.player = MacroPlayer(on_change=self._notify_state,
                                  on_error=self._notify_error,
                                  on_event=self._notify_run_event)
        self.player.speed = float(self.settings.get("playback_speed", 1.0))
        self.hotkeys = HotkeyManager(self._on_hotkey, self.settings["hotkey"])
        self.stop_hotkeys = HotkeyManager(self._on_stop_hotkey,
                                          self.settings.get("stop_hotkey", "F9"))
        self.tray = None

        self._build_topbar()
        self._build_nav()
        self._build_pages()
        self._select(0)
        self.root.deiconify()

        if not selftest:
            self.hotkeys.start()
            self.stop_hotkeys.start()
            self.tray = Tray(on_show=self._tray_show,
                             on_toggle_click=self._tray_toggle_click,
                             on_quit=self._tray_quit)
            self.tray.run()
            if self._startup_warnings:
                self.root.after(250, self._show_startup_warnings)

        self.root.after(150, self.root.focus_force)
        self.root.after(90, self._poll)

    # ------------------------------------------------------------ 启动恢复
    def _recover_and_load(self, kind, loader):
        while True:
            try:
                return loader()
            except storage.DataFileError as exc:
                if self.selftest:
                    raise
                from .recovery_dialog import RecoveryDialog, open_file_location
                path = config.MACROS_FILE if kind == "macros" else config.SETTINGS_FILE
                backups = storage.list_backups(path)
                action = RecoveryDialog(
                    self.root, kind, str(exc), path, backups).show()
                if action == "exit":
                    try:
                        self.root.destroy()
                    except tk.TclError:
                        pass
                    raise SystemExit(0)
                if action == "open":
                    open_file_location(path)
                    continue
                if action == "restore":
                    if not backups:
                        messagebox.showwarning(
                            "数据恢复", "没有可用的备份文件，请选择其他方式。",
                            parent=self.root)
                        continue
                    try:
                        storage.restore_backup(backups[0], path)
                    except Exception as restore_exc:
                        messagebox.showerror(
                            "数据恢复", "恢复备份失败：%s" % restore_exc,
                            parent=self.root)
                    continue
                if action == "empty":
                    try:
                        storage.quarantine_file(path)
                        if kind == "macros":
                            storage.reset_macros_file()
                        else:
                            storage.reset_settings_file()
                    except Exception as reset_exc:
                        messagebox.showerror(
                            "数据恢复", "清空损坏数据失败：%s" % reset_exc,
                            parent=self.root)
                    continue

    def _show_startup_warnings(self):
        messagebox.showwarning(
            "数据迁移提示",
            "已为旧版数据创建备份并升级格式，请注意以下事项：\n\n" +
            "\n".join(self._startup_warnings[:8]), parent=self.root)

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

        # 回放速度与暂停控制
        self.pause_btn = RoundedButton(top, "暂停", command=self._toggle_pause,
                                       width=52, height=26, radius=7,
                                       bg="#FFFFFF", fg=theme.COLORS["primary"],
                                       canvas_bg=theme.COLORS["primary"])
        self.pause_btn.pack(side="right", padx=(theme.px(4), theme.px(8)),
                            pady=theme.px(15))
        self.pause_btn.set_enabled(False)
        self.speed_box = make_combobox(top, SPEED_OPTIONS, width=5, font_size=9)
        self.speed_box.set("%gx" % float(self.settings.get("playback_speed", 1.0)))
        self.speed_box.pack(side="right", pady=theme.px(15))
        self.speed_box.bind("<<ComboboxSelected>>", lambda e: self._on_speed_change())
        tk.Label(top, text="速度", bg=theme.COLORS["primary"], fg="#EAF7F0",
                 font=theme.font(9)).pack(side="right", padx=(0, theme.px(4)))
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

    def _notify_run_event(self, event):
        self.queue.put(("run_event", event))

    def open_log_dialog(self):
        from .log_dialog import LogDialog
        LogDialog(self)

    def breakpoints_for(self, macro_id):
        return storage.get_breakpoints(self.debug_state, macro_id)

    def toggle_breakpoint(self, macro, path):
        points = self.breakpoints_for(macro.id)
        path = tuple(path)
        if path in points:
            points.discard(path)
        else:
            points.add(path)
        storage.set_breakpoints(self.debug_state, macro.id, points)
        try:
            storage.save_debug_state(self.debug_state)
        except storage.DataFileError as exc:
            self._show_error("保存断点失败：%s" % exc)
        return points

    def after_import(self, imported):
        if imported:
            first = imported[0]
            self.macro_page.selected_id = first.id
        self.macro_page.reload()
        if imported and imported[0].is_script:
            self.script_page.selected_id = imported[0].id
            self.script_page.selected_path = None
        self.script_page.reload()

    def _on_hotkey(self):
        self.queue.put(("hotkey", None))

    def _on_stop_hotkey(self):
        self.queue.put(("stop_all", None))

    def stop_all(self):
        """急停：停止连点、录制和回放。"""
        self.clicker.stop()
        self.recorder.stop()
        self.player.stop()

    def stop_other_engines(self, except_):
        if except_ != "click" and self.clicker.running:
            self.clicker.stop()
        if except_ != "record" and self.recorder.recording:
            self.recorder.stop()
        if except_ != "play" and self.player.running:
            self.player.stop()

    def set_hotkey(self, name):
        self.hotkeys.set_hotkey(name)
        self._update_ignore_keys(hotkey=name)

    def set_stop_hotkey(self, name):
        self.stop_hotkeys.set_hotkey(name)
        self._update_ignore_keys(stop=name)

    def _update_ignore_keys(self, hotkey=None, stop=None):
        hotkey = hotkey or self.settings.get("hotkey", "F8")
        stop = stop or self.settings.get("stop_hotkey", "F9")
        self.recorder.ignore_keys = {str(hotkey).lower(), str(stop).lower()}

    def hotkey_display(self):
        return self.settings.get("hotkey", "F8")

    def stop_hotkey_display(self):
        return self.settings.get("stop_hotkey", "F9")

    def save_settings(self):
        config.save_settings(self.settings)

    def _toggle_pause(self):
        if self.player.running:
            self.player.toggle_pause()
            self._update_status()

    def _on_speed_change(self):
        try:
            value = float(str(self.speed_box.get()).lower().rstrip("x"))
        except (TypeError, ValueError):
            value = 1.0
        value = max(0.5, min(2.0, value))
        self.player.speed = value
        self.settings["playback_speed"] = value
        self.save_settings()

    # ------------------------------------------------------------ 窗口绑定
    def current_window_info(self):
        """返回当前绑定窗口的 (标题, 客户区左上角)，未启用或找不到时返回 None。"""
        if not self.settings.get("bind_window"):
            return None
        title = str(self.settings.get("window_title", "")).strip()
        if not title:
            return None
        hwnd = win_utils.find_window(title)
        if not hwnd:
            return None
        origin = win_utils.client_origin(hwnd)
        if origin is None:
            return None
        return {"title": title, "x": origin[0], "y": origin[1]}

    def window_info_for_save(self):
        info = self.current_window_info()
        if not info:
            return {}
        return {"window_title": info["title"],
                "window_x": info["x"], "window_y": info["y"]}

    def build_binding(self, macro):
        """为一次回放计算窗口偏移；未启用窗口绑定时返回 None。"""
        if not self.settings.get("bind_window"):
            return None
        title = str(self.settings.get("window_title", "")).strip()
        if not title:
            raise RuntimeError("已启用窗口绑定，但还没有选择目标窗口。")
        hwnd = win_utils.find_window(title)
        if not hwnd:
            raise RuntimeError("未找到绑定的目标窗口「%s」，请重新选择窗口。" % title)
        origin = win_utils.client_origin(hwnd)
        if origin is None:
            raise RuntimeError("目标窗口「%s」当前已最小化，无法定位。" % title)
        anchor_invalid = not bool(getattr(macro, "window_anchor_valid", True))
        if anchor_invalid or macro.window_title != title:
            # 首次绑定、导入后的重新锚定，或目标窗口已变更：以当前位置为坐标基准
            macro.window_title = title
            macro.window_x, macro.window_y = origin
            macro.window_anchor_valid = True
            self.store.save()
        base_x, base_y = int(macro.window_x), int(macro.window_y)
        dx = origin[0] - base_x
        dy = origin[1] - base_y
        return {"hwnd": hwnd, "title": title, "dx": dx, "dy": dy,
                "base_x": base_x, "base_y": base_y,
                "require_foreground": bool(
                    self.settings.get("window_require_foreground", True))}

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
        elif kind == "run_event":
            self.log_store.ingest(payload)
        elif kind == "stop_all":
            self.stop_all()

    def _show_error(self, message):
        """显示执行错误，同一错误短时间内只提示一次；完整内容保留在运行日志。"""
        if not message:
            return
        now = time.time()
        if message == self._last_error and now - self._last_error_at < 4.0:
            return
        self._last_error = message
        self._last_error_at = now
        if not self.selftest:
            messagebox.showerror("执行失败", message, parent=self.root)

    def _update_status(self):
        if self.clicker.running:
            if self.clicker.countdown > 0:
                text = "倒计时 %.1f 秒后开始连点" % self.clicker.countdown
            elif self.clicker.limit:
                text = "连点中 · 已点击 %d / %d 次" % (
                    self.clicker.click_count, self.clicker.limit)
            else:
                text = "连点中 · 已点击 %d 次" % self.clicker.click_count
        elif self.recorder.recording:
            text = "录制中 · 已记录 %d 个动作" % len(self.recorder.events)
        elif self.player.running:
            prefix = "干跑" if self.player.mode == "dry_run" else "运行"
            if getattr(self.player, "waiting_window", False):
                text = "等待目标窗口激活…"
            elif getattr(self.player, "paused", False):
                reason = {"breakpoint": "断点", "step": "单步"}.get(
                    self.player.paused_reason, "")
                text = "已暂停%s · %s" % ("（%s）" % reason if reason else "",
                                          self.player.current_name)
            else:
                progress = (" · 第 %d 步" % self.player.step_count
                            if self.player.step_count else "")
                text = "%s中%s" % (prefix, progress)
        else:
            text = "就绪"
        self.pause_btn.set_enabled(self.player.running)
        self.pause_btn.set_text("继续" if self.player.running and self.player.paused
                                else "暂停")
        if text != self._status_text:
            self._status_text = text
            self.status_label.config(text=text)

    # ------------------------------------------------------------ 自检
    def selftest_check(self):
        """校验页面可构建、设置可读写、宏存储在隔离临时目录可往返。"""
        for index in range(len(self.pages)):
            self._select(index)
            self.root.update_idletasks()
        self._select(0)

        self.save_settings()
        loaded = config.load_settings()
        if loaded.get("hotkey") != self.settings.get("hotkey"):
            raise RuntimeError("settings roundtrip mismatch")
        if loaded.get("schema_version") != SCHEMA_VERSION:
            raise RuntimeError("settings schema_version mismatch")

        config.ensure_dir()
        with tempfile.TemporaryDirectory(prefix="selftest-", dir=str(config.DATA_DIR)) as tmp:
            path = Path(tmp) / "macros.json"
            storage.save_macros_document({"macros": []}, path=path, backup=False)
            doc, warnings = storage.load_macros_file(path, auto_migrate=False)
            if doc.get("schema_version") != SCHEMA_VERSION or doc.get("macros") != []:
                raise RuntimeError("macros roundtrip mismatch")
        probe = config.DATA_DIR / "selftest.json"
        storage.atomic_write_json(probe, {"ok": True})
        if storage.load_json_strict(probe) != {"ok": True}:
            raise RuntimeError("data directory is not writable")
        try:
            probe.unlink()
        except OSError:
            pass
        self.root.update_idletasks()
        return True

    # ------------------------------------------------------------ 退出
    def quit(self):
        try:
            self.clicker.stop()
            self.recorder.stop()
            self.player.stop()
            self.hotkeys.stop()
            self.stop_hotkeys.stop()
            if self.tray:
                self.tray.stop()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass


def run(selftest=False):
    """启动应用。selftest 用于自动化冒烟测试（用完即自动关闭）。"""
    app = App(selftest=selftest)
    if selftest:
        def finish():
            try:
                app.selftest_check()
                app._selftest_ok = True
            except Exception:
                app.selftest_error = traceback.format_exc()
            finally:
                app.quit()
        app.root.after(250, finish)
    app.root.mainloop()
    if selftest:
        if app.selftest_error:
            raise RuntimeError("selftest failed:\n" + app.selftest_error)
        if not app._selftest_ok:
            raise RuntimeError("selftest did not complete")
    return app

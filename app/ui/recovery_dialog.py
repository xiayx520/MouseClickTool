"""数据文件损坏时的恢复对话框。"""

import os
import tkinter as tk
from tkinter import messagebox

from .. import config, storage, theme
from .common import center_over


class RecoveryDialog:
    """让用户选择恢复备份、以空数据开始、打开位置或退出。"""

    def __init__(self, root, kind, message, path, backups):
        self.root = root
        self.kind = kind
        self.path = path
        self.backups = backups
        self.result = "exit"
        self.top = tk.Toplevel(root)
        self.top.title("数据恢复")
        self.top.configure(bg=theme.COLORS["bg"])
        self.top.transient(root)
        self.top.resizable(False, False)
        self.top.protocol("WM_DELETE_WINDOW", lambda: self._choose("exit"))

        label = "宏与脚本数据" if kind == "macros" else "设置数据"
        tk.Label(self.top, text="%s无法读取" % label, bg=theme.COLORS["bg"],
                 fg=theme.COLORS["text"], font=theme.font(12, True)).pack(
            anchor="w", padx=theme.px(22), pady=(theme.px(18), theme.px(8)))
        body = (message + "\n\n文件：%s\n可用备份：%d 份\n\n"
                "原文件不会被自动删除；选择“以空数据开始”前会先保存损坏副本。"
                % (path, len(backups)))
        tk.Label(self.top, text=body, bg=theme.COLORS["bg"],
                 fg=theme.COLORS["text_muted"], font=theme.font(10),
                 justify="left", wraplength=theme.px(520)).pack(
            anchor="w", padx=theme.px(22), pady=(0, theme.px(12)))

        btns = tk.Frame(self.top, bg=theme.COLORS["bg"])
        btns.pack(fill="x", padx=theme.px(22), pady=(0, theme.px(18)))
        self._button(btns, "恢复最近备份", lambda: self._choose("restore"),
                     primary=True, enabled=bool(backups)).pack(side="left")
        self._button(btns, "以空数据开始", lambda: self._choose("empty"),
                     primary=False).pack(side="left", padx=(theme.px(8), 0))
        self._button(btns, "打开文件位置", lambda: self._choose("open"),
                     primary=False).pack(side="left", padx=(theme.px(8), 0))
        self._button(btns, "退出", lambda: self._choose("exit"),
                     primary=False).pack(side="right")

        self.top.update_idletasks()
        center_over(self.top, root)
        self.top.grab_set()
        self.top.focus_force()

    def _button(self, parent, text, command, primary=False, enabled=True):
        bg = theme.COLORS["primary"] if primary else "#8FA79C"
        btn = tk.Button(parent, text=text, command=command, bg=bg, fg="#FFFFFF",
                        activebackground=bg, activeforeground="#FFFFFF",
                        relief="flat", bd=0, font=theme.font(10, True),
                        padx=theme.px(14), pady=theme.px(5), cursor="hand2")
        if not enabled:
            btn.configure(state="disabled", bg="#C7D2CC")
        return btn

    def _choose(self, action):
        self.result = action
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        self.top.destroy()

    def show(self):
        self.root.wait_window(self.top)
        return self.result


def open_file_location(path):
    try:
        folder = path.parent if path.parent.exists() else config.DATA_DIR
        config.ensure_dir()
        startfile = getattr(os, "startfile", None)
        if startfile:
            startfile(str(folder))
    except OSError as exc:
        messagebox.showerror("打开位置", str(exc))
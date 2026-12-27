"""运行日志查看与导出对话框。"""

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .. import theme
from ..diagnostics import RunLogStore
from .common import center_over


class LogDialog:
    """显示最近运行会话的完整事件，支持导出文本和 JSONL。"""

    def __init__(self, app):
        self.app = app
        self.store = app.log_store
        self._session = None
        self._session_ids = []

        self.top = tk.Toplevel(app.root)
        self.top.title("运行日志")
        self.top.configure(bg=theme.COLORS["bg"])
        self.top.transient(app.root)
        self.top.geometry("%dx%d" % (theme.px(780), theme.px(540)))
        self.top.minsize(theme.px(620), theme.px(380))

        header = tk.Frame(self.top, bg=theme.COLORS["bg"])
        header.pack(fill="x", padx=theme.px(16), pady=(theme.px(12), theme.px(6)))
        tk.Label(header, text="运行会话：", bg=theme.COLORS["bg"],
                 fg=theme.COLORS["text_muted"], font=theme.font(10)).pack(side="left")
        self.session_box = ttk.Combobox(header, values=[], state="readonly",
                                        width=38, font=theme.font(10))
        self.session_box.pack(side="left", padx=(0, theme.px(10)))
        self.session_box.bind("<<ComboboxSelected>>", lambda e: self._pick_session())
        self._button(header, "关闭", self.top.destroy, primary=False).pack(
            side="right", padx=(theme.px(6), 0))
        self._button(header, "导出 JSONL", self._export_jsonl).pack(
            side="right", padx=(theme.px(6), 0))
        self._button(header, "导出文本", self._export_text).pack(side="right")

        filter_bar = tk.Frame(self.top, bg=theme.COLORS["bg"])
        filter_bar.pack(fill="x", padx=theme.px(16), pady=(0, theme.px(6)))
        tk.Label(filter_bar, text="筛选：", bg=theme.COLORS["bg"],
                 fg=theme.COLORS["text_muted"], font=theme.font(9)).pack(side="left")
        self.filter_box = ttk.Combobox(
            filter_bar, values=["全部", "仅警告和错误", "仅错误"], state="readonly",
            width=16, font=theme.font(9))
        self.filter_box.current(0)
        self.filter_box.pack(side="left")
        self.filter_box.bind("<<ComboboxSelected>>", lambda e: self._render())
        self.info_label = tk.Label(filter_bar, text="", bg=theme.COLORS["bg"],
                                   fg=theme.COLORS["text_muted"], font=theme.font(9))
        self.info_label.pack(side="right")

        body = tk.Frame(self.top, bg=theme.COLORS["bg"])
        body.pack(fill="both", expand=True, padx=theme.px(16), pady=(0, theme.px(14)))
        self.text = tk.Text(body, wrap="word", bg="#10231B", fg="#DCEFE5",
                            insertbackground="#FFFFFF", relief="flat", bd=0,
                            font=theme.font(9), padx=theme.px(10), pady=theme.px(8))
        scroll = tk.Scrollbar(body, command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)

        self._reload_sessions()
        center_over(self.top, app.root)

    def _button(self, parent, text, command, primary=True):
        bg = theme.COLORS["primary"] if primary else "#8FA79C"
        return tk.Button(parent, text=text, command=command, bg=bg, fg="#FFFFFF",
                         activebackground=bg, activeforeground="#FFFFFF",
                         relief="flat", bd=0, font=theme.font(9, True),
                         padx=theme.px(10), pady=theme.px(4), cursor="hand2")

    def _reload_sessions(self):
        sessions = self.store.sessions
        self._session_ids = [s["run_id"] for s in sessions]
        labels = []
        for session in sessions:
            mode = "干跑" if session.get("mode") == "dry_run" else "运行"
            labels.append("%s · %s · %s" % (
                session.get("macro_name", "未命名"), mode, session.get("status", "")))
        self.session_box["values"] = labels
        if labels:
            self.session_box.current(0)
            self._session = sessions[0]
            self._render()
        else:
            self._session = None
            self.session_box.set("")
            self._show_empty("暂无运行日志。运行宏或脚本后，这里会记录每条命令的事件。")

    def _show_empty(self, message):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", message)
        self.text.configure(state="disabled")
        self.info_label.config(text="")

    def _pick_session(self):
        index = self.session_box.current()
        sessions = self.store.sessions
        if 0 <= index < len(sessions):
            self._session = sessions[index]
            self._render()

    def _render(self):
        if not self._session:
            self._show_empty("暂无运行日志。")
            return
        session = self._session
        lines = RunLogStore.format_session_text(session).splitlines()
        header_lines = lines[:lines.index("-" * 72) + 1] if "-" * 72 in lines else lines
        events = session.get("events", [])
        if self.filter_box.current() == 1:
            events = [e for e in events if e.get("level") in ("warning", "error")]
        elif self.filter_box.current() == 2:
            events = [e for e in events if e.get("level") == "error"]
        event_lines = [RunLogStore.format_event(ev) for ev in events]
        output = "\n".join(header_lines + event_lines)
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", output)
        self.text.configure(state="disabled")
        self.text.see("end")
        self.info_label.config(text="共 %d 条事件" % len(events))

    def _ask_save_path(self, suffix, filetypes):
        if not self._session:
            messagebox.showinfo("导出日志", "当前没有可导出的运行日志。", parent=self.top)
            return None
        safe_name = str(self._session.get("macro_name", "run")).replace("/", "_").replace("\\", "_")
        return filedialog.asksaveasfilename(
            title="导出运行日志", parent=self.top,
            defaultextension=suffix, initialfile="%s-运行日志%s" % (safe_name, suffix),
            filetypes=filetypes)

    def _export_text(self):
        path = self._ask_save_path(".txt", [("文本文件", "*.txt"), ("所有文件", "*.*")])
        if not path:
            return
        try:
            self.store.export_text(self._session, path)
        except OSError as exc:
            messagebox.showerror("导出日志", "写入失败：%s" % exc, parent=self.top)
            return
        messagebox.showinfo("导出日志", "已导出到：\n" + path, parent=self.top)

    def _export_jsonl(self):
        path = self._ask_save_path(".jsonl", [("JSON Lines", "*.jsonl"), ("所有文件", "*.*")])
        if not path:
            return
        try:
            self.store.export_jsonl(self._session, path)
        except OSError as exc:
            messagebox.showerror("导出日志", "写入失败：%s" % exc, parent=self.top)
            return
        messagebox.showinfo("导出日志", "已导出到：\n" + path, parent=self.top)
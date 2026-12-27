"""鼠标宏页面：管理、播放、导入导出、定时执行。"""

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog

from .. import commands, theme
from ..widgets import ActionBar, RoundedButton, ToolButton, big_record
from .common import PAD_X, WHITE, make_combobox, make_scroll_area

LOOP_OPTIONS = ["播放 1 次", "播放 3 次", "播放 5 次", "无限循环"]
LOOP_MAP = {"播放 1 次": 1, "播放 3 次": 3, "播放 5 次": 5, "无限循环": 0}
SELECTED_BG = "#EAF7F0"
ICON_COLOR = "#C9D6D0"

HELP_TEXT = (
    "鼠标宏使用说明\n\n"
    "1. 在「鼠标录制」页按 F8 录制一段鼠标/键盘操作，会自动保存为一条宏。\n"
    "2. 在本页选中一条宏，按 F8 或点击「播放」即可回放。\n"
    "3. 通过「循环」下拉框可设置回放次数（或无限循环，按 F8 停止）。\n"
    "4. 点击「转脚本」可把录制的宏转换成可视化积木，在「脚本定制」页继续编辑。\n"
    "5. 「导入 / 导出」使用 .ldq 项目包，内嵌模板图片，可在电脑之间完整迁移。\n"
    "6. 「定时」可在指定秒数后自动开始回放。\n"
    "7. 「窗口绑定」可让宏/脚本坐标跟随目标窗口移动；顶部「速度」和「暂停」\n"
    "   用于调整回放速度或暂停/继续。\n"
    "8. 「运行日志」可查看命令级运行事件、暂停原因与失败详情，并导出日志。"
)


class MacroPage(tk.Frame):
    """鼠标宏列表与管理。"""

    def __init__(self, master, app):
        super().__init__(master, bg=WHITE)
        self.app = app
        self.selected_id = None
        self._last_key = None
        self._group_filter = "全部分组"

        # 顶部工具栏
        toolbar = tk.Frame(self, bg=WHITE)
        toolbar.pack(fill="x", padx=theme.px(PAD_X), pady=(theme.px(16), 0))
        self.btn_import = ToolButton(toolbar, "import", "导入", command=self._import)
        self.btn_import.pack(side="left", padx=(0, theme.px(4)))
        self.btn_export = ToolButton(toolbar, "export", "导出", command=self._export)
        self.btn_export.pack(side="left", padx=theme.px(4))
        self.btn_timer = ToolButton(toolbar, "timer", "定时", command=self._timer)
        self.btn_timer.pack(side="left", padx=theme.px(4))
        self.btn_bind = ToolButton(toolbar, "window", "窗口绑定",
                                   command=self._open_window_bind)
        self.btn_bind.pack(side="left", padx=theme.px(4))

        self.loop_box = make_combobox(toolbar, LOOP_OPTIONS, width=10, font_size=10)
        self.loop_box.set(LOOP_OPTIONS[0])
        self.loop_box.pack(side="right")
        tk.Label(toolbar, text="循环：", bg=WHITE, fg=theme.COLORS["text_muted"],
                 font=theme.font(10)).pack(side="right", padx=(0, theme.px(6)))
        ToolButton(toolbar, "help", "使用帮助", command=self._help,
                   color=theme.COLORS["text_muted"]).pack(side="right", padx=theme.px(8))

        subbar = tk.Frame(self, bg=WHITE)
        subbar.pack(fill="x", padx=theme.px(PAD_X), pady=(theme.px(4), 0))
        ToolButton(subbar, "timer", "运行日志",
                   command=self.app.open_log_dialog).pack(side="left")
        ToolButton(subbar, "export", "导出全部",
                   command=self._export_all).pack(side="left", padx=theme.px(4))
        tk.Label(subbar, text="分组：", bg=WHITE, fg=theme.COLORS["text_muted"],
                 font=theme.font(9)).pack(side="left", padx=(theme.px(10), 0))
        self.group_box = make_combobox(subbar, ["全部分组"], width=12, font_size=9)
        self.group_box.set("全部分组")
        self.group_box.pack(side="left")
        self.group_box.bind("<<ComboboxSelected>>", lambda e: self._on_filter_change())
        tk.Label(subbar, text="搜索：", bg=WHITE, fg=theme.COLORS["text_muted"],
                 font=theme.font(9)).pack(side="left", padx=(theme.px(8), 0))
        self.search_var = tk.StringVar()
        search_entry = tk.Entry(subbar, textvariable=self.search_var, width=16,
                                font=theme.font(9), relief="solid", bd=1)
        search_entry.pack(side="left")
        search_entry.bind("<KeyRelease>", lambda e: self._on_filter_change())
        self.bind_label = tk.Label(subbar, text="", bg=WHITE,
                                   fg=theme.COLORS["text_muted"], font=theme.font(9))
        self.bind_label.pack(side="right", padx=(theme.px(2), 0))

        # 列表区域
        self.list_area, self.list_inner = make_scroll_area(self)
        self.list_area.pack(fill="both", expand=True, padx=theme.px(PAD_X),
                            pady=(theme.px(10), 0))

        # 空状态
        self.empty = tk.Frame(self, bg=WHITE)
        self.empty_icon = tk.Canvas(self.empty, width=theme.px(200), height=theme.px(150),
                                    bg=WHITE, highlightthickness=0, bd=0)
        self.empty_icon.pack(pady=(theme.px(20), theme.px(4)))
        big_record(self.empty_icon, theme.px(100), theme.px(75), theme.px(120), ICON_COLOR)
        tk.Label(self.empty, text="没有鼠标宏，去「鼠标录制」页录制一段吧",
                 bg=WHITE, fg=theme.COLORS["text_muted"], font=theme.font(11)).pack()

        # 底部操作条
        bar_wrap = tk.Frame(self, bg=WHITE)
        bar_wrap.pack(side="bottom", fill="x", padx=theme.px(PAD_X), pady=(0, theme.px(26)))
        self.bar = ActionBar(bar_wrap, command=self.handle_hotkey)
        self.bar.pack()

        self.refresh_bind_label()
        self.reload()

    # ------------------------------------------------------------ 列表
    def _visible_macros(self):
        macros = self.app.store.macros
        groups = sorted({m.group for m in macros if m.group})
        values = ["全部分组"] + groups
        if hasattr(self, "group_box"):
            self.group_box["values"] = values
            if self._group_filter not in values:
                self._group_filter = "全部分组"
            self.group_box.set(self._group_filter)
        group = self._group_filter
        keyword = self.search_var.get().strip().lower() if hasattr(self, "search_var") else ""
        result = macros
        if group and group != "全部分组":
            result = [m for m in result if (m.group or "") == group]
        if keyword:
            result = [m for m in result
                      if keyword in (m.name or "").lower()
                      or keyword in (m.description or "").lower()
                      or keyword in (m.group or "").lower()]
        return result

    def _on_filter_change(self):
        self._group_filter = self.group_box.get() or "全部分组"
        self.selected_id = None
        self.reload()

    def reload(self):
        for child in self.list_inner.winfo_children():
            child.destroy()
        macros = self._visible_macros()
        if macros and self.selected_id not in [m.id for m in macros]:
            self.selected_id = macros[0].id
        if not macros:
            self.selected_id = None

        if macros:
            self.empty.pack_forget()
            self.list_area.pack(fill="both", expand=True, padx=theme.px(PAD_X),
                                pady=(theme.px(10), 0))
            for macro in macros:
                self._make_row(macro)
        else:
            self.list_area.pack_forget()
            self.empty.pack(fill="both", expand=True)
        self.tick()

    def _make_row(self, macro):
        selected = macro.id == self.selected_id
        bg = SELECTED_BG if selected else theme.COLORS["surface"]
        row = tk.Frame(self.list_inner, bg=bg)
        row.pack(fill="x", pady=theme.px(4))

        bar = tk.Frame(row, bg=theme.COLORS["primary"] if selected else bg,
                       width=theme.px(4))
        bar.pack(side="left", fill="y")

        # 先放置右侧按钮区，确保按钮（尤其“删除”）始终完整可见，
        # 不被左侧可伸缩的信息文本挤压裁切。
        btns = tk.Frame(row, bg=bg)
        btns.pack(side="right", padx=theme.px(10))
        RoundedButton(btns, "播放", command=lambda m=macro: self._play(m),
                      width=62, height=30, radius=7, canvas_bg=bg).pack(
            side="left", padx=theme.px(4))
        if macro.is_script:
            RoundedButton(btns, "编辑脚本", command=lambda m=macro: self._edit_script(m),
                          width=82, height=30, radius=7, bg=theme.COLORS["accent"],
                          canvas_bg=bg).pack(side="left", padx=theme.px(4))
        else:
            RoundedButton(btns, "转脚本", command=lambda m=macro: self._to_script(m),
                          width=74, height=30, radius=7, bg=theme.COLORS["accent"],
                          canvas_bg=bg).pack(side="left", padx=theme.px(4))
        RoundedButton(btns, "重命名", command=lambda m=macro: self._rename(m),
                      width=74, height=30, radius=7, bg="#8FA79C",
                      canvas_bg=bg).pack(side="left", padx=theme.px(4))
        RoundedButton(btns, "删除", command=lambda m=macro: self._delete(m),
                      width=62, height=30, radius=7, bg=theme.COLORS["danger"],
                      canvas_bg=bg).pack(side="left", padx=theme.px(4))

        info = tk.Frame(row, bg=bg)
        info.pack(side="left", fill="both", expand=True, padx=theme.px(12), pady=theme.px(8))
        name = tk.Label(info, text=macro.name, bg=bg, fg=theme.COLORS["text"],
                        font=theme.font(11, True), anchor="w")
        name.pack(anchor="w")
        group_text = " · 分组：%s" % macro.group if macro.group else ""
        desc_text = (" · %s" % macro.description) if macro.description else ""
        meta = tk.Label(
            info,
            text="[%s] 时长 %s · %d 个动作 · 点击 %d 次 · 创建于 %s%s%s" % (
                macro.kind_label(), macro.duration_text(), macro.event_count,
                macro.click_count, macro.created_text(), group_text, desc_text),
            bg=bg, fg=theme.COLORS["text_muted"], font=theme.font(9), anchor="w")
        meta.pack(anchor="w")

        for widget in (row, bar, info, name, meta):
            widget.bind("<Button-1>", lambda e, m=macro: self._select(m.id))

    def _select(self, macro_id):
        if self.selected_id != macro_id:
            self.selected_id = macro_id
            self.reload()

    def _selected_macro(self):
        return self.app.store.get(self.selected_id) if self.selected_id else None

    # ------------------------------------------------------------ 操作
    def _play(self, macro):
        if self.app.player.running:
            self.app.player.stop()
            return
        try:
            binding = self.app.build_binding(macro)
        except Exception as exc:
            messagebox.showerror("窗口绑定", str(exc), parent=self.app.root)
            return
        self.selected_id = macro.id
        self.app.stop_other_engines(except_="play")
        loop = LOOP_MAP.get(self.loop_box.get(), 1)
        self.app.player.play(macro, loop, binding=binding,
                             scripts=self.app.store.macros)
        self.reload()

    def _rename(self, macro):
        name = simpledialog.askstring("重命名", "新的宏名称：", initialvalue=macro.name,
                                      parent=self.app.root)
        if name:
            self.app.store.rename(macro.id, name.strip())
            self.reload()

    def _delete(self, macro):
        if messagebox.askyesno("删除宏", "确定删除宏「%s」吗？" % macro.name,
                               parent=self.app.root):
            self.app.store.remove(macro.id)
            self.reload()

    def _to_script(self, macro):
        """把录制的宏转换为可视化脚本命令。"""
        if macro.is_script or not macro.events:
            messagebox.showinfo("转脚本", "这条宏没有可转换的动作。", parent=self.app.root)
            return
        keep_moves = messagebox.askyesno(
            "转脚本",
            "是否保留鼠标移动轨迹？\n\n"
            "选择「否」只保留点击 / 按键 / 滚轮等关键动作，脚本最简洁；\n"
            "选择「是」会保留轨迹，但密集的移动点会自动精简，避免脚本过大卡顿。",
            parent=self.app.root)
        cmds = commands.events_to_commands(macro.events, keep_moves=keep_moves)
        if not cmds:
            messagebox.showinfo("转脚本", "没有转换出可用的命令。", parent=self.app.root)
            return
        script = self.app.store.add_script(
            macro.name + "（脚本）", cmds,
            window_title=macro.window_title,
            window_x=macro.window_x,
            window_y=macro.window_y)
        script_page = getattr(self.app, "script_page", None)
        if script_page:
            script_page.selected_id = script.id
            script_page.selected_path = None
        self.reload()
        count = commands.count_commands(cmds)
        if messagebox.askyesno(
                "转脚本", "已生成脚本「%s」，共 %d 条命令。\n是否前往「脚本定制」页编辑？"
                % (script.name, count), parent=self.app.root):
            self.app._select(3)

    def _edit_script(self, macro):
        script_page = getattr(self.app, "script_page", None)
        if script_page:
            script_page.selected_id = macro.id
            script_page.selected_path = None
        self.app._select(3)

    def _import(self):
        from .package_dialog import ImportPreviewDialog
        path = filedialog.askopenfilename(
            title="导入项目包或旧版 JSON", parent=self.app.root,
            filetypes=[("连点器项目包", "*.ldq"), ("旧版 JSON", "*.json"),
                       ("所有文件", "*.*")])
        if path:
            ImportPreviewDialog(self.app, path)

    def _export(self):
        from .package_dialog import export_project
        macro = self._selected_macro()
        if not macro:
            messagebox.showinfo("导出宏", "请先选择一条宏。", parent=self.app.root)
            return
        export_project(self.app, [macro], owner=macro.name,
                       all_macros=self.app.store.macros)

    def _export_all(self):
        from .package_dialog import export_project
        macros = list(self.app.store.macros)
        if not macros:
            messagebox.showinfo("导出全部", "当前没有可导出的宏或脚本。",
                                parent=self.app.root)
            return
        export_project(self.app, macros, owner="全部宏与脚本",
                       all_macros=self.app.store.macros)

    def _timer(self):
        macro = self._selected_macro()
        if not macro:
            messagebox.showinfo("定时执行", "请先选择一条宏。", parent=self.app.root)
            return
        seconds = simpledialog.askinteger(
            "定时执行", "多少秒后开始播放「%s」？" % macro.name, initialvalue=5,
            minvalue=1, maxvalue=3600, parent=self.app.root)
        if not seconds:
            return
        self.app.root.after(seconds * 1000, lambda: self._play(macro))
        messagebox.showinfo("定时执行", "%d 秒后开始播放。" % seconds, parent=self.app.root)

    def _help(self):
        messagebox.showinfo("使用帮助", HELP_TEXT, parent=self.app.root)

    def refresh_bind_label(self):
        settings = self.app.settings
        title = str(settings.get("window_title", "")).strip()
        if settings.get("bind_window") and title:
            shown = title if len(title) <= 18 else title[:18] + "…"
            self.bind_label.config(text="已绑定：%s" % shown,
                                   fg=theme.COLORS["primary"])
        else:
            self.bind_label.config(text="未绑定窗口",
                                   fg=theme.COLORS["text_muted"])

    def _open_window_bind(self):
        from .window_bind import WindowBindDialog
        WindowBindDialog(self.app, on_saved=self.refresh_bind_label)

    # ------------------------------------------------------------ 页面接口
    def on_show(self):
        self.refresh_bind_label()
        self.reload()

    def handle_hotkey(self):
        if self.app.player.running:
            self.app.player.stop()
            self.tick()
            return
        macro = self._selected_macro()
        if macro:
            self._play(macro)

    def tick(self):
        playing = self.app.player.running
        macro = self._selected_macro()
        key = (playing, self.selected_id, self.app.hotkey_display(),
               len(self.app.store.macros))
        if key == self._last_key:
            return
        self._last_key = key
        hotkey = self.app.hotkey_display()
        if playing:
            self.bar.set_segments([
                {"text": "按 "},
                {"chip": hotkey, "color": theme.COLORS["accent"]},
                {"text": " 键停止播放「%s」" % self.app.player.current_name},
            ])
        elif macro:
            self.bar.set_segments([
                {"text": "按 "},
                {"chip": hotkey, "color": theme.COLORS["accent"]},
                {"text": " 键或点击 "},
                {"text": "播放", "color": theme.COLORS["accent"]},
                {"text": " 回放「%s」" % macro.name},
            ])
        else:
            self.bar.set_segments([
                {"text": "暂无可播放的宏，请先到「鼠标录制」页录制"},
            ])

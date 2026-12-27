"""脚本定制页面：以“积木”方式编辑自动化命令流程。"""

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from .. import commands, config, theme
from ..runner import RunOptions
from ..widgets import ActionBar, RoundedButton
from .command_dialog import CommandDialog
from .common import PAD_X, center_over, make_combobox, make_scroll_area

WHITE = theme.COLORS["bg"]
SELECTED_BG = "#EAF7F0"
CURRENT_BG = "#FFF2CC"
PAGE_SIZE = 100          # 每页渲染的命令数，避免超长脚本卡住界面

LOOP_OPTIONS = ["播放 1 次", "播放 3 次", "播放 5 次", "无限循环"]
LOOP_MAP = {"播放 1 次": 1, "播放 3 次": 3, "播放 5 次": 5, "无限循环": 0}
FAILURE_OPTIONS = ["失败时停止", "失败时继续", "失败时重试"]
FAILURE_MAP = {"失败时停止": "stop", "失败时继续": "continue", "失败时重试": "retry"}
FAILURE_LABEL = {v: k for k, v in FAILURE_MAP.items()}

TYPE_COLORS = {
    "move": "#8FA79C", "click": "#3DAE79", "text": "#4A90D9", "key": "#7B61C0",
    "wait": "#C0A020", "scroll": "#8FA79C", "image": "#FF9F43", "run": "#E5533D",
    "loop": "#2F9E8F", "if": "#C060A0",
}

HELP_TEXT = (
    "脚本定制使用说明\n\n"
    "1. 用「新建」创建一条脚本，再点「添加命令」把积木搭起来。\n"
    "2. 支持：移动鼠标、鼠标点击、输入文本、按键、等待、滚轮、\n"
    "   图像识别点击、启动程序、循环、条件判断。\n"
    "3. 选中一条命令后，可用「上移 / 下移 / 编辑 / 删除」调整流程；\n"
    "   循环与条件判断可以嵌套其它命令。\n"
    "4. 点击/移动/滚轮命令可点「拾取坐标」，直接在屏幕上单击取点。\n"
    "5. 「图像识别点击 / 条件判断」可框选搜索区域，并点「测试」立即查看\n"
    "   相似度和命中位置。\n"
    "6. 「模板管理」可查看模板缩略图、预览或删除单张，并显示被哪些脚本引用。\n"
    "7. 按 F8 或点「▶ 播放」即可运行脚本；「调试」暂停在第一条命令前，\n"
    "   「单步」逐条执行，「断点」在选中命令前暂停，「干跑」只读验证不注入键鼠。\n"
    "8. 「运行日志」可查看每次运行的命令事件并导出文本 / JSONL。\n"
    "9. 「导入 / 导出」使用 .ldq 项目包，内嵌模板图片，可跨电脑直接运行。"
)


class ScriptPage(tk.Frame):
    """可视化命令（积木）编辑页。"""

    def __init__(self, master, app):
        super().__init__(master, bg=WHITE)
        self.app = app
        self.selected_id = None
        self.selected_path = None
        self._last_key = None
        self.page = 0
        self._pages = 1
        self._page_macro_id = None
        self._rows = {}
        self._last_runtime_key = None

        # ---------------- 第一行：脚本选择与管理
        bar1 = tk.Frame(self, bg=WHITE)
        bar1.pack(fill="x", padx=theme.px(PAD_X), pady=(theme.px(12), 0))
        tk.Label(bar1, text="脚本：", bg=WHITE, fg=theme.COLORS["text_muted"],
                 font=theme.font(10)).pack(side="left", padx=(0, theme.px(6)))
        self.script_box = make_combobox(bar1, [], width=20, font_size=10)
        self.script_box.pack(side="left")
        self.script_box.bind("<<ComboboxSelected>>", lambda e: self._on_pick_script())

        RoundedButton(bar1, "删除", command=self._delete_script, width=56, height=30,
                      radius=7, bg=theme.COLORS["danger"]).pack(side="right",
                                                                padx=theme.px(4))
        RoundedButton(bar1, "重命名", command=self._rename_script, width=70, height=30,
                      radius=7, bg="#8FA79C").pack(side="right", padx=theme.px(4))
        RoundedButton(bar1, "新建", command=self._new_script, width=56, height=30,
                      radius=7).pack(side="right", padx=theme.px(4))
        RoundedButton(bar1, "导出", command=self._export_project, width=52,
                      height=30, radius=7, bg="#8FA79C").pack(side="right",
                                                              padx=theme.px(4))
        RoundedButton(bar1, "导入", command=self._import_project, width=52,
                      height=30, radius=7, bg="#8FA79C").pack(side="right",
                                                              padx=theme.px(4))
        RoundedButton(bar1, "运行日志", command=self._open_logs, width=74,
                      height=30, radius=7, bg="#8FA79C").pack(side="right",
                                                              padx=theme.px(4))
        RoundedButton(bar1, "模板管理", command=self._open_templates, width=80,
                      height=30, radius=7, bg="#8FA79C").pack(side="right",
                                                              padx=theme.px(4))

        # ---------------- 第二行：命令操作
        bar2 = tk.Frame(self, bg=WHITE)
        bar2.pack(fill="x", padx=theme.px(PAD_X), pady=(theme.px(8), 0))
        RoundedButton(bar2, "＋ 添加命令", command=self._add_command, width=104,
                      height=30, radius=7).pack(side="left")
        RoundedButton(bar2, "编辑", command=self._edit_command, width=56, height=30,
                      radius=7, bg="#8FA79C").pack(side="left", padx=(theme.px(6), 0))
        RoundedButton(bar2, "上移", command=lambda: self._move_command(-1), width=56,
                      height=30, radius=7, bg="#8FA79C").pack(side="left",
                                                             padx=(theme.px(6), 0))
        RoundedButton(bar2, "下移", command=lambda: self._move_command(1), width=56,
                      height=30, radius=7, bg="#8FA79C").pack(side="left",
                                                             padx=(theme.px(6), 0))
        RoundedButton(bar2, "删除命令", command=self._delete_command, width=74, height=30,
                      radius=7, bg=theme.COLORS["danger"]).pack(side="left",
                                                                padx=(theme.px(6), 0))

        self.loop_box = make_combobox(bar2, LOOP_OPTIONS, width=9, font_size=10)
        self.loop_box.set(LOOP_OPTIONS[0])
        self.loop_box.pack(side="right")
        tk.Label(bar2, text="循环：", bg=WHITE, fg=theme.COLORS["text_muted"],
                 font=theme.font(10)).pack(side="right", padx=(0, theme.px(6)))
        RoundedButton(bar2, "▶ 播放", command=self._play, width=80, height=30, radius=7,
                      bg=theme.COLORS["accent"]).pack(side="right", padx=theme.px(10))

        # ---------------- 第三行：调试与失败策略
        debug_bar = tk.Frame(self, bg=WHITE)
        debug_bar.pack(fill="x", padx=theme.px(PAD_X), pady=(theme.px(6), 0))
        RoundedButton(debug_bar, "调试", command=self._start_debug, width=52,
                      height=28, radius=7, bg="#7B61C0").pack(side="left")
        RoundedButton(debug_bar, "单步", command=self._step, width=52,
                      height=28, radius=7, bg="#7B61C0").pack(
            side="left", padx=(theme.px(4), 0))
        RoundedButton(debug_bar, "干跑", command=self._start_dry_run, width=52,
                      height=28, radius=7, bg="#C060A0").pack(
            side="left", padx=(theme.px(4), 0))
        RoundedButton(debug_bar, "断点", command=self._toggle_breakpoint, width=52,
                      height=28, radius=7, bg="#8FA79C").pack(
            side="left", padx=(theme.px(4), 0))

        self.progress_label = tk.Label(
            debug_bar, text="就绪", bg=WHITE, fg=theme.COLORS["text_muted"],
            font=theme.font(9), anchor="w")
        self.progress_label.pack(side="left", fill="x", expand=True,
                                 padx=(theme.px(8), theme.px(4)))

        policy_box_frame = tk.Frame(debug_bar, bg=WHITE)
        policy_box_frame.pack(side="right")
        self.failure_box = ttk.Combobox(
            policy_box_frame, values=FAILURE_OPTIONS, state="readonly",
            width=9, font=theme.font(9))
        saved_policy = self.app.settings.get("failure_policy", "stop")
        policy_label = FAILURE_LABEL.get(saved_policy, FAILURE_OPTIONS[0])
        self.failure_box.set(policy_label)
        self.failure_box.pack(side="left")
        self.retry_delay_var = tk.StringVar(
            value=str(self.app.settings.get("retry_delay", 0.5)))
        self.retry_count_var = tk.StringVar(
            value=str(self.app.settings.get("retry_count", 2)))
        tk.Entry(policy_box_frame, textvariable=self.retry_delay_var, width=3,
                 font=theme.font(9), relief="solid", bd=1).pack(
            side="left", padx=(theme.px(2), 0))
        tk.Label(policy_box_frame, text="s×", bg=WHITE,
                 fg=theme.COLORS["text_muted"], font=theme.font(8)).pack(side="left")
        tk.Spinbox(policy_box_frame, from_=0, to=10, width=2, textvariable=self.retry_count_var,
                   font=theme.font(9), relief="solid", bd=1).pack(
            side="left", padx=(theme.px(2), 0))
        tk.Label(policy_box_frame, text="重试", bg=WHITE,
                 fg=theme.COLORS["text_muted"], font=theme.font(8)).pack(side="left")

        # ---------------- 命令列表
        self.list_area, self.list_inner = make_scroll_area(self)
        self.list_area.pack(fill="both", expand=True, padx=theme.px(PAD_X),
                            pady=(theme.px(10), 0))

        self.empty = tk.Frame(self, bg=WHITE)
        tk.Label(self.empty, text="还没有脚本\n点上方「新建」创建一条，或到「鼠标宏」页把录制的宏转成脚本",
                 bg=WHITE, fg=theme.COLORS["text_muted"], font=theme.font(11),
                 justify="center").pack(expand=True)

        # ---------------- 底部操作条
        bar_wrap = tk.Frame(self, bg=WHITE)
        bar_wrap.pack(side="bottom", fill="x", padx=theme.px(PAD_X), pady=(0, theme.px(26)))
        self.bar = ActionBar(bar_wrap, command=self.handle_hotkey)
        self.bar.pack()

        # ---------------- 分页（命令过多时才显示）
        self.pager = tk.Frame(self, bg=WHITE)
        self.btn_prev = RoundedButton(self.pager, "上一页", command=self._prev_page,
                                      width=56, height=26, radius=6, bg="#8FA79C",
                                      canvas_bg=WHITE)
        self.btn_prev.pack(side="left")
        self.page_label = tk.Label(self.pager, text="", bg=WHITE,
                                   fg=theme.COLORS["text_muted"], font=theme.font(9))
        self.page_label.pack(side="left", padx=theme.px(10))
        self.btn_next = RoundedButton(self.pager, "下一页", command=self._next_page,
                                      width=56, height=26, radius=6, bg="#8FA79C",
                                      canvas_bg=WHITE)
        self.btn_next.pack(side="left")

        # 首屏不渲染命令列表，等切换到本页时再由 on_show() 加载，
        # 避免启动时因为长脚本白白生成大量控件。

    # ------------------------------------------------------------ 数据
    def _scripts(self):
        return [m for m in self.app.store.macros if m.is_script]

    def _current(self):
        return self.app.store.get(self.selected_id) if self.selected_id else None

    def _on_pick_script(self):
        scripts = self._scripts()
        index = self.script_box.current()
        if 0 <= index < len(scripts):
            self.selected_id = scripts[index].id
            self.selected_path = None
            self.reload()

    def reload(self):
        scripts = self._scripts()
        if self.selected_id not in [m.id for m in scripts]:
            self.selected_id = scripts[0].id if scripts else None
        self.script_box["values"] = [m.name for m in scripts]
        for i, m in enumerate(scripts):
            if m.id == self.selected_id:
                self.script_box.current(i)
        if not scripts:
            self.script_box.set("")

        for child in self.list_inner.winfo_children():
            child.destroy()
        self._rows = {}

        macro = self._current()
        macro_id = macro.id if macro else None
        if macro_id != self._page_macro_id:      # 切换脚本时回到第一页
            self._page_macro_id = macro_id
            self.page = 0

        if not macro or not macro.commands:
            self.list_area.pack_forget()
            self.empty.pack(fill="both", expand=True)
            self._hide_pager()
        else:
            self.empty.pack_forget()
            self.list_area.pack(fill="both", expand=True, padx=theme.px(PAD_X),
                                pady=(theme.px(10), 0))
            total = commands.count_commands(macro.commands)
            self._pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
            self.page = max(0, min(self.page, self._pages - 1))
            start = self.page * PAGE_SIZE
            end = start + PAGE_SIZE
            for index, (path, cmd, depth) in enumerate(commands.flat_walk(macro.commands)):
                if index < start:
                    continue
                if index >= end:
                    break
                self._make_row(path, cmd, depth)
            if self._pages > 1:
                self._show_pager(total)
            else:
                self._hide_pager()
        self.tick()

    # ------------------------------------------------------------ 分页
    def _show_pager(self, total):
        self.page_label.config(text="第 %d / %d 页 · 共 %d 条命令"
                                     % (self.page + 1, self._pages, total))
        self.btn_prev.set_enabled(self.page > 0)
        self.btn_next.set_enabled(self.page < self._pages - 1)
        if not self.pager.winfo_manager():
            self.pager.pack(side="bottom", pady=(0, theme.px(6)))

    def _hide_pager(self):
        if self.pager.winfo_manager():
            self.pager.pack_forget()

    def _prev_page(self):
        if self.page > 0:
            self.page -= 1
            self.reload()

    def _next_page(self):
        if self.page < self._pages - 1:
            self.page += 1
            self.reload()

    def _flat_index(self, macro, path):
        for index, (item_path, _cmd, _depth) in enumerate(
                commands.flat_walk(macro.commands)):
            if item_path == path:
                return index
        return 0

    def _running_state(self):
        player = self.app.player
        if not player.running or player.state is None:
            return None
        if player.state.macro_id != self.selected_id:
            return None
        return player.state

    def _current_run_path(self):
        state = self._running_state()
        if state is None or not state.current_path:
            return None
        return tuple(state.current_path)

    def _is_current(self, path):
        return self._current_run_path() == tuple(path)

    def _row_bg(self, path, selected):
        if self._is_current(path):
            return CURRENT_BG
        return SELECTED_BG if selected else theme.COLORS["surface"]

    def _make_row(self, path, cmd, depth):
        selected = path == self.selected_path
        current = self._is_current(path)
        bg = self._row_bg(path, selected)
        breakpoints = self.app.breakpoints_for(self.selected_id) if self.selected_id else set()
        row = tk.Frame(self.list_inner, bg=bg)
        row.pack(fill="x", pady=theme.px(3), padx=(theme.px(18 * depth), 0))

        marker_text = "▶" if current else ("●" if tuple(path) in breakpoints else " ")
        marker = tk.Label(row, text=marker_text, bg=bg, width=2,
                          fg=theme.COLORS["accent"] if current else theme.COLORS["danger"],
                          font=theme.font(9, True), cursor="hand2")
        marker.pack(side="left", padx=(theme.px(2), 0))
        marker.bind("<Button-1>", lambda e, p=path: self._toggle_breakpoint(p))

        bar = tk.Frame(row, width=theme.px(4),
                       bg=theme.COLORS["accent"] if current else (
                           theme.COLORS["primary"] if selected else bg))
        bar.pack(side="left", fill="y")

        # 先放置右侧按钮区，确保按钮（尤其“删除”）始终完整可见，
        # 不被左侧可伸缩的描述文本挤压裁切。
        btns = tk.Frame(row, bg=bg)
        btns.pack(side="right", padx=theme.px(8))
        RoundedButton(btns, "编辑", command=lambda p=path: self._edit_at(p), width=52,
                      height=26, radius=6, bg="#8FA79C", canvas_bg=bg).pack(side="left",
                                                                            padx=theme.px(3))
        RoundedButton(btns, "上移", command=lambda p=path: self._move_at(p, -1), width=52,
                      height=26, radius=6, bg="#8FA79C", canvas_bg=bg).pack(side="left",
                                                                            padx=theme.px(3))
        RoundedButton(btns, "下移", command=lambda p=path: self._move_at(p, 1), width=52,
                      height=26, radius=6, bg="#8FA79C", canvas_bg=bg).pack(side="left",
                                                                            padx=theme.px(3))
        RoundedButton(btns, "删除", command=lambda p=path: self._delete_at(p), width=52,
                      height=26, radius=6, bg=theme.COLORS["danger"],
                      canvas_bg=bg).pack(side="left", padx=theme.px(3))

        tag = tk.Label(row, text=commands.type_label(cmd.get("type")), bg=bg,
                       fg=WHITE, font=theme.font(9, True), padx=theme.px(8),
                       pady=theme.px(2))
        tag.configure(bg=TYPE_COLORS.get(cmd.get("type"), theme.COLORS["primary"]))
        tag.pack(side="left", padx=(theme.px(10), theme.px(10)), pady=theme.px(7))

        desc = tk.Label(row, text=commands.describe(cmd), bg=bg, fg=theme.COLORS["text"],
                        font=theme.font(10), anchor="w")
        desc.pack(side="left", fill="x", expand=True)

        self._rows[path] = {"row": row, "bar": bar, "btns": btns, "desc": desc,
                            "marker": marker}
        for widget in (row, bar, tag, desc):
            widget.bind("<Button-1>", lambda e, p=path: self._select_path(p))

    def _paint_row(self, path, selected=None):
        """只更新行的选中/当前执行/断点样式，避免为了高亮重建整页控件。"""
        info = self._rows.get(path)
        if not info:
            return
        if selected is None:
            selected = path == self.selected_path
        current = self._is_current(path)
        bg = self._row_bg(path, selected)
        info["row"].configure(bg=bg)
        info["btns"].configure(bg=bg)
        info["desc"].configure(bg=bg)
        bar_color = theme.COLORS["accent"] if current else (
            theme.COLORS["primary"] if selected else bg)
        info["bar"].configure(bg=bar_color)
        for btn in info["btns"].winfo_children():
            btn.configure(bg=bg)
        marker = info.get("marker")
        if marker is not None:
            breakpoints = (self.app.breakpoints_for(self.selected_id)
                           if self.selected_id else set())
            marker.configure(
                text="▶" if current else ("●" if tuple(path) in breakpoints else " "),
                bg=bg,
                fg=theme.COLORS["accent"] if current else theme.COLORS["danger"])

    def _select_path(self, path):
        old = self.selected_path
        self.selected_path = path
        self._paint_row(old)
        self._paint_row(path)

    # ------------------------------------------------------------ 脚本管理
    def _new_script(self):
        name = simpledialog.askstring("新建脚本", "脚本名称：", initialvalue="新脚本",
                                      parent=self.app.root)
        if not name:
            return
        macro = self.app.store.add_script(
            name.strip(), **self.app.window_info_for_save())
        self.selected_id = macro.id
        self.selected_path = None
        self.reload()

    def _rename_script(self):
        macro = self._current()
        if not macro:
            messagebox.showinfo("重命名", "请先选择一条脚本。", parent=self.app.root)
            return
        name = simpledialog.askstring("重命名", "新的脚本名称：", initialvalue=macro.name,
                                      parent=self.app.root)
        if name:
            self.app.store.rename(macro.id, name.strip())
            self.reload()

    def _delete_script(self):
        macro = self._current()
        if not macro:
            messagebox.showinfo("删除", "请先选择一条脚本。", parent=self.app.root)
            return
        if messagebox.askyesno("删除脚本", "确定删除脚本「%s」吗？" % macro.name,
                               parent=self.app.root):
            self.app.store.remove(macro.id)
            self.selected_path = None
            self.reload()

    def _open_templates(self):
        from .template_manager import TemplateManagerDialog
        TemplateManagerDialog(self.app)

    def _clear_templates(self):
        """删除图像识别用到的全部模板截图。"""
        count, size = config.templates_info()
        if count == 0:
            messagebox.showinfo("清理截图", "当前没有可清理的截图文件。",
                                parent=self.app.root)
            return
        mb = size / 1024.0 / 1024.0
        if not messagebox.askyesno(
                "清理截图",
                "将删除图像识别使用的全部模板截图：%d 个文件，共 %.1f MB。\n\n"
                "已有脚本中的图像识别 / 条件判断命令将无法再使用这些截图，"
                "确定继续吗？" % (count, mb),
                parent=self.app.root):
            return
        removed, freed = config.clear_templates()
        messagebox.showinfo(
            "清理截图",
            "已清除 %d 个截图文件，释放 %.1f MB。" % (removed, freed / 1024.0 / 1024.0),
            parent=self.app.root)

    # ------------------------------------------------------------ 命令编辑
    def _save_commands(self):
        macro = self._current()
        if macro:
            self.app.store.update_script(macro.id, macro.commands)

    def _add_command(self):
        macro = self._current()
        if not macro:
            messagebox.showinfo("添加命令", "请先新建或选择一条脚本。", parent=self.app.root)
            return
        containers = commands.container_branches(macro.commands)
        self._choose_type(containers)

    def _choose_type(self, containers):
        picker = tk.Toplevel(self.app.root)
        picker.title("添加命令")
        picker.configure(bg=WHITE)
        picker.transient(self.app.root)
        picker.resizable(False, False)
        tk.Label(picker, text="选择要添加的积木：", bg=WHITE, fg=theme.COLORS["text"],
                 font=theme.font(11, True)).pack(anchor="w", padx=theme.px(16),
                                                 pady=(theme.px(14), theme.px(6)))
        grid = tk.Frame(picker, bg=WHITE)
        grid.pack(padx=theme.px(16), pady=(0, theme.px(14)))
        for i, cmd_type in enumerate(commands.COMMAND_ORDER):
            RoundedButton(grid, commands.type_label(cmd_type),
                          command=lambda t=cmd_type: self._do_add(picker, containers, t),
                          width=112, height=32, radius=7, canvas_bg=WHITE).grid(
                row=i // 2, column=i % 2, padx=theme.px(5), pady=theme.px(5))
        center_over(picker, self.app.root)
        picker.grab_set()
        picker.focus_force()

    def _do_add(self, picker, containers, cmd_type):
        picker.grab_release()
        picker.destroy()
        cmd = commands.new_command(cmd_type)
        CommandDialog(self.app, cmd, containers=containers, allow_container=True,
                      title="添加命令", on_ok=self._finish_add)

    def _finish_add(self, container, cmd):
        macro = self._current()
        if not macro:
            return
        commands.add_command(macro.commands, container or (), cmd)
        parent = commands.list_at(macro.commands, container or ())
        self.selected_path = tuple(container or ()) + (len(parent) - 1,)
        self.page = self._flat_index(macro, self.selected_path) // PAGE_SIZE
        self._save_commands()
        self.reload()

    def _edit_command(self):
        if self.selected_path is None:
            messagebox.showinfo("编辑命令", "请先在列表中选择一条命令。", parent=self.app.root)
            return
        self._edit_at(self.selected_path)

    def _edit_at(self, path):
        macro = self._current()
        if not macro:
            return
        parent, index, cmd = commands.resolve(macro.commands, path)
        if cmd is None:
            return
        CommandDialog(self.app, cmd, title="编辑命令",
                      on_ok=lambda _c, new=cmd, p=path: self._finish_edit(p, new))

    def _finish_edit(self, path, cmd):
        macro = self._current()
        if not macro:
            return
        commands.replace_command(macro.commands, path, cmd)
        self._save_commands()
        self.reload()

    def _delete_command(self):
        if self.selected_path is None:
            messagebox.showinfo("删除命令", "请先在列表中选择一条命令。", parent=self.app.root)
            return
        self._delete_at(self.selected_path)

    def _delete_at(self, path):
        macro = self._current()
        if not macro:
            return
        commands.delete_command(macro.commands, path)
        self.selected_path = None
        self._save_commands()
        self.reload()

    def _move_command(self, delta):
        if self.selected_path is None:
            messagebox.showinfo("调整顺序", "请先在列表中选择一条命令。", parent=self.app.root)
            return
        self._move_at(self.selected_path, delta)

    def _move_at(self, path, delta):
        macro = self._current()
        if not macro:
            return
        new_path = commands.move_command(macro.commands, path, delta)
        if new_path is not None:
            self.selected_path = new_path
            self.page = self._flat_index(macro, new_path) // PAGE_SIZE
        self._save_commands()
        self.reload()

    def _toggle_breakpoint(self, path=None):
        macro = self._current()
        if not macro:
            messagebox.showinfo("断点", "请先选择一条脚本。", parent=self.app.root)
            return
        target = self.selected_path if path is None else path
        if target is None:
            messagebox.showinfo("断点", "请先在列表中选择一条命令。", parent=self.app.root)
            return
        points = self.app.toggle_breakpoint(macro, target)
        player = self.app.player
        if (player.running and player.state is not None
                and player.state.macro_id == macro.id):
            player.state.options.breakpoints = set(points)
        self._paint_row(target)

    def _open_logs(self):
        self.app.open_log_dialog()

    def _import_project(self):
        from .package_dialog import ImportPreviewDialog
        path = filedialog.askopenfilename(
            title="导入项目包或旧版 JSON", parent=self.app.root,
            filetypes=[("连点器项目包", "*.ldq"), ("旧版 JSON", "*.json"),
                       ("所有文件", "*.*")])
        if path:
            ImportPreviewDialog(self.app, path)

    def _export_project(self):
        from .package_dialog import export_project
        macro = self._current()
        if not macro:
            messagebox.showinfo("导出脚本", "请先选择一条脚本。", parent=self.app.root)
            return
        export_project(self.app, [macro], owner=macro.name)

    def _collect_options(self, dry_run=False, step_mode=False):
        macro = self._current()
        policy = FAILURE_MAP.get(self.failure_box.get(), "stop")
        try:
            retry_count = max(0, min(10, int(float(self.retry_count_var.get()))))
        except (TypeError, ValueError):
            retry_count = 2
        try:
            retry_delay = max(0.0, min(60.0, float(self.retry_delay_var.get())))
        except (TypeError, ValueError):
            retry_delay = 0.5
        self.app.settings.update({
            "failure_policy": policy,
            "retry_count": retry_count,
            "retry_delay": retry_delay,
        })
        try:
            self.app.save_settings()
        except Exception:
            pass
        breakpoints = self.app.breakpoints_for(macro.id) if macro else set()
        return RunOptions(dry_run=dry_run, step_mode=step_mode,
                          failure_policy=policy, retry_count=retry_count,
                          retry_delay=retry_delay, breakpoints=breakpoints)

    def _start_run(self, dry_run=False, step_mode=False):
        if self.app.player.running:
            return False
        macro = self._current()
        if not macro or not macro.commands:
            messagebox.showinfo("运行脚本", "当前脚本还没有任何命令。", parent=self.app.root)
            return False
        try:
            binding = self.app.build_binding(macro)
        except Exception as exc:
            messagebox.showerror("窗口绑定", str(exc), parent=self.app.root)
            return False
        options = self._collect_options(dry_run=dry_run, step_mode=step_mode)
        self.app.stop_other_engines(except_="play")
        loop = LOOP_MAP.get(self.loop_box.get(), 1)
        self.app.player.play(macro, loop, binding=binding, options=options)
        self._last_runtime_key = None
        self.reload()
        return True

    def _play(self):
        if self.app.player.running:
            self.app.player.stop()
            return
        self._start_run()

    def _start_debug(self):
        if self.app.player.running:
            return
        self._start_run(step_mode=True)

    def _step(self):
        player = self.app.player
        if not player.running:
            self._start_run(step_mode=True)
            return
        if not player.paused:
            player.pause()
            return
        player.step()

    def _start_dry_run(self):
        if self.app.player.running:
            return
        self._start_run(dry_run=True)

    # ------------------------------------------------------------ 页面接口
    def on_show(self):
        self.reload()

    def handle_hotkey(self):
        self._play()

    def _progress_display(self):
        player = self.app.player
        if not player.running or player.state is None:
            return "就绪"
        state = player.state
        if state.macro_id != self.selected_id:
            return "另一条运行中：%s" % player.current_name
        if state.waiting_window:
            return "等待目标窗口激活…"
        if player.paused:
            reason = {"breakpoint": "断点", "step": "单步", "user": "手动"}.get(
                state.paused_reason, "")
            head = "已暂停（%s）" % reason if reason else "已暂停"
        else:
            head = "干跑中" if state.options.dry_run else "运行中"
        progress = state.progress_text()
        text = head + (" · " + progress if progress else "")
        return text if len(text) <= 54 else text[:53] + "…"

    def tick(self):
        player = self.app.player
        playing = player.running
        state = self._running_state()
        macro = self._current()
        current_path = tuple(state.current_path) if state and state.current_path else None

        # 当前执行命令不在当前分页时自动翻页
        if current_path is not None and macro and self._rows:
            flat = self._flat_index(macro, current_path)
            target_page = min(self._pages - 1, flat // PAGE_SIZE)
            if target_page != self.page:
                self.page = target_page
                self.reload()
                return

        progress = self._progress_display()
        runtime_key = (
            playing, player.run_id, state.macro_id if state else None,
            current_path, player.paused, player.paused_reason,
            bool(state and state.waiting_window), player.mode,
            progress, self.selected_id, self.selected_path,
            tuple(sorted(self.app.breakpoints_for(self.selected_id)))
            if self.selected_id else (),
        )
        if runtime_key != self._last_runtime_key:
            self._last_runtime_key = runtime_key
            for path in list(self._rows):
                self._paint_row(path)
            self.progress_label.config(
                text=progress,
                fg=theme.COLORS["text_muted"] if not playing else (
                    theme.COLORS["danger"] if player.paused else theme.COLORS["primary"]))

        count = commands.count_commands(macro.commands) if macro else 0
        key = (playing, self.selected_id, self.app.hotkey_display(), count,
               player.paused, player.paused_reason)
        if key == self._last_key:
            return
        self._last_key = key
        hotkey = self.app.hotkey_display()
        if playing:
            if player.state is not None and player.state.macro_id != self.selected_id:
                self.bar.set_segments([
                    {"text": "正在运行「%s」" % player.current_name},
                ])
            elif player.paused:
                self.bar.set_segments([
                    {"text": "已暂停 · 点「单步」执行一条，点顶部「继续」恢复运行，按 "},
                    {"chip": hotkey, "color": theme.COLORS["accent"]},
                    {"text": " 停止"},
                ])
            else:
                self.bar.set_segments([
                    {"text": "按 "},
                    {"chip": hotkey, "color": theme.COLORS["accent"]},
                    {"text": " 键停止运行「%s」" % player.current_name},
                ])
        elif macro:
            self.bar.set_segments([
                {"text": "按 "},
                {"chip": hotkey, "color": theme.COLORS["accent"]},
                {"text": " 键或点击 "},
                {"text": "▶ 播放", "color": theme.COLORS["accent"]},
                {"text": " 运行「%s」（%d 条命令）" % (macro.name, count)},
            ])
        else:
            self.bar.set_segments([{"text": "先新建一条脚本，再添加命令搭好流程"}])

"""模板截图管理：缩略图列表、预览、单张删除与脚本引用统计。"""

import os
import tkinter as tk
from tkinter import messagebox

from PIL import Image, ImageTk

from .. import commands, config, theme
from .common import WHITE, center_over, make_scroll_area


def _size_text(size):
    if size >= 1024 * 1024:
        return "%.1f MB" % (size / 1024.0 / 1024.0)
    if size >= 1024:
        return "%.0f KB" % (size / 1024.0)
    return "%d B" % size


class TemplateManagerDialog:
    """管理 ~/.liandianqi/templates 下的图像识别模板。"""

    def __init__(self, app):
        self.app = app
        self._thumbs = []
        self._refs = {}
        self._files = []

        self.top = tk.Toplevel(app.root)
        self.top.title("模板截图管理")
        self.top.configure(bg=WHITE)
        self.top.transient(app.root)
        self.top.geometry("%dx%d" % (theme.px(720), theme.px(540)))
        self.top.minsize(theme.px(620), theme.px(420))

        header = tk.Frame(self.top, bg=WHITE)
        header.pack(fill="x", padx=theme.px(18), pady=(theme.px(14), theme.px(6)))
        self.summary = tk.Label(header, text="", bg=WHITE, fg=theme.COLORS["text"],
                                font=theme.font(11, True), anchor="w")
        self.summary.pack(side="left")
        self._button(header, "关闭", self.top.destroy, primary=False).pack(
            side="right", padx=(theme.px(6), 0))
        self._button(header, "全部清除", self._clear_all, primary=False).pack(
            side="right", padx=(theme.px(6), 0))
        self._button(header, "刷新", self.reload, primary=True).pack(side="right")

        self.list_area, self.list_inner = make_scroll_area(self.top)
        self.list_area.pack(fill="both", expand=True, padx=theme.px(18),
                            pady=(0, theme.px(14)))

        self.empty = tk.Frame(self.top, bg=WHITE)
        tk.Label(self.empty, text="还没有模板截图\n可在「图像识别点击」命令里点击「截屏」采集",
                 bg=WHITE, fg=theme.COLORS["text_muted"], font=theme.font(11),
                 justify="center").pack(expand=True)

        self._center()
        self.reload()

    # ------------------------------------------------------------ 布局
    def _button(self, parent, text, command, primary=True):
        bg = theme.COLORS["primary"] if primary else "#8FA79C"
        return tk.Button(parent, text=text, command=command, bg=bg, fg="#FFFFFF",
                         activebackground=bg, activeforeground="#FFFFFF",
                         relief="flat", bd=0, font=theme.font(9, True),
                         padx=theme.px(12), pady=theme.px(3), cursor="hand2")

    def _small_button(self, parent, text, command, danger=False):
        bg = theme.COLORS["danger"] if danger else "#EAF7F0"
        fg = "#FFFFFF" if danger else theme.COLORS["primary"]
        return tk.Button(parent, text=text, command=command, bg=bg, fg=fg,
                         activebackground=theme.COLORS["primary"],
                         activeforeground="#FFFFFF", relief="flat", bd=0,
                         font=theme.font(9), padx=theme.px(8), pady=theme.px(2),
                         cursor="hand2")

    def _center(self):
        self.top.update_idletasks()
        w, h = self.top.winfo_width(), self.top.winfo_height()
        x = self.app.root.winfo_x() + (self.app.root.winfo_width() - w) // 2
        y = self.app.root.winfo_y() + (self.app.root.winfo_height() - h) // 3
        self.top.geometry("+%d+%d" % (max(0, x), max(0, y)))

    # ------------------------------------------------------------ 数据
    def _build_refs(self):
        refs = {}
        for macro in self.app.store.macros:
            if not getattr(macro, "is_script", False):
                continue
            for _path, cmd, _depth in commands.flat_walk(macro.commands):
                if cmd.get("type") not in ("image", "if"):
                    continue
                image = cmd.get("image", "")
                if not image:
                    continue
                key = os.path.normcase(os.path.abspath(image))
                refs.setdefault(key, set()).add(macro.name)
        return refs

    def _ref_names(self, path):
        key = os.path.normcase(os.path.abspath(path))
        return sorted(self._refs.get(key, ()))

    def reload(self):
        for child in self.list_inner.winfo_children():
            child.destroy()
        self._thumbs = []
        self._refs = self._build_refs()

        if config.TEMPLATES_DIR.exists():
            self._files = sorted(
                [p for p in config.TEMPLATES_DIR.iterdir() if p.is_file()],
                key=lambda p: p.name.lower())
        else:
            self._files = []

        count = len(self._files)
        total = 0
        for path in self._files:
            try:
                total += path.stat().st_size
            except OSError:
                pass
        self.summary.config(text="共 %d 张截图 · 占用 %s" % (count, _size_text(total)))

        if not self._files:
            self.list_area.pack_forget()
            self.empty.pack(fill="both", expand=True)
            return
        self.empty.pack_forget()
        self.list_area.pack(fill="both", expand=True, padx=theme.px(18),
                            pady=(0, theme.px(14)))
        for path in self._files:
            self._make_row(path)

    def _make_row(self, path):
        row = tk.Frame(self.list_inner, bg=theme.COLORS["surface"])
        row.pack(fill="x", pady=theme.px(3))

        thumb_box = tk.Frame(row, bg=theme.COLORS["surface"], width=theme.px(76),
                             height=theme.px(56))
        thumb_box.pack(side="left", padx=theme.px(10), pady=theme.px(6))
        thumb_box.pack_propagate(False)
        thumb = tk.Label(thumb_box, bg=theme.COLORS["surface"])
        thumb.pack(expand=True)
        try:
            image = Image.open(path)
            image.thumbnail((theme.px(74), theme.px(54)), Image.LANCZOS)
            photo = ImageTk.PhotoImage(image.convert("RGB"))
            self._thumbs.append(photo)
            thumb.config(image=photo)
        except Exception:
            thumb.config(text="无法预览", fg=theme.COLORS["text_muted"],
                         font=theme.font(8))

        btns = tk.Frame(row, bg=theme.COLORS["surface"])
        btns.pack(side="right", padx=theme.px(10))
        self._small_button(btns, "删除", lambda p=path: self._delete(p),
                           danger=True).pack(side="right")
        self._small_button(btns, "预览", lambda p=path: self._preview(p)).pack(
            side="right", padx=(0, theme.px(6)))

        info = tk.Frame(row, bg=theme.COLORS["surface"])
        info.pack(side="left", fill="both", expand=True, pady=theme.px(6))
        tk.Label(info, text=path.name, bg=theme.COLORS["surface"],
                 fg=theme.COLORS["text"], font=theme.font(10, True), anchor="w").pack(
            anchor="w")
        try:
            with Image.open(path) as im:
                size_text = "%d × %d" % im.size
        except Exception:
            size_text = "尺寸未知"
        try:
            bytes_text = _size_text(path.stat().st_size)
        except OSError:
            bytes_text = "-"
        tk.Label(info, text="%s · %s" % (size_text, bytes_text),
                 bg=theme.COLORS["surface"], fg=theme.COLORS["text_muted"],
                 font=theme.font(8), anchor="w").pack(anchor="w")
        refs = self._ref_names(path)
        ref_text = ("被引用：%s" % "、".join(refs)) if refs else "未被任何脚本引用"
        tk.Label(info, text=ref_text, bg=theme.COLORS["surface"],
                 fg=theme.COLORS["text_muted"] if not refs else theme.COLORS["primary"],
                 font=theme.font(8), anchor="w").pack(anchor="w")

    # ------------------------------------------------------------ 操作
    def _preview(self, path):
        try:
            image = Image.open(path).convert("RGB")
        except Exception as exc:
            messagebox.showerror("预览失败", str(exc), parent=self.top)
            return
        width, height = image.size
        max_w, max_h = theme.px(860), theme.px(620)
        scale = min(1.0, float(max_w) / width, float(max_h) / height)
        if scale < 1.0:
            image = image.resize((max(1, int(width * scale)),
                                  max(1, int(height * scale))), Image.LANCZOS)
        photo = ImageTk.PhotoImage(image)
        top = tk.Toplevel(self.top)
        top.title("预览 - %s" % path.name)
        top.configure(bg="#111111")
        label = tk.Label(top, image=photo, bg="#111111")
        label.image = photo
        label.pack()
        tk.Label(top, text="%s · %d × %d · %s" % (
            path.name, width, height, _size_text(path.stat().st_size)),
            bg="#111111", fg="#DDDDDD", font=theme.font(9)).pack(pady=theme.px(6))
        center_over(top, self.top)

    def _delete(self, path):
        refs = self._ref_names(path)
        message = "确定删除模板截图「%s」吗？" % path.name
        if refs:
            message += "\n\n以下脚本正在引用它：\n%s" % "、".join(refs)
        if not messagebox.askyesno("删除模板", message, parent=self.top):
            return
        try:
            path.unlink()
        except OSError as exc:
            messagebox.showerror("删除失败", str(exc), parent=self.top)
            return
        self.reload()

    def _clear_all(self):
        count, size = config.templates_info()
        if count == 0:
            messagebox.showinfo("全部清除", "当前没有可清理的截图文件。", parent=self.top)
            return
        if not messagebox.askyesno(
                "全部清除",
                "将删除全部 %d 张模板截图（共 %.1f MB）。\n\n"
                "已有脚本中的图像识别 / 条件判断命令将无法再使用这些截图，"
                "确定继续吗？" % (count, size / 1024.0 / 1024.0),
                parent=self.top):
            return
        removed, freed = config.clear_templates()
        messagebox.showinfo("全部清除",
                            "已清除 %d 个截图文件，释放 %.1f MB。"
                            % (removed, freed / 1024.0 / 1024.0), parent=self.top)
        self.reload()

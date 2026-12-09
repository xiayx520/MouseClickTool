"""命令（积木）参数编辑对话框。"""

import os
import queue
import shutil
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from pynput import keyboard

from .. import commands, config, theme
from ..engine import SPECIAL_KEYS
from .region_picker import RegionPicker

LABEL_W = 12

# pynput 的修饰键名 -> 组合键字符串中使用的名字
MODIFIER_NAMES = {
    "ctrl": "ctrl", "ctrl_l": "ctrl", "ctrl_r": "ctrl",
    "shift": "shift", "shift_l": "shift", "shift_r": "shift",
    "alt": "alt", "alt_l": "alt", "alt_r": "alt", "alt_gr": "alt",
    "cmd": "win", "cmd_l": "win", "cmd_r": "win",
}


def _modifier_name(key):
    return MODIFIER_NAMES.get(getattr(key, "name", None))


def _main_key_name(key):
    """把按下的主键转换为命令使用的按键名。"""
    if isinstance(key, keyboard.Key):
        name = key.name
        return name if name in SPECIAL_KEYS else None
    if isinstance(key, keyboard.KeyCode):
        vk = getattr(key, "vk", None)
        if vk is not None:
            if 65 <= vk <= 90:          # 字母键（按住 Ctrl 时 char 会变成控制字符）
                return chr(vk + 32)
            if 48 <= vk <= 57:          # 主键盘数字
                return chr(vk)
            if 96 <= vk <= 105:         # 小键盘数字
                return chr(vk - 48)
        char = getattr(key, "char", None)
        if (char and len(char) == 1 and char.isascii()
                and char.isprintable() and not char.isspace()):
            return char.lower()
    return None


class CommandDialog:
    """编辑或新增一条命令。on_ok 接收 (容器路径 或 None, 命令字典)。"""

    def __init__(self, app, cmd, containers=None, on_ok=None,
                 title="编辑命令", allow_container=False):
        self.app = app
        self.cmd = dict(cmd)
        self.on_ok = on_ok
        self.containers = containers or []
        self.allow_container = allow_container
        self._getters = {}
        # 按键录入状态
        self._capturing = False
        self._capture_listener = None
        self._capture_queue = None
        self._capture_var = None
        self._capture_button = None
        self._capture_backup = ""
        self._held_mods = set()

        self.top = tk.Toplevel(app.root)
        self.top.title(title)
        self.top.configure(bg="#FFFFFF")
        self.top.resizable(False, False)
        self.top.transient(app.root)

        wrapper = tk.Frame(self.top, bg="#FFFFFF")
        wrapper.pack(fill="both", expand=True, padx=theme.px(20), pady=theme.px(16))

        tk.Label(wrapper, text=commands.type_label(self.cmd.get("type")),
                 bg="#FFFFFF", fg=theme.COLORS["primary"],
                 font=theme.font(12, True)).grid(row=0, column=0, columnspan=3,
                                                 sticky="w", pady=(0, theme.px(8)))

        row = 1
        if self.allow_container and self.containers:
            self._container_box = self._make_container_field(wrapper, row)
            row += 1

        for field in commands.COMMAND_SPECS[self.cmd["type"]]["fields"]:
            row += self._make_field(wrapper, field, row)

        btns = tk.Frame(wrapper, bg="#FFFFFF")
        btns.grid(row=row, column=0, columnspan=3, sticky="e", pady=(theme.px(14), 0))
        self._button(btns, "取消", self._cancel, primary=False).pack(side="right",
                                                                     padx=theme.px(6))
        self._button(btns, "确定", self._ok, primary=True).pack(side="right")

        self.top.bind("<Return>", self._on_return)
        self.top.bind("<Escape>", self._on_escape)
        self.top.bind("<Destroy>", self._on_destroy, add="+")
        self._center()
        self.top.grab_set()
        self.top.focus_force()

    # ------------------------------------------------------ 字段构建
    def _make_container_field(self, parent, row):
        tk.Label(parent, text="添加到", bg="#FFFFFF", fg=theme.COLORS["text"],
                 font=theme.font(10), anchor="e", width=LABEL_W).grid(
            row=row, column=0, sticky="e", pady=theme.px(6), padx=(0, theme.px(8)))
        labels = [c[0] for c in self.containers]
        box = ttk.Combobox(parent, values=labels, state="readonly", width=26,
                           font=theme.font(10))
        box.current(0)
        box.grid(row=row, column=1, columnspan=2, sticky="we", pady=theme.px(6))
        return box

    def _make_field(self, parent, field, row):
        """构建一个字段，返回占用的行数。"""
        key, label, kind = field["key"], field["label"], field["kind"]
        tk.Label(parent, text=label, bg="#FFFFFF", fg=theme.COLORS["text"],
                 font=theme.font(10), anchor="e", width=LABEL_W).grid(
            row=row, column=0, sticky="e", pady=theme.px(6), padx=(0, theme.px(8)))
        value = self.cmd.get(key, field["default"])
        hint = field.get("hint")
        rows = 1

        if kind in ("int", "float"):
            var = tk.StringVar(value=str(value))
            entry = tk.Entry(parent, textvariable=var, width=28, font=theme.font(10),
                             relief="solid", bd=1)
            entry.grid(row=row, column=1, columnspan=2, sticky="we", pady=theme.px(6))
            self._getters[key] = (lambda v=var, k=kind: self._to_number(v.get(), k))

        elif kind in ("text", "file"):
            var = tk.StringVar(value=str(value))
            entry = tk.Entry(parent, textvariable=var, width=22, font=theme.font(10),
                             relief="solid", bd=1)
            entry.grid(row=row, column=1, sticky="we", pady=theme.px(6))
            if kind == "file":
                self._small_button(parent, "浏览…", lambda v=var: self._browse_file(v)).grid(
                    row=row, column=2, padx=(theme.px(6), 0))
            self._getters[key] = (lambda v=var: v.get().strip())

        elif kind == "hotkey":
            var = tk.StringVar(value=str(value))
            entry = tk.Entry(parent, textvariable=var, width=16, font=theme.font(10),
                             relief="solid", bd=1, state="readonly",
                             readonlybackground="#F4F7F5")
            entry.grid(row=row, column=1, sticky="we", pady=theme.px(6))
            entry.bind("<Button-1>", lambda e, v=var: self._start_capture(v))
            self._capture_button = self._small_button(
                parent, "录入按键", lambda v=var: self._toggle_capture(v))
            self._capture_button.grid(row=row, column=2, padx=(theme.px(6), 0))
            self._getters[key] = (lambda v=var: v.get().strip())

        elif kind == "choice":
            options = field["options"]
            labels = [text for _val, text in options]
            box = ttk.Combobox(parent, values=labels, state="readonly", width=26,
                               font=theme.font(10))
            current = 0
            for i, (val, _text) in enumerate(options):
                if val == value:
                    current = i
            box.current(current)
            box.grid(row=row, column=1, columnspan=2, sticky="we", pady=theme.px(6))
            self._getters[key] = (lambda b=box, o=options: o[b.current()][0])

        elif kind == "image":
            var = tk.StringVar(value=str(value))
            entry = tk.Entry(parent, textvariable=var, width=16, font=theme.font(10),
                             relief="solid", bd=1, state="readonly",
                             readonlybackground="#F4F7F5")
            entry.grid(row=row, column=1, sticky="we", pady=theme.px(6))
            holder = tk.Frame(parent, bg="#FFFFFF")
            holder.grid(row=row, column=2, padx=(theme.px(6), 0))
            self._small_button(holder, "选文件", lambda v=var: self._pick_image(v)).pack(
                side="left")
            self._small_button(holder, "截屏", lambda v=var: self._capture(v)).pack(
                side="left", padx=(theme.px(4), 0))
            self._getters[key] = (lambda v=var: v.get().strip())

        else:  # 兜底
            var = tk.StringVar(value=str(value))
            tk.Entry(parent, textvariable=var, width=28, font=theme.font(10),
                     relief="solid", bd=1).grid(row=row, column=1, columnspan=2,
                                                sticky="we", pady=theme.px(6))
            self._getters[key] = (lambda v=var: v.get().strip())

        if hint:
            tk.Label(parent, text=hint, bg="#FFFFFF", fg=theme.COLORS["text_muted"],
                     font=theme.font(8), anchor="w").grid(
                row=row + 1, column=1, columnspan=2, sticky="w")
            rows += 1
        return rows

    def _button(self, parent, text, command, primary=True):
        bg = theme.COLORS["primary"] if primary else "#8FA79C"
        btn = tk.Button(parent, text=text, command=command, bg=bg, fg="#FFFFFF",
                        activebackground=bg, activeforeground="#FFFFFF",
                        relief="flat", bd=0, font=theme.font(10, True),
                        padx=theme.px(16), pady=theme.px(4), cursor="hand2")
        return btn

    def _small_button(self, parent, text, command):
        return tk.Button(parent, text=text, command=command, bg="#EAF7F0",
                         fg=theme.COLORS["primary"], activebackground="#D7EFE3",
                         relief="flat", bd=0, font=theme.font(9), padx=theme.px(8),
                         pady=theme.px(2), cursor="hand2")

    # ------------------------------------------------------ 按键录入
    def _toggle_capture(self, var):
        if self._capturing:
            self._stop_capture(restore=True)
        else:
            self._start_capture(var)

    def _start_capture(self, var):
        if self._capturing:
            return
        self._capturing = True
        self._capture_var = var
        self._capture_backup = var.get()
        self._capture_queue = queue.Queue()
        self._held_mods = set()
        self._pause_hotkeys(True)
        try:
            var.set("等待按键…")
        except tk.TclError:
            pass
        if self._capture_button is not None:
            try:
                self._capture_button.config(text="请按键…")
            except tk.TclError:
                pass
        self._capture_listener = None
        try:
            self._capture_listener = keyboard.Listener(
                on_press=self._on_capture_press, on_release=self._on_capture_release)
            self._capture_listener.daemon = True
            self._capture_listener.start()
        except Exception as exc:
            self._stop_capture(restore=True)
            messagebox.showerror("录入按键", "无法监听键盘：%s" % exc, parent=self.top)
            return
        self._poll_capture()

    def _poll_capture(self):
        if not self._capturing:
            return
        combo = None
        try:
            combo = self._capture_queue.get_nowait()
        except queue.Empty:
            try:
                self.top.after(50, self._poll_capture)
            except tk.TclError:
                pass
            return
        var = self._capture_var
        self._stop_capture()
        if var is not None:
            try:
                var.set(combo)
            except tk.TclError:
                pass

    def _on_capture_press(self, key):
        if not self._capturing:
            return
        mod = _modifier_name(key)
        if mod:
            self._held_mods.add(mod)
            return
        main = _main_key_name(key)
        if not main:
            return
        order = [m for m in ("ctrl", "shift", "alt", "win") if m in self._held_mods]
        self._capture_queue.put("+".join(order + [main]))

    def _on_capture_release(self, key):
        mod = _modifier_name(key)
        if mod:
            self._held_mods.discard(mod)

    def _stop_capture(self, restore=False):
        was_capturing = self._capturing
        self._capturing = False
        listener = self._capture_listener
        self._capture_listener = None
        if listener is not None:
            try:
                listener.stop()
            except Exception:
                pass
        self._pause_hotkeys(False)
        if self._capture_button is not None:
            try:
                self._capture_button.config(text="录入按键")
            except tk.TclError:
                pass
        if restore and was_capturing and self._capture_var is not None:
            try:
                self._capture_var.set(self._capture_backup)
            except tk.TclError:
                pass
        self._capture_var = None

    def _pause_hotkeys(self, paused):
        try:
            self.app.hotkeys.paused = paused
        except Exception:
            pass

    def _on_return(self, event):
        if self._capturing:
            return "break"
        self._ok()

    def _on_escape(self, event):
        if self._capturing:
            return "break"
        self._cancel()

    def _on_destroy(self, event):
        if event.widget is self.top:
            self._stop_capture()

    # ------------------------------------------------------ 交互
    def _to_number(self, text, kind):
        text = (text or "").strip()
        try:
            return int(float(text)) if kind == "int" else float(text)
        except ValueError:
            return 0 if kind == "int" else 0.0

    def _browse_file(self, var):
        path = filedialog.askopenfilename(
            title="选择程序或文件",
            filetypes=[("可执行文件", "*.exe *.bat *.cmd *.lnk"), ("所有文件", "*.*")],
            parent=self.top)
        if path:
            var.set(path)

    def _pick_image(self, var):
        path = filedialog.askopenfilename(
            title="选择模板图片",
            filetypes=[("图片", "*.png *.jpg *.jpeg *.bmp"), ("所有文件", "*.*")],
            parent=self.top)
        if path:
            var.set(self._import_template(path))

    def _capture(self, var):
        self.top.withdraw()
        try:
            RegionPicker(self.app.root,
                         on_done=lambda p: self._after_capture(var, p),
                         on_cancel=self._restore,
                         on_error=self._after_capture_error)
        except Exception as exc:
            # 截图工具启动失败也必须把对话框恢复，避免用户看到界面“消失”
            self._restore()
            messagebox.showerror("截屏", "无法启动截图：%s" % exc, parent=self.top)

    def _restore(self):
        self.top.deiconify()
        self.top.lift()
        try:
            self.top.grab_set()
        except tk.TclError:
            pass

    def _after_capture(self, var, path):
        var.set(path)
        self._restore()

    def _after_capture_error(self, msg):
        self._restore()
        messagebox.showerror("截屏", "截图失败：%s" % msg, parent=self.top)

    def _import_template(self, src):
        """把模板图片复制到数据目录，返回新路径。"""
        try:
            config.TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
            name = os.path.basename(src)
            dst = config.TEMPLATES_DIR / name
            if os.path.abspath(src) != os.path.abspath(str(dst)):
                shutil.copy2(src, str(dst))
            return str(dst)
        except Exception:
            return src

    def _center(self):
        self.top.update_idletasks()
        w, h = self.top.winfo_width(), self.top.winfo_height()
        x = self.app.root.winfo_x() + (self.app.root.winfo_width() - w) // 2
        y = self.app.root.winfo_y() + (self.app.root.winfo_height() - h) // 3
        self.top.geometry("+%d+%d" % (max(0, x), max(0, y)))

    def _ok(self):
        self._stop_capture(restore=True)
        cmd = dict(self.cmd)
        for key, getter in self._getters.items():
            cmd[key] = getter()
        container = None
        if self.allow_container and self.containers:
            container = self.containers[self._container_box.current()][1]
        self.top.grab_release()
        self.top.destroy()
        if self.on_ok:
            self.on_ok(container, cmd)

    def _cancel(self):
        self._stop_capture(restore=True)
        try:
            self.top.grab_release()
            self.top.destroy()
        except Exception:
            pass

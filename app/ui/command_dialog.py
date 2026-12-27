"""命令（积木）参数编辑对话框。"""

import json
import queue
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image
from pynput import keyboard

from .. import commands, config, template_store, theme, vision
from ..engine import SPECIAL_KEYS
from .region_picker import PointPicker, RectPicker, RegionPicker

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
        self._field_vars = {}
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
            self._field_vars[key] = var
            fields = commands.COMMAND_SPECS[self.cmd["type"]]["fields"]
            has_y = any(f["key"] == "y" for f in fields)
            entry = tk.Entry(parent, textvariable=var, width=28, font=theme.font(10),
                             relief="solid", bd=1)
            if key == "x" and has_y:
                entry.grid(row=row, column=1, sticky="we", pady=theme.px(6))
                self._small_button(parent, "拾取坐标", self._pick_point).grid(
                    row=row, column=2, padx=(theme.px(6), 0))
            else:
                entry.grid(row=row, column=1, columnspan=2, sticky="we",
                           pady=theme.px(6))
            self._getters[key] = (lambda v=var, k=kind: self._to_number(v.get(), k))

        elif kind == "text" or kind == "file":
            var = tk.StringVar(value=str(value))
            entry = tk.Entry(parent, textvariable=var, width=22, font=theme.font(10),
                             relief="solid", bd=1)
            entry.grid(row=row, column=1, sticky="we", pady=theme.px(6))
            if kind == "file":
                self._small_button(parent, "浏览…", lambda v=var: self._browse_file(v)).grid(
                    row=row, column=2, padx=(theme.px(6), 0))
            self._getters[key] = (lambda v=var: v.get().strip())

        elif kind == "bool":
            var = tk.BooleanVar(value=bool(value))
            self._field_vars[key] = var
            tk.Checkbutton(parent, variable=var, bg="#FFFFFF",
                           activebackground="#FFFFFF").grid(
                row=row, column=1, sticky="w", pady=theme.px(6))
            self._getters[key] = (lambda v=var: bool(v.get()))

        elif kind == "script":
            entries = []
            try:
                for macro in self.app.store.macros:
                    if getattr(macro, "is_script", False) or macro.id == str(value):
                        entries.append((macro.name, macro.id))
            except Exception:
                entries = []
            labels = ["%s（%s）" % (name, mid) for name, mid in entries]
            current = 0
            for i, (name, mid) in enumerate(entries):
                if mid == str(value):
                    current = i
            box = ttk.Combobox(parent, values=labels, state="readonly", width=26,
                               font=theme.font(10))
            if labels:
                box.current(current)
            box.grid(row=row, column=1, columnspan=2, sticky="we", pady=theme.px(6))
            self._getters[key] = (
                lambda b=box, items=entries, raw=str(value):
                items[b.current()][1] if items and b.current() >= 0 else raw)

        elif kind == "mapping":
            initial = value if isinstance(value, dict) else {}
            var = tk.StringVar(value=json.dumps(initial, ensure_ascii=False))
            self._field_vars[key] = var
            tk.Entry(parent, textvariable=var, width=28, font=theme.font(10),
                     relief="solid", bd=1).grid(
                row=row, column=1, columnspan=2, sticky="we", pady=theme.px(6))
            self._getters[key] = (lambda v=var: self._parse_mapping(v.get()))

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
            self._field_vars[key] = var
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
            self._small_button(holder, "测试", lambda v=var: self._test_match(v)).pack(
                side="left", padx=(theme.px(4), 0))
            self._getters[key] = (lambda v=var: v.get().strip())

        elif kind == "region":
            var = tk.StringVar(value=str(value))
            self._field_vars[key] = var
            entry = tk.Entry(parent, textvariable=var, width=16, font=theme.font(10),
                             relief="solid", bd=1, state="readonly",
                             readonlybackground="#F4F7F5")
            entry.grid(row=row, column=1, sticky="we", pady=theme.px(6))
            holder = tk.Frame(parent, bg="#FFFFFF")
            holder.grid(row=row, column=2, padx=(theme.px(6), 0))
            self._small_button(holder, "框选", lambda v=var: self._pick_region(v)).pack(
                side="left")
            self._small_button(holder, "清除", lambda v=var: v.set("")).pack(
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
        for name in ("hotkeys", "stop_hotkeys"):
            try:
                getattr(self.app, name).paused = paused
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
        if "${" in text:
            return text
        try:
            return int(float(text)) if kind == "int" else float(text)
        except ValueError:
            return 0 if kind == "int" else 0.0

    def _parse_mapping(self, text):
        raw = (text or "").strip()
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            raise ValueError("参数必须是 JSON 对象，例如 {\"count\": \"n + 1\"}")
        if not isinstance(data, dict):
            raise ValueError("参数必须是 JSON 对象，例如 {\"count\": \"n + 1\"}")
        result = {}
        for key, value in data.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError("参数名必须是非空字符串")
            if not isinstance(value, str):
                raise ValueError("参数「%s」的值必须是表达式字符串（用引号包裹）" % key)
            result[key.strip()] = value
        return result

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
            try:
                var.set(self._import_template(path))
            except Exception as exc:
                messagebox.showerror("选择模板", "无法复制模板图片：%s" % exc,
                                     parent=self.top)

    def _pick_point(self):
        """隐藏对话框，让用户单击屏幕拾取 X/Y 坐标。"""
        x_var = self._field_vars.get("x")
        y_var = self._field_vars.get("y")
        if x_var is None or y_var is None:
            return
        self.top.withdraw()
        try:
            PointPicker(self.app.root,
                        on_done=lambda x, y: self._after_pick_point(x_var, y_var, x, y),
                        on_cancel=self._restore)
        except Exception as exc:
            self._restore()
            messagebox.showerror("拾取坐标", "无法启动取点工具：%s" % exc, parent=self.top)

    def _after_pick_point(self, x_var, y_var, x, y):
        x_var.set(str(x))
        y_var.set(str(y))
        self._restore()

    def _pick_region(self, var):
        """隐藏对话框，让用户框选找图搜索区域。"""
        self.top.withdraw()
        try:
            RectPicker(self.app.root,
                       on_done=lambda l, t, r, b: self._after_pick_region(var, l, t, r, b),
                       on_cancel=self._restore)
        except Exception as exc:
            self._restore()
            messagebox.showerror("搜索区域", "无法启动框选工具：%s" % exc, parent=self.top)

    def _after_pick_region(self, var, left, top, right, bottom):
        width, height = right - left, bottom - top
        var.set("%d,%d,%d,%d" % (left, top, right, bottom))
        self._restore()
        image_var = self._field_vars.get("image")
        ref = image_var.get().strip() if image_var is not None else ""
        if not ref:
            return
        try:
            image_path = template_store.resolve_template_ref(ref)
            with Image.open(image_path) as image:
                template_w, template_h = image.size
        except Exception:
            return
        if width < template_w or height < template_h:
            if messagebox.askyesno(
                    "搜索区域",
                    "所选区域 %d×%d 比模板 %d×%d 小，区域内放不下模板，匹配会失败。\n\n"
                    "是否清除搜索区域，改为全屏搜索？"
                    % (width, height, template_w, template_h), parent=self.top):
                var.set("")

    def _read_region(self):
        region_var = self._field_vars.get("region")
        text = region_var.get().strip() if region_var is not None else ""
        if not text:
            return "", None
        return text, vision.parse_region(text)

    def _read_threshold(self):
        threshold_var = self._field_vars.get("threshold")
        if threshold_var is not None:
            try:
                return float(threshold_var.get())
            except (TypeError, ValueError):
                pass
        return 0.9

    @staticmethod
    def _match_result_text(hit, threshold, prefix=""):
        x, y, score = hit
        return ("%s相似度：%.3f（阈值 %.2f）\n匹配位置：(%d, %d)\n结果：%s"
                % (prefix, score, threshold, x, y,
                   "找到目标" if score >= threshold else "未达到阈值"))

    def _test_match(self, var):
        """立即在屏幕上测试模板匹配，显示相似度与命中位置。"""
        ref = var.get().strip()
        if not ref:
            messagebox.showinfo("测试匹配", "请先选择模板截图。", parent=self.top)
            return
        try:
            template_path = template_store.resolve_template_ref(ref)
        except Exception as exc:
            messagebox.showerror("测试匹配", "模板引用无效：%s" % exc, parent=self.top)
            return
        region_text, region = self._read_region()
        if region_text and region is None:
            messagebox.showwarning("测试匹配", "搜索区域格式不正确，请重新框选。",
                                   parent=self.top)
            return
        threshold = self._read_threshold()

        # 先隐藏对话框再截屏，避免对话框本身遮挡要识别的目标
        self.top.withdraw()
        self.top.update_idletasks()
        self.top.update()
        time.sleep(0.15)
        try:
            screen = vision.grab_screen()
            template = vision.load_template(str(template_path))
        except Exception as exc:
            self._restore()
            messagebox.showerror("测试匹配", "无法截屏或读取模板：%s" % exc,
                                 parent=self.top)
            return
        self._restore()

        template_h, template_w = template.shape[:2]
        if region is not None:
            region_w = region[2] - region[0]
            region_h = region[3] - region[1]
            if region_w < template_w or region_h < template_h:
                if not messagebox.askyesno(
                        "测试匹配",
                        "搜索区域 %d×%d 小于模板 %d×%d，区域内放不下模板，"
                        "无法匹配。\n\n是否清除搜索区域，改为全屏查找？"
                        % (region_w, region_h, template_w, template_h),
                        parent=self.top):
                    return
                region_var = self._field_vars.get("region")
                if region_var is not None:
                    region_var.set("")
                region = None

        hit = vision.match_template(screen, template, threshold=None, region=region)
        if hit is None:
            messagebox.showinfo("测试匹配", "模板图片无效或尺寸异常，无法匹配。",
                                parent=self.top)
            return
        x, y, score = hit
        if score >= threshold:
            messagebox.showinfo("测试匹配", self._match_result_text(hit, threshold),
                                parent=self.top)
            return

        # 区域搜索未达标时，再全屏找一次，判断模板是否在搜索区域之外
        full_hit = vision.match_template(screen, template, threshold=None, region=None)
        if (region is not None and full_hit is not None
                and full_hit[2] >= threshold and full_hit[2] > score + 0.02):
            fx, fy, fscore = full_hit
            if messagebox.askyesno(
                    "测试匹配",
                    "搜索区域内未找到（最佳相似度 %.3f）。\n"
                    "但在全屏位置 (%d, %d) 找到目标（相似度 %.3f）。\n\n"
                    "是否清除搜索区域，改为全屏搜索？"
                    % (score, fx, fy, fscore), parent=self.top):
                region_var = self._field_vars.get("region")
                if region_var is not None:
                    region_var.set("")
                messagebox.showinfo(
                    "测试匹配",
                    self._match_result_text(full_hit, threshold,
                                            "已清除搜索区域。\n"),
                    parent=self.top)
            return
        messagebox.showinfo("测试匹配", self._match_result_text(hit, threshold),
                            parent=self.top)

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
        try:
            ref = template_store.path_to_ref(path)
        except Exception as exc:
            self._restore()
            messagebox.showerror("截屏", "无法转换为模板引用：%s" % exc, parent=self.top)
            return
        var.set(ref)
        self._restore()

    def _after_capture_error(self, msg):
        self._restore()
        messagebox.showerror("截屏", "截图失败：%s" % msg, parent=self.top)

    def _import_template(self, src):
        """把模板图片复制到数据目录，返回便携引用 templates/<文件名>。"""
        return template_store.import_template_file(src)

    def _center(self):
        self.top.update_idletasks()
        w, h = self.top.winfo_width(), self.top.winfo_height()
        x = self.app.root.winfo_x() + (self.app.root.winfo_width() - w) // 2
        y = self.app.root.winfo_y() + (self.app.root.winfo_height() - h) // 3
        self.top.geometry("+%d+%d" % (max(0, x), max(0, y)))

    def _ok(self):
        self._stop_capture(restore=True)
        cmd = dict(self.cmd)
        try:
            for key, getter in self._getters.items():
                cmd[key] = getter()
        except ValueError as exc:
            messagebox.showwarning("参数格式", str(exc), parent=self.top)
            return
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

"""自定义绘制控件与矢量图标：圆角按钮、开关、导航标签、操作条等。

Tk 原生控件外观较朴素，这里统一用 Canvas 手绘，得到扁平、圆角的现代外观。
所有尺寸均以 96 DPI 为基准，通过 theme.px() 在实际 DPI 下等比放大。
"""

import math
import re
import tkinter as tk
import tkinter.font as tkfont

from . import theme

WHITE = "#FFFFFF"
_FONT_CACHE = {}

# 文本拆分为可换行的片段：英文/数字连写作为一个整体，中文按单字拆分
_TOKEN_RE = re.compile(r"[A-Za-z0-9_\-./\\:%@#&+=]+|\s|.", re.S)


def ui_font(size=15, bold=False):
    """带缓存的字体对象，用于测量文本宽度。"""
    key = (size, bold)
    if key not in _FONT_CACHE:
        _FONT_CACHE[key] = tkfont.Font(family=theme.FONT_FAMILY, size=size,
                                       weight="bold" if bold else "normal")
    return _FONT_CACHE[key]


# ---------------------------------------------------------------- 基础绘制

def rounded_points(x1, y1, x2, y2, r, tl=True, tr=True, br=True, bl=True, steps=10):
    """生成圆角矩形轮廓点。可分别控制四个角是否圆角。"""
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = []

    def arc(cx, cy, a0, a1):
        for i in range(steps + 1):
            a = math.radians(a0 + (a1 - a0) * i / steps)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))

    if r <= 0:
        return [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]

    if tl:
        arc(x1 + r, y1 + r, 180, 270)
    else:
        pts.append((x1, y1))
    if tr:
        arc(x2 - r, y1 + r, 270, 360)
    else:
        pts.append((x2, y1))
    if br:
        arc(x2 - r, y2 - r, 0, 90)
    else:
        pts.append((x2, y2))
    if bl:
        arc(x1 + r, y2 - r, 90, 180)
    else:
        pts.append((x1, y2))
    return pts


def draw_round_rect(canvas, x1, y1, x2, y2, r=10,
                    tl=True, tr=True, br=True, bl=True, **kw):
    """在 Canvas 上绘制圆角矩形，返回 item id。"""
    flat = []
    for px_, py_ in rounded_points(x1, y1, x2, y2, r, tl, tr, br, bl):
        flat.extend((px_, py_))
    return canvas.create_polygon(flat, **kw)


def draw_pill(canvas, x1, y1, x2, y2, **kw):
    """绘制两端为半圆的药丸形（用于开关、圆角标签）。"""
    return draw_round_rect(canvas, x1, y1, x2, y2, (y2 - y1) / 2, **kw)


# ---------------------------------------------------------------- 矢量图标

def _as_poly(canvas, pts, color, **kw):
    flat = [v for p in pts for v in p]
    return canvas.create_polygon(flat, fill=color, outline="", **kw)


def icon_cursor(canvas, cx, cy, size, color):
    """鼠标箭头图标（鼠标连点）。"""
    s = size
    pts = [
        (cx - 0.42 * s, cy - 0.5 * s),
        (cx - 0.42 * s, cy + 0.34 * s),
        (cx - 0.18 * s, cy + 0.12 * s),
        (cx - 0.02 * s, cy + 0.5 * s),
        (cx + 0.14 * s, cy + 0.42 * s),
        (cx - 0.02 * s, cy + 0.04 * s),
        (cx + 0.3 * s, cy + 0.02 * s),
    ]
    return _as_poly(canvas, pts, color)


def icon_record(canvas, cx, cy, size, color):
    """录制图标（圆环 + 实心点）。"""
    r = size * 0.5
    canvas.create_oval(cx - r, cy - r, cx + r, cy + r,
                       outline=color, width=max(2, theme.px(1.5)))
    rr = size * 0.26
    return canvas.create_oval(cx - rr, cy - rr, cx + rr, cy + rr,
                              fill=color, outline="")


def icon_macro(canvas, cx, cy, size, color):
    """宏图标（闪电）。"""
    s = size
    pts = [
        (cx + 0.1 * s, cy - 0.5 * s),
        (cx - 0.36 * s, cy + 0.06 * s),
        (cx - 0.04 * s, cy + 0.06 * s),
        (cx - 0.14 * s, cy + 0.5 * s),
        (cx + 0.36 * s, cy - 0.1 * s),
        (cx + 0.02 * s, cy - 0.1 * s),
    ]
    return _as_poly(canvas, pts, color)


def icon_script(canvas, cx, cy, size, color):
    """脚本图标（三条带圆点的命令积木）。"""
    s = size
    dot = max(1.5, theme.px(1.4))
    for i, offset in enumerate((-0.34, 0.0, 0.34)):
        y = cy + offset * s
        r = theme.px(2.2)
        canvas.create_oval(cx - 0.42 * s - r, y - r, cx - 0.42 * s + r, y + r,
                           fill=color, outline="")
        canvas.create_line(cx - 0.2 * s, y, cx + 0.44 * s, y, fill=color, width=dot)


def icon_import(canvas, cx, cy, size, color):
    """导入图标（向下的箭头入托盘）。"""
    s = size
    w = max(2, theme.px(1.6))
    canvas.create_line(cx, cy - 0.42 * s, cx, cy + 0.18 * s, fill=color, width=w)
    _as_poly(canvas, [(cx - 0.24 * s, cy + 0.06 * s), (cx + 0.24 * s, cy + 0.06 * s),
                      (cx, cy + 0.42 * s)], color)
    canvas.create_line(cx - 0.4 * s, cy + 0.44 * s, cx + 0.4 * s, cy + 0.44 * s,
                       fill=color, width=w)


def icon_export(canvas, cx, cy, size, color):
    """导出图标（向上的箭头出托盘）。"""
    s = size
    w = max(2, theme.px(1.6))
    canvas.create_line(cx, cy + 0.18 * s, cx, cy - 0.42 * s, fill=color, width=w)
    _as_poly(canvas, [(cx - 0.24 * s, cy - 0.06 * s), (cx + 0.24 * s, cy - 0.06 * s),
                      (cx, cy - 0.42 * s)], color)
    canvas.create_line(cx - 0.4 * s, cy + 0.44 * s, cx + 0.4 * s, cy + 0.44 * s,
                       fill=color, width=w)


def icon_timer(canvas, cx, cy, size, color):
    """定时图标（时钟）。"""
    r = size * 0.44
    w = max(2, theme.px(1.5))
    canvas.create_oval(cx - r, cy - r + size * 0.05, cx + r, cy + r + size * 0.05,
                       outline=color, width=w)
    canvas.create_line(cx, cy - r + size * 0.05, cx, cy + size * 0.05,
                       fill=color, width=w)
    canvas.create_line(cx, cy + size * 0.05, cx + r * 0.6, cy + size * 0.05,
                       fill=color, width=w)


def icon_help(canvas, cx, cy, size, color):
    """帮助图标（圆 + 问号）。"""
    r = size * 0.46
    w = max(2, theme.px(1.5))
    canvas.create_oval(cx - r, cy - r, cx + r, cy + r, outline=color, width=w)
    canvas.create_text(cx, cy, text="?", fill=color, font=theme.font(10, True))


def icon_window(canvas, cx, cy, size, color):
    """窗口图标（窗口边框 + 标题栏）。"""
    s = size
    w = max(2, theme.px(1.5))
    x1, y1 = cx - 0.42 * s, cy - 0.38 * s
    x2, y2 = cx + 0.42 * s, cy + 0.38 * s
    draw_round_rect(canvas, x1, y1, x2, y2, theme.px(3), fill="", outline=color,
                    width=w)
    canvas.create_line(x1, cy - 0.18 * s, x2, cy - 0.18 * s, fill=color, width=w)
    r = max(1.5, theme.px(1.5))
    canvas.create_oval(cx - 0.32 * s - r, cy - 0.31 * s - r,
                       cx - 0.32 * s + r, cy - 0.31 * s + r, fill=color, outline="")


def icon_pin(canvas, cx, cy, size, color):
    """置顶图标（图钉）。"""
    s = size
    _as_poly(canvas, [(cx - 0.16 * s, cy - 0.46 * s), (cx + 0.16 * s, cy - 0.46 * s),
                      (cx + 0.16 * s, cy - 0.2 * s), (cx + 0.4 * s, cy + 0.04 * s),
                      (cx - 0.4 * s, cy + 0.04 * s), (cx - 0.16 * s, cy - 0.2 * s)], color)
    canvas.create_line(cx, cy + 0.04 * s, cx, cy + 0.48 * s, fill=color,
                       width=max(2, theme.px(1.6)))


def icon_min(canvas, cx, cy, size, color):
    """最小化图标。"""
    w = max(2, theme.px(1.6))
    canvas.create_line(cx - 0.38 * size, cy, cx + 0.38 * size, cy, fill=color, width=w)


def icon_close(canvas, cx, cy, size, color):
    """关闭图标。"""
    w = max(2, theme.px(1.6))
    d = 0.34 * size
    canvas.create_line(cx - d, cy - d, cx + d, cy + d, fill=color, width=w)
    canvas.create_line(cx + d, cy - d, cx - d, cy + d, fill=color, width=w)


def big_mouse(canvas, cx, cy, size, color):
    """中央大鼠标轮廓（连点页空闲状态）。"""
    w = max(3, theme.px(2.4))
    x1, y1 = cx - size * 0.34, cy - size * 0.5
    x2, y2 = cx + size * 0.34, cy + size * 0.5
    draw_round_rect(canvas, x1, y1, x2, y2, size * 0.34,
                    fill="", outline=color, width=w)
    canvas.create_line(cx, y1, cx, cy - size * 0.05, fill=color, width=w)
    canvas.create_line(x1, cy - size * 0.05, x2, cy - size * 0.05, fill=color, width=w)


def big_record(canvas, cx, cy, size, color):
    """中央大录制图标。"""
    w = max(3, theme.px(2.8))
    outer = size * 0.46
    draw_round_rect(canvas, cx - outer, cy - outer, cx + outer, cy + outer,
                    size * 0.28, fill="", outline=color, width=w)
    r = size * 0.24
    canvas.create_oval(cx - r, cy - r, cx + r, cy + r, fill=color, outline="")


# ---------------------------------------------------------------- 控件

class RoundedButton(tk.Canvas):
    """圆角按钮。"""

    def __init__(self, master, text="", command=None, width=110, height=34,
                 bg=theme.COLORS["primary"], hover=None, fg=WHITE, radius=8,
                 font=None, canvas_bg=WHITE, outline=""):
        width, height, radius = theme.px(width), theme.px(height), theme.px(radius)
        super().__init__(master, width=width, height=height, highlightthickness=0,
                         bd=0, bg=canvas_bg)
        self._command = command
        self._bg = bg
        self._hover = hover or self._shade(bg)
        self._enabled = True
        self._shape = draw_round_rect(self, 0.5, 0.5, width - 0.5, height - 0.5, radius,
                                      fill=bg, outline=outline)
        self._text = self.create_text(width / 2, height / 2, text=text, fill=fg,
                                      font=font or theme.font(10, True))
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.configure(cursor="hand2")

    @staticmethod
    def _shade(color, factor=0.9):
        """按比例调暗颜色，作为 hover 色。"""
        try:
            color = color.lstrip("#")
            r, g, b = (int(color[i:i + 2], 16) for i in (0, 2, 4))
            return "#%02x%02x%02x" % (int(r * factor), int(g * factor), int(b * factor))
        except Exception:
            return color

    def _on_enter(self, _):
        if self._enabled:
            self.itemconfig(self._shape, fill=self._hover)

    def _on_leave(self, _):
        self.itemconfig(self._shape, fill=self._bg)

    def _on_press(self, _):
        if self._enabled and self._command:
            self._command()

    def set_text(self, text):
        self.itemconfig(self._text, text=text)

    def set_colors(self, bg, fg=WHITE):
        self._bg = bg
        self._hover = self._shade(bg)
        self.itemconfig(self._shape, fill=bg)
        self.itemconfig(self._text, fill=fg)

    def set_enabled(self, enabled):
        self._enabled = enabled
        self.itemconfig(self._shape, fill=self._bg if enabled else theme.COLORS["track"])
        self.configure(cursor="hand2" if enabled else "arrow")


class IconButton(tk.Canvas):
    """纯图标按钮（用于顶栏）。"""

    def __init__(self, master, kind, command=None, size=32, color=WHITE,
                 hover_bg=None, canvas_bg=theme.COLORS["primary"]):
        size = theme.px(size)
        super().__init__(master, width=size, height=size, highlightthickness=0,
                         bd=0, bg=canvas_bg)
        self._command = command
        self._hover_bg = hover_bg or self._shade(canvas_bg)
        self._canvas_bg = canvas_bg
        self._active = False
        pad = theme.px(2)
        self._hl = draw_round_rect(self, pad, pad, size - pad, size - pad, theme.px(7),
                                   fill=canvas_bg, outline="")
        drawer = {
            "pin": icon_pin, "min": icon_min, "close": icon_close, "help": icon_help,
        }[kind]
        drawer(self, size / 2, size / 2, size * 0.52, color)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", lambda e: self._command and self._command())
        self.configure(cursor="hand2")

    def _on_enter(self, _):
        self.itemconfig(self._hl, fill=self._hover_bg if not self._active
                        else self._shade(self._canvas_bg, 0.82))

    def _on_leave(self, _):
        self.itemconfig(self._hl, fill=self._canvas_bg if not self._active
                        else self._shade(self._canvas_bg, 0.9))

    def set_active(self, active):
        """设置常亮高亮状态（如“窗口置顶”开启）。"""
        self._active = bool(active)
        self.itemconfig(self._hl, fill=self._canvas_bg if not active
                        else self._shade(self._canvas_bg, 0.9))

    @staticmethod
    def _shade(color, factor=1.12):
        try:
            color = color.lstrip("#")
            r, g, b = (int(color[i:i + 2], 16) for i in (0, 2, 4))
            r, g, b = (min(255, int(v * factor)) for v in (r, g, b))
            return "#%02x%02x%02x" % (r, g, b)
        except Exception:
            return color


class ToggleSwitch(tk.Canvas):
    """开关（用于“记录移动轨迹”等）。"""

    def __init__(self, master, value=True, command=None, width=46, height=24,
                 canvas_bg=theme.COLORS["bg"]):
        width, height = theme.px(width), theme.px(height)
        super().__init__(master, width=width, height=height, highlightthickness=0,
                         bd=0, bg=canvas_bg)
        self._cw, self._ch = width, height
        self._value = value
        self._command = command
        self._track = draw_pill(self, 1, 1, width - 1, height - 1,
                                fill=theme.COLORS["primary"] if value else theme.COLORS["track"],
                                outline="")
        d = height - theme.px(6)
        self._knob = self.create_oval(0, 0, d, d, fill=WHITE, outline="")
        self._place_knob()
        self.bind("<Button-1>", self._toggle)
        self.configure(cursor="hand2")

    def _place_knob(self):
        d = self._ch - theme.px(6)
        gap = theme.px(3)
        x = self._cw - d - gap if self._value else gap
        self.coords(self._knob, x, gap, x + d, gap + d)

    def _toggle(self, _=None):
        self._value = not self._value
        self.itemconfig(self._track,
                        fill=theme.COLORS["primary"] if self._value else theme.COLORS["track"])
        self._place_knob()
        if self._command:
            self._command(self._value)

    @property
    def value(self):
        return self._value

    def set_value(self, value):
        if value != self._value:
            self._toggle()


class NavTab(tk.Canvas):
    """顶部导航标签。选中时呈现白色“凸起”标签。"""

    def __init__(self, master, text, kind, command=None, width=150, height=48,
                 active=False, nav_color=theme.COLORS["nav_bg"]):
        width, height = theme.px(width), theme.px(height)
        super().__init__(master, width=width, height=height, highlightthickness=0,
                         bd=0, bg=nav_color)
        self._command = command
        self._cw, self._ch = width, height
        self._nav_color = nav_color
        self._active = active
        self._text = text
        self._kind = kind
        self._render()
        self.bind("<Button-1>", lambda e: self._command and self._command(self))
        self.configure(cursor="hand2")

    def _render(self):
        self.delete("all")
        if self._active:
            # 白色标签，仅上方两角圆角，底部与内容区融合
            draw_round_rect(self, 0, 0, self._cw, self._ch + theme.px(12), theme.px(14),
                            tl=True, tr=True, br=False, bl=False,
                            fill=WHITE, outline="")
        fg = theme.COLORS["primary"] if self._active else WHITE
        cx = self._cw / 2
        text_w = ui_font(11, self._active).measure(self._text)
        icon_size = theme.px(17)
        icon_x = cx - text_w / 2 - theme.px(11)
        drawer = {"click": icon_cursor, "record": icon_record, "macro": icon_macro,
                  "script": icon_script}[self._kind]
        drawer(self, icon_x, self._ch / 2 - theme.px(1), icon_size, fg)
        self.create_text(cx + theme.px(8), self._ch / 2 - theme.px(1), text=self._text,
                         fill=fg, font=theme.font(11, self._active))
        if self._active:
            self.create_line(cx - theme.px(22), self._ch - theme.px(4),
                             cx + theme.px(22), self._ch - theme.px(4),
                             fill=theme.COLORS["primary"], width=theme.px(2))

    def set_active(self, active):
        if active != self._active:
            self._active = active
            self._render()


class RadioChip(tk.Canvas):
    """单选项：圆形指示 + 文字。"""

    def __init__(self, master, text, value, variable, width=96, height=26,
                 canvas_bg=WHITE):
        width, height = theme.px(width), theme.px(height)
        super().__init__(master, width=width, height=height, highlightthickness=0,
                         bd=0, bg=canvas_bg)
        self._value = value
        self._var = variable
        cy = height / 2
        r = theme.px(8)
        self._ring = self.create_oval(theme.px(2), cy - r, theme.px(2) + 2 * r, cy + r,
                                      outline=theme.COLORS["track"], width=theme.px(1.6),
                                      fill=WHITE)
        d = theme.px(3.5)
        self._dot = self.create_oval(theme.px(9.5) - d, cy - d, theme.px(9.5) + d, cy + d,
                                     outline="", fill=WHITE)
        self._label = self.create_text(theme.px(28), cy, text=text, anchor="w",
                                       fill=theme.COLORS["text"], font=theme.font(10))
        self.bind("<Button-1>", lambda e: variable.set(value))
        self.configure(cursor="hand2")
        variable.trace_add("write", lambda *a: self._sync())
        self._sync()

    def _sync(self):
        on = self._var.get() == self._value
        self.itemconfig(self._ring,
                        outline=theme.COLORS["primary"] if on else theme.COLORS["track"])
        self.itemconfig(self._dot, fill=theme.COLORS["primary"] if on else WHITE)
        self.itemconfig(self._label,
                        fill=theme.COLORS["text"] if on else theme.COLORS["text_muted"])


class ActionBar(tk.Canvas):
    """底部黄色操作条，支持多段彩色文本与高亮小标签。"""

    def __init__(self, master, width=680, height=64, command=None,
                 canvas_bg=WHITE, badge=None):
        width, height = theme.px(width), theme.px(height)
        super().__init__(master, width=width, height=height, highlightthickness=0,
                         bd=0, bg=canvas_bg)
        self._cw, self._ch = width, height
        self._command = command
        self._badge = badge
        self._bg_item = draw_round_rect(self, 1, 1, width - 1, height - 1, theme.px(12),
                                        fill=theme.COLORS["bar"], outline="")
        self.bind("<Enter>", lambda e: self.itemconfig(self._bg_item,
                                                       fill=theme.COLORS["bar_hover"]))
        self.bind("<Leave>", lambda e: self.itemconfig(self._bg_item,
                                                       fill=theme.COLORS["bar"]))
        self.bind("<Button-1>", lambda e: self._command and self._command())
        self.configure(cursor="hand2")
        self.set_segments([])

    def set_segments(self, segments):
        """segments: 列表，元素为
        {"text": "..."} 普通文本，
        {"chip": "F8", "color": ..., "fg": ...} 高亮小标签。

        文本过长时自动换行（最多两行），两行仍放不下才以省略号收尾，
        保证内容尽量完整地展示在操作条内、不被两端裁切。
        """
        self.delete("seg")
        segs = [dict(s) for s in segments]
        if not segs:
            return

        pad = theme.px(22)
        gap = theme.px(9)
        avail = self._cw - 2 * pad
        badge_w = 0
        if self._badge:
            badge_w = ui_font(9, True).measure(self._badge) + theme.px(22) + theme.px(10)
        first_limit = max(theme.px(140), avail - badge_w)

        lines, font, overflow = [], None, True
        results = []
        for size in (12, 11, 10):
            font = ui_font(size, True)
            lines, overflow = self._wrap_items(segs, font, gap, first_limit, avail)
            results.append((font, lines, overflow))
            # 优先使用能单行完整展示的最大字号
            if not overflow and len(lines) == 1:
                break
        one_line = [r for r in results if not r[2] and len(r[1]) == 1]
        if one_line:
            font, lines, overflow = one_line[0]
        else:
            fits = [r for r in results if not r[2]]
            font, lines, overflow = fits[0] if fits else results[-1]
        if overflow:
            lines = self._ellipsize(lines, font, gap, first_limit, avail)

        line_h = theme.px(24)
        line_gap = theme.px(2)
        block_h = len(lines) * line_h + (len(lines) - 1) * line_gap
        y = (self._ch - block_h) / 2
        for line in lines:
            total = sum(item["w"] for item in line) + sum(
                gap for item in line[1:] if item.get("lead_gap"))
            x = (self._cw - total) / 2
            cy = y + line_h / 2
            for index, item in enumerate(line):
                if index > 0 and item.get("lead_gap"):
                    x += gap
                self._draw_item(item, x, cy, item["w"], font)
                x += item["w"]
            y += line_h + line_gap

    def _wrap_items(self, segs, font, gap, first_limit, limit):
        """把 segments 拆成最多两行，返回 (行列表, 是否还有放不下的内容)。"""
        items = []
        first_seg = True
        for seg in segs:
            lead_gap = not first_seg
            first_seg = False
            if "chip" in seg:
                w = max(theme.px(38), font.measure(seg["chip"]) + theme.px(22))
                items.append({"kind": "chip", "seg": seg, "w": w,
                              "lead_gap": lead_gap})
            else:
                for i, token in enumerate(_TOKEN_RE.findall(seg.get("text", ""))):
                    items.append({"kind": "text", "seg": seg, "text": token,
                                  "w": font.measure(token),
                                  "lead_gap": lead_gap and i == 0})

        lines = [[]]
        used = 0
        current_limit = first_limit
        overflow = False
        for item in items:
            if item["kind"] == "text" and item["text"].isspace() and not lines[-1]:
                continue
            if not lines[-1]:
                lines[-1].append(item)
                used = item["w"]
                continue
            step = item["w"] + (gap if item.get("lead_gap") else 0)
            if used + step <= current_limit:
                lines[-1].append(item)
                used += step
            elif len(lines) < 2:
                lines.append([item])
                used = item["w"]
                current_limit = limit
            else:
                overflow = True
                break
        return lines, overflow

    def _ellipsize(self, lines, font, gap, first_limit, limit):
        """两行仍放不下时，裁剪最后一行并以省略号收尾。"""
        while len(lines) > 1 and not lines[-1]:
            lines.pop()
        if not lines:
            return [[]]
        last = lines[-1]
        limit_w = limit if len(lines) > 1 else first_limit
        ell_w = font.measure("…")

        def line_width(line):
            return sum(i["w"] for i in line) + sum(
                gap for i in line[1:] if i.get("lead_gap"))

        while last and line_width(last) + ell_w > limit_w:
            last.pop()
        while last and last[-1]["kind"] == "text" and last[-1]["text"].isspace():
            last.pop()
        last.append({"kind": "text",
                     "seg": {"text": "…", "color": theme.COLORS["text"]},
                     "text": "…", "w": ell_w, "lead_gap": False})
        return lines

    def _draw_item(self, item, x, cy, w, font):
        seg = item["seg"]
        if item["kind"] == "chip":
            h = theme.px(28)
            draw_round_rect(self, x, cy - h / 2, x + w, cy + h / 2, theme.px(7),
                            fill=seg.get("color", theme.COLORS["accent"]),
                            outline="", tags="seg")
            self.create_text(x + w / 2, cy, text=seg["chip"], fill=seg.get("fg", WHITE),
                             font=font, tags="seg")
        else:
            self.create_text(x, cy, text=item["text"], anchor="w",
                             fill=seg.get("color", theme.COLORS["text"]),
                             font=font, tags="seg")

    def set_badge(self, text):
        self._badge = text
        self._draw_badge()

    def draw_badge(self):
        self._draw_badge()

    def _draw_badge(self):
        self.delete("badge")
        if not self._badge:
            return
        font = ui_font(9, True)
        w = font.measure(self._badge) + theme.px(22)
        h = theme.px(24)
        y = theme.px(6)
        draw_round_rect(self, self._cw - w - theme.px(6), y, self._cw - theme.px(6),
                        y + h, theme.px(6), fill=theme.COLORS["accent"],
                        outline="", tags="badge")
        self.create_text(self._cw - w / 2 - theme.px(6), y + h / 2, text=self._badge,
                         fill=WHITE, font=font, tags="badge")


class ToolButton(tk.Canvas):
    """图标 + 文字的透明工具按钮（用于“导入 / 导出 / 定时”等）。"""

    def __init__(self, master, kind, text, command=None, height=32,
                 color=theme.COLORS["primary"], canvas_bg=WHITE):
        font = ui_font(10)
        width = theme.px(30) + font.measure(text)
        height = theme.px(height)
        super().__init__(master, width=width, height=height, highlightthickness=0,
                         bd=0, bg=canvas_bg)
        self._canvas_bg = canvas_bg
        self._command = command
        hl = draw_round_rect(self, 1, 1, width - 1, height - 1, theme.px(7),
                             fill=canvas_bg, outline="")
        drawer = {
            "import": icon_import, "export": icon_export,
            "timer": icon_timer, "help": icon_help, "window": icon_window,
        }[kind]
        drawer(self, theme.px(15), height / 2, theme.px(19), color)
        self.create_text(theme.px(27), height / 2 + theme.px(1), text=text, anchor="w",
                         fill=color, font=theme.font(10))
        self.bind("<Enter>", lambda e: self.itemconfig(hl, fill=theme.COLORS["surface"]))
        self.bind("<Leave>", lambda e: self.itemconfig(hl, fill=canvas_bg))
        self.bind("<Button-1>", lambda e: command and command())
        self.configure(cursor="hand2")

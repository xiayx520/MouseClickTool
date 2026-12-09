"""主题配色与字体，以及 ttk 控件样式。"""

import ctypes
import tkinter as tk
from tkinter import ttk

FONT_FAMILY = "Microsoft YaHei UI"

# 界面按 96 DPI 设计，运行时根据实际 DPI 等比放大，保证高分屏下清晰且比例正确。
SCALE = 1.0


def enable_dpi_awareness():
    """在创建 Tk 之前调用，让程序按真实 DPI 渲染（避免被系统拉伸而模糊）。"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def init_scale(root):
    """根据屏幕 DPI 计算缩放系数。"""
    global SCALE
    try:
        SCALE = root.winfo_fpixels("1i") / 96.0
    except Exception:
        SCALE = 1.0
    return SCALE


def px(value):
    """把设计像素换算成实际像素。"""
    return int(round(value * SCALE))


COLORS = {
    "primary": "#3DAE79",
    "primary_dark": "#339A69",
    "primary_light": "#4FC08D",
    "nav_bg": "#3DAE79",
    "accent": "#FF9F43",
    "accent_dark": "#F08C2E",
    "bar": "#FBDF7E",
    "bar_hover": "#F8D75C",
    "bg": "#FFFFFF",
    "surface": "#F4F7F5",
    "text": "#2F3B36",
    "text_muted": "#96A39D",
    "border": "#E3EAE6",
    "track": "#D7E2DC",
    "danger": "#E5533D",
    "danger_dark": "#D0422D",
}


def font(size=10, bold=False):
    """返回 Tk 字体元组。"""
    return (FONT_FAMILY, size, "bold" if bold else "normal")


def setup_ttk(root):
    """统一 ttk 控件（主要是 Combobox、Scrollbar）的外观。"""
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    style.configure(
        "TCombobox",
        fieldbackground="#FFFFFF",
        background="#FFFFFF",
        bordercolor=COLORS["border"],
        lightcolor=COLORS["border"],
        darkcolor=COLORS["border"],
        arrowcolor=COLORS["primary"],
        foreground=COLORS["text"],
        padding=6,
        relief="flat",
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", "#FFFFFF")],
        bordercolor=[("focus", COLORS["primary"])],
        arrowcolor=[("active", COLORS["primary_dark"])],
    )

    root.option_add("*TCombobox*Listbox.font", "{Microsoft YaHei UI} 10")
    root.option_add("*TCombobox*Listbox.background", "#FFFFFF")
    root.option_add("*TCombobox*Listbox.foreground", COLORS["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", COLORS["primary"])
    root.option_add("*TCombobox*Listbox.selectForeground", "#FFFFFF")
    root.option_add("*TCombobox*Listbox.borderWidth", 0)

    style.configure(
        "Vertical.TScrollbar",
        background=COLORS["track"],
        troughcolor=COLORS["surface"],
        bordercolor=COLORS["surface"],
        arrowcolor=COLORS["text_muted"],
        relief="flat",
        width=10,
    )
    style.map("Vertical.TScrollbar", background=[("active", COLORS["primary_light"])])

"""界面通用辅助：表单标签、滚动区域、布局常量。"""

import tkinter as tk
from tkinter import ttk

from .. import theme

WHITE = theme.COLORS["bg"]
PAD_X = 40          # 页面左右留白（96 DPI 设计值，使用处经 theme.px() 换算）
BAR_WIDTH = 680     # 操作条宽度（96 DPI 设计值）
BAR_HEIGHT = 64     # 操作条高度（96 DPI 设计值）


def center_over(window, parent, y_divisor=3):
    """把窗口水平居中、垂直偏上地放到 parent 上方。

    新建 Toplevel 默认会出现在屏幕左上角，所有弹窗创建后都应调用本函数。
    """
    window.update_idletasks()
    width = window.winfo_width()
    height = window.winfo_height()
    if width <= 1:
        width = window.winfo_reqwidth()
    if height <= 1:
        height = window.winfo_reqheight()
    x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
    y = parent.winfo_rooty() + (parent.winfo_height() - height) // y_divisor
    window.geometry("+%d+%d" % (max(0, x), max(0, y)))


def form_label(parent, text, row, column=0, width=13):
    """右侧对齐的表单标签。"""
    label = tk.Label(parent, text=text, bg=WHITE, fg=theme.COLORS["text"],
                     font=theme.font(11), anchor="e", width=width)
    label.grid(row=row, column=column, sticky="e", pady=theme.px(13))
    return label


def make_scroll_area(parent, bg=WHITE):
    """创建带滚动条的纵向滚动区域，返回 (容器, 内容 Frame)。"""
    container = tk.Frame(parent, bg=bg)
    canvas = tk.Canvas(container, bg=bg, highlightthickness=0, bd=0)
    scrollbar = ttk.Scrollbar(container, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=scrollbar.set)
    inner = tk.Frame(canvas, bg=bg)
    window = canvas.create_window((0, 0), window=inner, anchor="nw")

    inner.bind("<Configure>",
               lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.bind("<Configure>", lambda e: canvas.itemconfig(window, width=e.width))

    def _on_wheel(event):
        canvas.yview_scroll(int(-event.delta / 120), "units")

    canvas.bind("<Enter>", lambda e: canvas.bind_all("<MouseWheel>", _on_wheel))
    canvas.bind("<Leave>", lambda e: canvas.unbind_all("<MouseWheel>"))

    canvas.pack(side="left", fill="both", expand=True)
    scrollbar.pack(side="right", fill="y")
    return container, inner


def section_title(parent, text):
    """小节标题。"""
    return tk.Label(parent, text=text, bg=WHITE, fg=theme.COLORS["text_muted"],
                    font=theme.font(10, True), anchor="w")


def make_combobox(parent, values, width=20, font_size=11):
    """统一风格的只读下拉框。"""
    box = ttk.Combobox(parent, values=values, state="readonly", width=width,
                       font=theme.font(font_size))
    return box

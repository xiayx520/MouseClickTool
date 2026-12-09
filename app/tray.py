"""系统托盘图标（基于 pystray）。

托盘在独立线程运行，菜单回调通过回调函数交回主线程处理。
"""

import threading

from PIL import Image, ImageDraw

import pystray

from . import config

GREEN = (61, 174, 121, 255)
WHITE = (255, 255, 255, 255)


def make_icon_image(size=64):
    """用 Pillow 绘制一个简单的鼠标图标作为托盘图标。"""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    m = size / 64.0
    d.rounded_rectangle([20 * m, 8 * m, 44 * m, 56 * m], radius=12 * m, fill=GREEN)
    d.line([32 * m, 10 * m, 32 * m, 32 * m], fill=WHITE, width=max(2, int(3 * m)))
    d.line([21 * m, 32 * m, 43 * m, 32 * m], fill=WHITE, width=max(2, int(2 * m)))
    return img


class Tray:
    """托盘图标与右键菜单。"""

    def __init__(self, on_show, on_toggle_click, on_quit):
        self._on_show = on_show
        self._on_toggle_click = on_toggle_click
        self._on_quit = on_quit
        self._icon = pystray.Icon(
            config.APP_ID,
            make_icon_image(),
            config.APP_NAME,
            menu=pystray.Menu(
                pystray.MenuItem("显示主界面", self._show, default=True),
                pystray.MenuItem("启停连点", self._toggle_click),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("退出", self._quit),
            ),
        )

    def run(self):
        """在后台线程运行托盘。"""
        threading.Thread(target=self._icon.run, daemon=True).start()

    def stop(self):
        try:
            self._icon.stop()
        except Exception:
            pass

    def notify(self, title, message=""):
        try:
            self._icon.notify(message, title)
        except Exception:
            pass

    # ---------------------------------------------------------- 菜单回调
    def _show(self, icon=None, item=None):
        self._on_show()

    def _toggle_click(self, icon=None, item=None):
        self._on_toggle_click()

    def _quit(self, icon=None, item=None):
        self._on_quit()

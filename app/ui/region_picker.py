"""屏幕区域截图工具：全屏半透明遮罩，拖拽框选后保存为模板图片。"""

import ctypes
import time
import tkinter as tk

from .. import config

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79


def virtual_screen_rect():
    """返回整个虚拟桌面的 (left, top, width, height)（物理像素）。"""
    try:
        gsm = ctypes.windll.user32.GetSystemMetrics
        rect = (gsm(SM_XVIRTUALSCREEN), gsm(SM_YVIRTUALSCREEN),
                gsm(SM_CXVIRTUALSCREEN), gsm(SM_CYVIRTUALSCREEN))
        if rect[2] > 0 and rect[3] > 0:
            return rect
    except Exception:
        pass
    return (0, 0, 1920, 1080)


class RegionPicker:
    """框选屏幕区域并保存为 PNG 模板，成功后回调 on_done(path)。

    失败（例如截图 API 不可用、选区无效）时回调 on_error(msg)，用户取消时回调
    on_cancel()。无论成功与否，窗口都会被正确关闭，调用方据此恢复原对话框。
    """

    def __init__(self, master, on_done=None, on_cancel=None, on_error=None):
        self._on_done = on_done
        self._on_cancel = on_cancel
        self._on_error = on_error
        self._start = None
        self._rect = None
        self._closed = False

        vx, vy, vw, vh = virtual_screen_rect()
        self._origin = (vx, vy)

        self.top = tk.Toplevel(master)
        self.top.overrideredirect(True)
        self.top.geometry("%dx%d+%d+%d" % (vw, vh, vx, vy))
        self.top.attributes("-topmost", True)
        try:
            self.top.attributes("-alpha", 0.30)
        except Exception:
            pass
        self.top.configure(bg="#0A0A0A")
        self.top.bind("<Escape>", lambda e: self._cancel())

        self.canvas = tk.Canvas(self.top, bg="#0A0A0A", highlightthickness=0, bd=0,
                                cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.create_text(
            vw // 2, 40, text="按住鼠标左键框选要识别的区域，松开完成；按 Esc 取消",
            fill="#FFFFFF", font=("Microsoft YaHei UI", 16))
        self.canvas.bind("<Button-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        # 先让窗口完成映射，避免 grab_set 因窗口尚不可见而抛错，
        # 否则异常会中断初始化，使调用方对话框一直停留在隐藏状态。
        self.top.update_idletasks()
        try:
            self.top.focus_force()
            self.top.grab_set()
        except tk.TclError:
            pass

    # ------------------------------------------------------------ 交互
    def _on_press(self, event):
        self._start = (event.x, event.y)
        if self._rect:
            self.canvas.delete(self._rect)
            self._rect = None

    def _on_drag(self, event):
        if not self._start:
            return
        x0, y0 = self._start
        if self._rect:
            self.canvas.coords(self._rect, x0, y0, event.x, event.y)
        else:
            self._rect = self.canvas.create_rectangle(
                x0, y0, event.x, event.y, outline="#4FC08D", width=2,
                fill="#4FC08D", stipple="gray25")

    def _on_release(self, event):
        if self._start is None:
            return
        x0, y0 = self._start
        x1, y1 = event.x, event.y
        self._start = None
        left, right = sorted((x0, x1))
        top, bottom = sorted((y0, y1))
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        if right - left < 4 or bottom - top < 4:
            self._cancel()
            return
        # 先隐藏遮罩，稍等界面刷新后再截图，避免把遮罩本身截进模板
        self.top.withdraw()
        self.top.after(160, lambda: self._save(left, top, right, bottom))

    def _save(self, left, top, right, bottom):
        path = None
        error = None
        try:
            from .. import vision
            screen = vision.grab_screen()
            sh, sw = screen.shape[:2]
            # 遮罩与截屏都以虚拟屏幕左上角为原点，故直接用选区坐标并夹取到图像范围内
            cx0 = max(0, min(left, sw))
            cx1 = max(0, min(right, sw))
            cy0 = max(0, min(top, sh))
            cy1 = max(0, min(bottom, sh))
            crop = screen[cy0:cy1, cx0:cx1]
            if crop.size == 0:
                raise ValueError("选区超出屏幕范围")
            from PIL import Image
            config.ensure_dir()
            config.TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
            name = "shot_%s.png" % time.strftime("%Y%m%d_%H%M%S")
            path = str(config.TEMPLATES_DIR / name)
            Image.fromarray(crop).save(path)
        except Exception as exc:
            path = None
            error = str(exc)

        self._close()
        if path and self._on_done:
            self._on_done(path)
        elif self._on_error:
            self._on_error(error or "截图失败")
        elif self._on_cancel:
            self._on_cancel()

    def _close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self.top.grab_release()
        except Exception:
            pass
        try:
            self.top.destroy()
        except Exception:
            pass

    def _cancel(self):
        self._close()
        if self._on_cancel:
            self._on_cancel()


class PointPicker:
    """全屏取点工具：单击选择屏幕坐标，Esc 取消。"""

    def __init__(self, master, on_done=None, on_cancel=None):
        self._on_done = on_done
        self._on_cancel = on_cancel
        self._closed = False
        self._origin = virtual_screen_rect()[:2]
        vx, vy, vw, vh = virtual_screen_rect()

        self.top = tk.Toplevel(master)
        self.top.overrideredirect(True)
        self.top.geometry("%dx%d+%d+%d" % (vw, vh, vx, vy))
        self.top.attributes("-topmost", True)
        try:
            self.top.attributes("-alpha", 0.18)
        except Exception:
            pass
        self.top.configure(bg="#0A0A0A")
        self.top.bind("<Escape>", lambda e: self._cancel())

        self.canvas = tk.Canvas(self.top, bg="#0A0A0A", highlightthickness=0, bd=0,
                                cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.create_text(
            vw // 2, 40, text="单击要拾取的位置；按 Esc 取消",
            fill="#FFFFFF", font=("Microsoft YaHei UI", 16))
        self._hline = self.canvas.create_line(0, 0, vw, 0, fill="#4FC08D")
        self._vline = self.canvas.create_line(0, 0, 0, vh, fill="#4FC08D")
        self._tip = self.canvas.create_text(0, 0, text="", anchor="nw",
                                            fill="#FFFFFF",
                                            font=("Microsoft YaHei UI", 10, "bold"))
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Button-1>", self._on_click)
        self.top.update_idletasks()
        try:
            self.top.focus_force()
            self.top.grab_set()
        except tk.TclError:
            pass

    def _on_motion(self, event):
        self.canvas.coords(self._hline, 0, event.y, self.canvas.winfo_width(), event.y)
        self.canvas.coords(self._vline, event.x, 0, event.x, self.canvas.winfo_height())
        sx = self._origin[0] + event.x
        sy = self._origin[1] + event.y
        self.canvas.coords(self._tip, event.x + 16, event.y + 16)
        self.canvas.itemconfig(self._tip, text="(%d, %d)" % (sx, sy))

    def _on_click(self, event):
        sx = self._origin[0] + event.x
        sy = self._origin[1] + event.y
        self._close()
        if self._on_done:
            self._on_done(sx, sy)

    def _close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self.top.grab_release()
        except Exception:
            pass
        try:
            self.top.destroy()
        except Exception:
            pass

    def _cancel(self):
        self._close()
        if self._on_cancel:
            self._on_cancel()


class RectPicker:
    """框选屏幕矩形，成功后回调 on_done(left, top, right, bottom)（屏幕坐标）。"""

    def __init__(self, master, on_done=None, on_cancel=None):
        self._on_done = on_done
        self._on_cancel = on_cancel
        self._start = None
        self._rect = None
        self._closed = False
        self._origin = virtual_screen_rect()[:2]
        vx, vy, vw, vh = virtual_screen_rect()

        self.top = tk.Toplevel(master)
        self.top.overrideredirect(True)
        self.top.geometry("%dx%d+%d+%d" % (vw, vh, vx, vy))
        self.top.attributes("-topmost", True)
        try:
            self.top.attributes("-alpha", 0.30)
        except Exception:
            pass
        self.top.configure(bg="#0A0A0A")
        self.top.bind("<Escape>", lambda e: self._cancel())

        self.canvas = tk.Canvas(self.top, bg="#0A0A0A", highlightthickness=0, bd=0,
                                cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.create_text(
            vw // 2, 40, text="按住鼠标左键框选搜索区域，松开完成；按 Esc 取消",
            fill="#FFFFFF", font=("Microsoft YaHei UI", 16))
        self.canvas.bind("<Button-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.top.update_idletasks()
        try:
            self.top.focus_force()
            self.top.grab_set()
        except tk.TclError:
            pass

    def _on_press(self, event):
        self._start = (event.x, event.y)
        if self._rect:
            self.canvas.delete(self._rect)
            self._rect = None

    def _on_drag(self, event):
        if not self._start:
            return
        x0, y0 = self._start
        if self._rect:
            self.canvas.coords(self._rect, x0, y0, event.x, event.y)
        else:
            self._rect = self.canvas.create_rectangle(
                x0, y0, event.x, event.y, outline="#4FC08D", width=2,
                fill="#4FC08D", stipple="gray25")

    def _on_release(self, event):
        if self._start is None:
            return
        x0, y0 = self._start
        x1, y1 = event.x, event.y
        self._start = None
        left, right = sorted((x0, x1))
        top, bottom = sorted((y0, y1))
        if right - left < 4 or bottom - top < 4:
            self._cancel()
            return
        ox, oy = self._origin
        self._close()
        if self._on_done:
            self._on_done(ox + left, oy + top, ox + right, oy + bottom)

    def _close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self.top.grab_release()
        except Exception:
            pass
        try:
            self.top.destroy()
        except Exception:
            pass

    def _cancel(self):
        self._close()
        if self._on_cancel:
            self._on_cancel()

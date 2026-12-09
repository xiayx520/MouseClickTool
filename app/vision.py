"""图像识别：屏幕截图 + 模板匹配（归一化互相关 NCC，基于 numpy FFT）。

不依赖 OpenCV，仅用 numpy + Pillow，便于控制打包体积。
匹配采用同尺度、无缩放的模板匹配，适合"按截图定位点击"的场景。
"""

import ctypes

import numpy as np
from PIL import Image, ImageGrab

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77


def screen_origin():
    """返回虚拟屏幕左上角的系统坐标（多显示器时可能为负）。"""
    try:
        gsm = ctypes.windll.user32.GetSystemMetrics
        return int(gsm(SM_XVIRTUALSCREEN)), int(gsm(SM_YVIRTUALSCREEN))
    except Exception:
        return 0, 0


def parse_region(text):
    """把 'left,top,right,bottom' 解析为屏幕坐标区域，无效返回 None。"""
    if not text:
        return None
    try:
        parts = [int(p.strip()) for p in str(text).replace("，", ",").split(",")]
    except (TypeError, ValueError):
        return None
    if len(parts) != 4:
        return None
    left, top, right, bottom = parts
    if right <= left or bottom <= top:
        return None
    return left, top, right, bottom


def grab_screen(region=None):
    """截取屏幕，返回 RGB 的 numpy 数组 (H, W, 3)。

    region 为屏幕坐标 (left, top, right, bottom) 物理像素；None 表示整个虚拟屏幕。
    返回的数组与屏幕像素一一对应（原点为 region 左上角或虚拟屏幕左上角）。
    """
    img = ImageGrab.grab(bbox=region, all_screens=True)
    return np.asarray(img.convert("RGB"))


def load_template(path):
    """从文件读取模板图，返回 RGB 的 numpy 数组。"""
    return np.asarray(Image.open(path).convert("RGB"))


def to_gray(arr):
    """RGB / 灰度数组 -> float32 灰度。"""
    a = np.asarray(arr, dtype=np.float32)
    if a.ndim == 2:
        return a
    return a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114


def _window_sums(integral, h, w):
    """由积分图求每个 h*w 窗口的元素和，返回 (H-h+1, W-w+1)。"""
    return (integral[h:, w:] - integral[:-h, w:]
            - integral[h:, :-w] + integral[:-h, :-w])


def _correlate_valid(image, kernel):
    """图像与核的相关运算（valid 模式），用 FFT 加速。"""
    H, W = image.shape
    h, w = kernel.shape
    fh, fw = H + h - 1, W + w - 1
    k = kernel[::-1, ::-1]              # 相关 = 卷积翻转后的核
    F = np.fft.rfft2(image, (fh, fw))
    K = np.fft.rfft2(k, (fh, fw))
    out = np.fft.irfft2(F * K, (fh, fw))
    return out[h - 1:H, w - 1:W]


def match_template(screen, template, threshold=0.9, region=None, step=1):
    """在 screen 中查找 template，返回最佳匹配 (x, y, score)，找不到返回 None。

    screen 必须是整块虚拟屏幕的截图（vision.grab_screen() 的返回值）。
    返回的 x, y 为模板左上角的屏幕绝对坐标（多显示器时已换算到系统坐标系）。
    region=(left,top,right,bottom) 为屏幕坐标，用于限定搜索区域。
    threshold=None 时不按阈值过滤，始终返回最佳匹配（用于调试显示相似度）。
    step>1 时按步长粗搜索，用于提速（会先粗后精）。
    """
    if screen is None or template is None:
        return None
    origin_x, origin_y = screen_origin()
    offset_x, offset_y = origin_x, origin_y
    if region:
        x0, y0, x1, y1 = region
        H0, W0 = screen.shape[:2]
        ix0 = max(0, min(int(x0) - origin_x, W0))
        iy0 = max(0, min(int(y0) - origin_y, H0))
        ix1 = max(0, min(int(x1) - origin_x, W0))
        iy1 = max(0, min(int(y1) - origin_y, H0))
        if ix1 <= ix0 or iy1 <= iy0:
            return None
        screen = screen[iy0:iy1, ix0:ix1]
        offset_x, offset_y = ix0 + origin_x, iy0 + origin_y

    gray = to_gray(screen)
    tmpl = to_gray(template)
    H, W = gray.shape[:2]
    h, w = tmpl.shape[:2]
    if h < 2 or w < 2 or h > H or w > W:
        return None

    t0 = tmpl - tmpl.mean()
    tsq = float((t0 * t0).sum())
    if tsq <= 1e-6:
        return None

    num = _correlate_valid(gray, t0)

    # 积分图必须用 float64 累加：大图 float32 的累积误差会让方差变成负数，
    # 进而使 NCC 失真、匹配到完全错误的位置。
    gray64 = gray.astype(np.float64)
    integral = np.zeros((H + 1, W + 1), np.float64)
    integral[1:, 1:] = np.cumsum(np.cumsum(gray64, axis=0), axis=1)
    integral2 = np.zeros((H + 1, W + 1), np.float64)
    g2 = gray64 * gray64
    integral2[1:, 1:] = np.cumsum(np.cumsum(g2, axis=0), axis=1)

    s1 = _window_sums(integral, h, w)
    s2 = _window_sums(integral2, h, w)
    n = float(h * w)
    var = s2 - s1 * s1 / n
    np.maximum(var, 0.0, out=var)
    # 完全平坦的窗口没有可匹配的特征，给方差一个下限，避免除零放大噪声
    var[var < 1.0] = 1.0
    denom = np.sqrt(var * tsq)
    ncc = num / denom

    idx = int(np.argmax(ncc))
    iy, ix = divmod(idx, ncc.shape[1])
    score = float(ncc[iy, ix])
    if threshold is not None and score < threshold:
        return None
    return int(ix + offset_x), int(iy + offset_y), score


def match_center(screen, template, threshold=0.9, region=None):
    """与 match_template 相同，但返回模板中心点 (cx, cy, score)。"""
    hit = match_template(screen, template, threshold=threshold, region=region)
    if not hit:
        return None
    x, y, score = hit
    h, w = to_gray(template).shape[:2]
    return x + w // 2, y + h // 2, score

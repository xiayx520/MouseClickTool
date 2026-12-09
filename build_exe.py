"""打包脚本：把连点器打成单文件 exe（免安装，双击即可运行）。

用法：
    python build_exe.py

产物：
    dist/连点器.exe
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
ICON = ASSETS / "app.ico"
EXE_NAME = "连点器"


def make_icon():
    """用 Pillow 生成多尺寸 .ico 作为程序图标。"""
    from PIL import Image, ImageDraw

    ASSETS.mkdir(exist_ok=True)
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    m = size / 64.0
    draw.rounded_rectangle([20 * m, 8 * m, 44 * m, 56 * m], radius=12 * m,
                           fill=(61, 174, 121, 255))
    draw.line([32 * m, 10 * m, 32 * m, 32 * m], fill=(255, 255, 255, 255),
              width=max(2, int(3 * m)))
    draw.line([21 * m, 32 * m, 43 * m, 32 * m], fill=(255, 255, 255, 255),
              width=max(2, int(2 * m)))
    img.save(ICON, sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                          (64, 64), (128, 128), (256, 256)])
    print("图标已生成:", ICON)


def build():
    # 这些库本程序用不到，但会被 Anaconda 环境牵连进来，导致体积暴涨，故排除
    excludes = [
        "numpy", "pygame", "matplotlib", "scipy", "pandas", "sympy",
        "sqlalchemy", "IPython", "notebook", "jupyter", "test", "unittest",
        "PIL.ImageQt", "tkinter.test",
    ]
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--onefile", "--windowed",
        "--name", EXE_NAME,
        "--icon", str(ICON),
        # pynput / pystray 的后端模块是动态导入的，需要显式声明
        "--hidden-import", "pynput.keyboard._win32",
        "--hidden-import", "pynput.mouse._win32",
        "--hidden-import", "pystray._win32",
    ]
    for name in excludes:
        cmd += ["--exclude-module", name]
    cmd.append(str(ROOT / "main.py"))

    print("执行:", " ".join(cmd))
    subprocess.check_call(cmd, cwd=str(ROOT))
    print("打包完成 ->", ROOT / "dist" / (EXE_NAME + ".exe"))


if __name__ == "__main__":
    make_icon()
    build()

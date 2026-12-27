"""打包脚本：把连点器打成单文件 exe（免安装，双击即可运行）。

用法：
    python build_exe.py

产物：
    dist/连点器.exe

说明：
    PyInstaller 命令行无法过滤"被牵连进来的 DLL"，因此这里改为先生成 .spec，
    再在 spec 中剔除 Anaconda 环境带入、但本程序用不到的巨型文件
    （Intel MKL、多余的 OpenBLAS、.pdb 调试符号、附带的命令行工具等），
    否则 exe 体积会从 ~17MB 暴涨到 260MB 以上。
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from app.version import APP_VERSION  # noqa: E402

ASSETS = ROOT / "assets"
ICON = ASSETS / "app.ico"
EXE_NAME = "连点器"
SPEC = ROOT / (EXE_NAME + ".spec")

# 本程序用不到、但会被 Anaconda 环境牵连进来的库，直接排除导入
EXCLUDES = [
    "pygame", "matplotlib", "scipy", "pandas", "sympy", "cv2", "cv",
    "sqlalchemy", "IPython", "notebook", "jupyter", "test", "unittest",
    "PIL.ImageQt", "tkinter.test",
]

# 动态导入的后端模块，需显式声明
HIDDEN_IMPORTS = [
    "pynput.keyboard._win32",
    "pynput.mouse._win32",
    "pystray._win32",
    # 图像识别（numpy + Pillow）
    "numpy",
    "numpy.fft",
    "numpy.core._multiarray_umath",
    "app.vision", "app.runtime", "app.storage", "app.package",
    "app.runner", "app.diagnostics", "app.command_registry",
]

# .spec 里用于剔除巨型/无用文件的过滤规则
DROP_RULES = '''
def _drop(name):
    """返回 True 表示该文件是环境牵连进来的冗余项，予以剔除。"""
    low = name.lower()
    if low.endswith(".pdb"):          # 调试符号，运行时完全用不到
        return True
    if "mkl" in low:                  # 本程序 numpy 用的是 OpenBLAS，不含 MKL
        return True
    if low.endswith(".exe"):          # 被当作数据打包的 sqlite3.exe / openssl.exe 等
        return True
    if low.startswith("omptarget."):  # OpenMP GPU 卸载目标库，用不到
        return True
    if "libopenblas.xwydx2ikjw2nmtwsfyngfuwkqu3lytcz" in low:
        return True                   # 残留的无用 OpenBLAS，numpy 实际引用的是 numpy.libs 下那份
    return False


a.binaries = [x for x in a.binaries if not _drop(x[0])]
a.datas = [x for x in a.datas if not _drop(x[0])]
'''

SPEC_TEMPLATE = '''# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    [r"{main}"],
    pathex=[r"{root}"],
    binaries={binaries},
    datas=[],
    hiddenimports={hidden},
    hookspath=[],
    hooksconfig={{}},
    runtime_hooks=[],
    excludes={excludes},
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=None,
    noarchive=False,
)
{drop_rules}
pyz = PYZ(a.pure, a.zipped_data, cipher=None)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name={name!r},
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[r"{icon}"],
)
'''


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


def numpy_binaries():
    """收集 numpy.libs 下的运行库（OpenBLAS）。

    PyInstaller 只扫描到 numpy 的 .pyd，却不会把 Anaconda numpy.libs 里的
    OpenBLAS DLL 带进来，导致 exe 启动时报 _multiarray_umath DLL load failed。
    这里显式把它打包到 exe 根目录。
    """
    result = []
    try:
        import numpy
        numpy_dir = Path(numpy.__file__).resolve().parent
        libs_dir = numpy_dir.parent / "numpy.libs"
        if libs_dir.is_dir():
            for dll in sorted(libs_dir.glob("*.dll")):
                result.append((str(dll), "."))
    except Exception as exc:
        print("警告：未收集到 numpy 运行库:", exc)
    return result


def write_spec():
    binaries = numpy_binaries()
    if binaries:
        print("已收集 numpy 运行库:", ", ".join(Path(src).name for src, _dst in binaries))
    text = SPEC_TEMPLATE.format(
        main=str(ROOT / "main.py"),
        root=str(ROOT),
        binaries=binaries,
        hidden=HIDDEN_IMPORTS,
        excludes=EXCLUDES,
        drop_rules=DROP_RULES,
        name=EXE_NAME,
        icon=str(ICON),
    )
    SPEC.write_text(text, encoding="utf-8")
    print("已生成 spec:", SPEC)


def build():
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        str(SPEC),
    ]
    print("执行:", " ".join(cmd))
    subprocess.check_call(cmd, cwd=str(ROOT))
    exe = ROOT / "dist" / (EXE_NAME + ".exe")
    size_mb = exe.stat().st_size / 1024 / 1024
    print("打包完成 v%s -> %s  (%.1f MB)" % (APP_VERSION, exe, size_mb))


if __name__ == "__main__":
    make_icon()
    write_spec()
    build()

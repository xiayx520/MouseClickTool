"""生成安装程序 exe。

用法：
    python build_exe.py        # 先生成便携版 dist/连点器.exe
    python build_installer.py  # 再生成 dist/连点器安装程序.exe

安装包是一个独立 exe：内置便携版本体，运行后可选择安装目录，
创建开始菜单 / 桌面快捷方式，并写入 Windows 卸载项。
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_EXE = ROOT / "dist" / "连点器.exe"
ICON = ROOT / "assets" / "app.ico"
NAME = "连点器安装程序"


def main():
    if not APP_EXE.is_file():
        print("未找到 %s，请先运行: python build_exe.py" % APP_EXE)
        return 1
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", NAME,
        "--icon", str(ICON),
        "--add-data", "%s;." % APP_EXE,
        "--distpath", str(ROOT / "dist"),
        "--workpath", str(ROOT / "build_installer"),
        "--specpath", str(ROOT),
        str(ROOT / "installer_app.py"),
    ]
    print("执行:", " ".join(cmd))
    subprocess.check_call(cmd, cwd=str(ROOT))
    exe = ROOT / "dist" / (NAME + ".exe")
    print("安装包完成 -> %s  (%.1f MB)" % (exe, exe.stat().st_size / 1024 / 1024))
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""连点器安装程序（由 build_installer.py 打包为独立的安装包 exe）。"""

import os
import shutil
import subprocess
import sys
import tempfile
import tkinter as tk
import winreg
from tkinter import filedialog, messagebox

from app.version import APP_NAME, APP_VERSION
DEFAULT_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                           "Programs", APP_NAME)
SOURCE_EXE = os.path.join(
    getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))),
    APP_NAME + ".exe")
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\LianDianQi"


def _ps_quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def _run_powershell(script):
    fd, path = tempfile.mkstemp(suffix=".ps1")
    try:
        with os.fdopen(fd, "w", encoding="utf-8-sig") as f:
            f.write(script)
        subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path],
            check=False, creationflags=0x08000000)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def create_shortcuts(target_dir, desktop=True):
    exe = os.path.join(target_dir, APP_NAME + ".exe")
    uninstall = os.path.join(target_dir, "卸载连点器.ps1")
    desktop_line = ""
    if desktop:
        desktop_line = (
            "$d = $ws.CreateShortcut((Join-Path $desktop '{name}.lnk'))\n"
            "$d.TargetPath = {exe}\n"
            "$d.WorkingDirectory = {dir}\n"
            "$d.IconLocation = {exe}\n"
            "$d.Save()\n"
        ).format(name=APP_NAME, exe=_ps_quote(exe), dir=_ps_quote(target_dir))
    script = """
$ws = New-Object -ComObject WScript.Shell
$desktop = [Environment]::GetFolderPath('Desktop')
$programs = [Environment]::GetFolderPath('Programs')
$startDir = Join-Path $programs '{name}'
New-Item -ItemType Directory -Force -Path $startDir | Out-Null
$s = $ws.CreateShortcut((Join-Path $startDir '{name}.lnk'))
$s.TargetPath = {exe}
$s.WorkingDirectory = {dir}
$s.IconLocation = {exe}
$s.Save()
{desktop_line}
$u = $ws.CreateShortcut((Join-Path $startDir '卸载{name}.lnk'))
$u.TargetPath = 'powershell.exe'
$u.Arguments = '-NoProfile -ExecutionPolicy Bypass -File "' + {uninstall} + '"'
$u.WorkingDirectory = {dir}
$u.Save()
""".format(name=APP_NAME, exe=_ps_quote(exe), dir=_ps_quote(target_dir),
           uninstall=_ps_quote(uninstall), desktop_line=desktop_line)
    _run_powershell(script)


def write_uninstaller(target_dir):
    path = os.path.join(target_dir, "卸载连点器.ps1")
    script = """$ErrorActionPreference = 'SilentlyContinue'
$target = {target}
Remove-Item (Join-Path ([Environment]::GetFolderPath('Desktop')) '{name}.lnk')
Remove-Item (Join-Path ([Environment]::GetFolderPath('Programs')) '{name}') -Recurse -Force
Remove-Item 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\LianDianQi' -Recurse -Force

$cleanup = Join-Path $env:TEMP ('ldq_cleanup_' + [guid]::NewGuid().ToString('N') + '.ps1')
$content = @'
Start-Sleep -Seconds 2
Get-Process -Name '{name}' -ErrorAction SilentlyContinue | Stop-Process -Force
Remove-Item -LiteralPath {target} -Recurse -Force
Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force
'@
Set-Content -Path $cleanup -Value $content -Encoding UTF8
Start-Process -FilePath 'powershell.exe' -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File',('"' + $cleanup + '"') -WindowStyle Hidden
""".format(target=_ps_quote(target_dir), name=APP_NAME)
    with open(path, "w", encoding="utf-8-sig") as f:
        f.write(script)
    return path


def write_registry(target_dir, uninstall_path):
    exe = os.path.join(target_dir, APP_NAME + ".exe")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
        values = {
            "DisplayName": APP_NAME,
            "DisplayVersion": APP_VERSION,
            "InstallLocation": target_dir,
            "DisplayIcon": exe,
            "UninstallString": ('powershell.exe -NoProfile -ExecutionPolicy Bypass '
                                '-File "%s"' % uninstall_path),
        }
        for name, value in values.items():
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
        winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)


def install(target_dir, shortcuts=True, desktop=True, registry=True):
    if not os.path.isfile(SOURCE_EXE):
        raise FileNotFoundError("安装包中缺少 %s.exe" % APP_NAME)
    target_dir = os.path.abspath(target_dir)
    os.makedirs(target_dir, exist_ok=True)
    target_exe = os.path.join(target_dir, APP_NAME + ".exe")
    shutil.copy2(SOURCE_EXE, target_exe)
    uninstall = write_uninstaller(target_dir)
    if shortcuts:
        create_shortcuts(target_dir, desktop=desktop)
    if registry:
        write_registry(target_dir, uninstall)
    return target_exe


class InstallerApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("%s 安装程序" % APP_NAME)
        self.root.resizable(False, False)
        self.root.configure(bg="#FFFFFF")
        self._center(520, 300)

        tk.Label(self.root, text="安装 %s" % APP_NAME, bg="#FFFFFF",
                 fg="#3DAE79", font=("Microsoft YaHei UI", 16, "bold")).pack(
            anchor="w", padx=24, pady=(22, 4))
        tk.Label(self.root, text="版本 %s · 鼠标连点 / 录制 / 自动化脚本工具"
                 % APP_VERSION, bg="#FFFFFF", fg="#7A8A82",
                 font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=24)

        tk.Label(self.root, text="安装位置：", bg="#FFFFFF", fg="#2F3B36",
                 font=("Microsoft YaHei UI", 10)).pack(anchor="w", padx=24,
                                                       pady=(20, 4))
        row = tk.Frame(self.root, bg="#FFFFFF")
        row.pack(fill="x", padx=24)
        self.path_var = tk.StringVar(value=DEFAULT_DIR)
        tk.Entry(row, textvariable=self.path_var, font=("Microsoft YaHei UI", 10),
                 relief="solid", bd=1).pack(side="left", fill="x", expand=True,
                                            ipady=3)
        tk.Button(row, text="浏览…", command=self._browse, bg="#EAF7F0",
                  fg="#3DAE79", relief="flat", bd=0, padx=10, pady=3,
                  cursor="hand2").pack(side="left", padx=(8, 0))

        self.desktop_var = tk.BooleanVar(value=True)
        self.run_var = tk.BooleanVar(value=True)
        opts = tk.Frame(self.root, bg="#FFFFFF")
        opts.pack(fill="x", padx=24, pady=(14, 0))
        tk.Checkbutton(opts, text="创建桌面快捷方式", variable=self.desktop_var,
                       bg="#FFFFFF", fg="#2F3B36", activebackground="#FFFFFF",
                       selectcolor="#FFFFFF", font=("Microsoft YaHei UI", 9)).pack(
            side="left")
        tk.Checkbutton(opts, text="安装完成后运行", variable=self.run_var,
                       bg="#FFFFFF", fg="#2F3B36", activebackground="#FFFFFF",
                       selectcolor="#FFFFFF", font=("Microsoft YaHei UI", 9)).pack(
            side="left", padx=(16, 0))

        self.status = tk.Label(self.root, text="", bg="#FFFFFF", fg="#E5533D",
                               font=("Microsoft YaHei UI", 9))
        self.status.pack(anchor="w", padx=24, pady=(10, 0))

        btns = tk.Frame(self.root, bg="#FFFFFF")
        btns.pack(side="bottom", fill="x", padx=24, pady=18)
        tk.Button(btns, text="退出", command=self.root.destroy, bg="#8FA79C",
                  fg="#FFFFFF", relief="flat", bd=0, padx=20, pady=5,
                  font=("Microsoft YaHei UI", 10), cursor="hand2").pack(side="right")
        tk.Button(btns, text="开始安装", command=self._install, bg="#3DAE79",
                  fg="#FFFFFF", relief="flat", bd=0, padx=20, pady=5,
                  font=("Microsoft YaHei UI", 10, "bold"),
                  cursor="hand2").pack(side="right", padx=(0, 10))

    def _center(self, width, height):
        self.root.update_idletasks()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.root.geometry("%dx%d+%d+%d" % (width, height,
                                            (sw - width) // 2, (sh - height) // 3))

    def _browse(self):
        path = filedialog.askdirectory(title="选择安装目录",
                                       initialdir=self.path_var.get(),
                                       parent=self.root)
        if path:
            self.path_var.set(os.path.join(path, APP_NAME))

    def _install(self):
        target = self.path_var.get().strip()
        if not target:
            messagebox.showwarning("安装", "请选择安装位置。", parent=self.root)
            return
        self.status.config(text="正在安装…", fg="#7A8A82")
        self.root.update_idletasks()
        try:
            exe = install(target, shortcuts=True,
                          desktop=self.desktop_var.get(), registry=True)
        except Exception as exc:
            self.status.config(text="安装失败", fg="#E5533D")
            messagebox.showerror("安装失败", str(exc), parent=self.root)
            return
        self.status.config(text="安装完成", fg="#3DAE79")
        messagebox.showinfo(
            "安装完成",
            "%s 已安装到：\n%s\n\n可以从桌面或开始菜单启动，"
            "也可以在 Windows 设置中卸载。" % (APP_NAME, target),
            parent=self.root)
        if self.run_var.get():
            try:
                os.startfile(exe)
            except Exception:
                pass
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def _parse_args():
    args = sys.argv[1:]
    silent = "--silent" in args
    target = DEFAULT_DIR
    if "--dir" in args:
        index = args.index("--dir")
        if index + 1 < len(args):
            target = args[index + 1]
    return (silent, target, "--no-shortcuts" not in args,
            "--no-registry" not in args, "--no-desktop" not in args)


def main():
    silent, target, shortcuts, registry, desktop = _parse_args()
    if silent:
        try:
            install(target, shortcuts=shortcuts, desktop=desktop, registry=registry)
            return 0
        except Exception as exc:
            try:
                with open(os.path.join(tempfile.gettempdir(),
                                       "liandianqi_install_error.txt"),
                          "w", encoding="utf-8") as f:
                    f.write(str(exc))
            except OSError:
                pass
            return 1
    InstallerApp().run()
    return 0


if __name__ == "__main__":
    sys.exit(main())

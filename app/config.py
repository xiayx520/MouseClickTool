"""应用常量、本地数据路径与配置读写。"""

import json
import os
from pathlib import Path

APP_NAME = "连点器"
APP_VERSION = "1.0.0"
APP_ID = "liandianqi"

# 数据目录：~/.liandianqi
DATA_DIR = Path(os.path.expanduser("~")) / ".liandianqi"
MACROS_FILE = DATA_DIR / "macros.json"
SETTINGS_FILE = DATA_DIR / "settings.json"
TEMPLATES_DIR = DATA_DIR / "templates"      # 图像识别模板截图

DEFAULT_SETTINGS = {
    "click_button": "left",     # left / middle / right
    "frequency": "1次/秒",       # 频率下拉选项
    "custom_value": "1",        # 自定义频率数值
    "custom_unit": "秒/次",      # 自定义频率单位：秒/次 或 次/秒
    "hotkey": "F8",             # 启停全局热键
    "stop_hotkey": "F9",        # 独立急停热键
    "record_moves": True,       # 录制时是否记录移动轨迹
    "record_keys": True,        # 录制时是否记录键盘操作
    "always_on_top": False,     # 窗口置顶
    "min_to_tray": True,        # 关闭窗口时最小化到托盘
    "click_limit": 0,           # 连点次数上限，0 表示不限
    "click_delay": 0.0,         # 开始连点前的倒计时（秒）
    "click_jitter": 0,          # 点击间隔随机浮动百分比（0~90）
    "click_fixed": False,       # 是否固定坐标连点
    "click_x": 0,               # 固定坐标 X
    "click_y": 0,               # 固定坐标 Y
    "click_hold": 0.0,          # 每次按下保持时长（秒），0 表示普通点击
    "click_double": False,      # 是否双击
    "playback_speed": 1.0,      # 宏/脚本回放倍速（0.5 ~ 2.0）
    "bind_window": False,       # 是否启用窗口绑定
    "window_title": "",         # 绑定的目标窗口标题
    "window_require_foreground": True,  # 仅当目标窗口在前台时执行
}


def ensure_dir():
    """确保数据目录存在。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def templates_info():
    """返回模板截图目录中的 (文件数, 总字节数)。"""
    count = 0
    size = 0
    if TEMPLATES_DIR.exists():
        for path in TEMPLATES_DIR.iterdir():
            if not path.is_file():
                continue
            count += 1
            try:
                size += path.stat().st_size
            except OSError:
                pass
    return count, size


def clear_templates():
    """删除模板截图目录下的全部文件，返回 (删除数量, 释放字节数)。"""
    removed = 0
    freed = 0
    if not TEMPLATES_DIR.exists():
        return removed, freed
    for path in TEMPLATES_DIR.iterdir():
        if not path.is_file():
            continue
        try:
            size = path.stat().st_size
            path.unlink()
        except OSError:
            continue
        removed += 1
        freed += size
    return removed, freed


def load_json(path, default):
    """安全读取 JSON，失败时返回默认值。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    """原子写入 JSON。"""
    ensure_dir()
    tmp = str(path) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, str(path))


def load_settings():
    """读取设置，缺失项用默认值补齐。"""
    settings = dict(DEFAULT_SETTINGS)
    settings.update(load_json(SETTINGS_FILE, {}))
    return settings


def save_settings(settings):
    """保存设置。"""
    save_json(SETTINGS_FILE, settings)

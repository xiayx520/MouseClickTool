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

DEFAULT_SETTINGS = {
    "click_button": "left",     # left / middle / right
    "frequency": "1次/秒",       # 频率下拉选项
    "custom_value": "1",        # 自定义频率数值
    "custom_unit": "秒/次",      # 自定义频率单位：秒/次 或 次/秒
    "hotkey": "F8",             # 启停全局热键
    "record_moves": True,       # 录制时是否记录移动轨迹
    "always_on_top": False,     # 窗口置顶
    "min_to_tray": True,        # 关闭窗口时最小化到托盘
}


def ensure_dir():
    """确保数据目录存在。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)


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

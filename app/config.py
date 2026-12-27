"""应用常量、本地数据路径与配置入口。"""

import os
from pathlib import Path

from .version import APP_ID, APP_NAME, APP_VERSION, SCHEMA_VERSION

DATA_DIR_ENV = "LIANDIANQI_DATA_DIR"


def _initial_data_dir():
    override = os.environ.get(DATA_DIR_ENV, "").strip()
    if override:
        return Path(os.path.expanduser(override)).resolve()
    return Path(os.path.expanduser("~")) / ".liandianqi"


def set_data_dir(path=None):
    """切换数据目录并刷新所有派生路径。

    传入 None 时按环境变量 ``LIANDIANQI_DATA_DIR`` 或默认的
    ``~/.liandianqi`` 重新解析。测试用它在临时目录中隔离数据。
    """
    global DATA_DIR, MACROS_FILE, SETTINGS_FILE, TEMPLATES_DIR
    global BACKUPS_DIR, DEBUG_STATE_FILE, LOGS_DIR
    if path is None:
        data_dir = _initial_data_dir()
    else:
        data_dir = Path(path).expanduser().resolve()
    DATA_DIR = data_dir
    MACROS_FILE = DATA_DIR / "macros.json"
    SETTINGS_FILE = DATA_DIR / "settings.json"
    TEMPLATES_DIR = DATA_DIR / "templates"      # 图像识别模板截图
    BACKUPS_DIR = DATA_DIR / "backups"
    DEBUG_STATE_FILE = DATA_DIR / "debug_state.json"
    LOGS_DIR = DATA_DIR / "logs"
    return DATA_DIR


set_data_dir(None)

DEFAULT_SETTINGS = {
    "schema_version": SCHEMA_VERSION,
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
    "failure_policy": "stop",   # stop / continue / retry
    "retry_count": 2,
    "retry_delay": 0.5,
    # v1.2.0 运行保护与外部进程配置
    "max_steps": 100000,            # 单次运行最多执行的命令步数
    "max_while_iterations": 10000,  # 单个 While 循环最多迭代次数
    "max_call_depth": 8,            # 子脚本最大调用深度
    "process_output_limit": 65536,  # 子进程输出入变量时的最大字符数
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
    """严格读取 JSON；失败时抛出 storage.DataFileError，不再静默吞掉。"""
    from . import storage
    return storage.load_json_strict(path, default)


def save_json(path, data, backup=False, reason="save"):
    """原子写入 JSON（数据目录文件可要求先备份）。"""
    from . import storage
    return storage.atomic_write_json(path, data, backup=backup, reason=reason)


def load_settings():
    """读取设置，缺失项用默认值补齐；schema 迁移与备份由 storage 处理。"""
    from . import storage
    return storage.load_settings()


def save_settings(settings):
    """保存设置（覆盖前自动备份）。"""
    from . import storage
    storage.save_settings(settings)
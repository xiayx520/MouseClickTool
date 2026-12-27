"""连点器入口。

用法：
    python main.py             启动图形界面
    python main.py --selftest  冒烟测试（构建界面、校验页面与存储后退出）

``--selftest`` 除打印 ``selftest ok`` 外，还会在数据目录写入
``selftest_result.json``（成功 / 失败及错误信息），方便没有控制台的
Windows 打包版由 CI 检查退出码与结果文件。
"""

import json
import sys
import traceback
from pathlib import Path


def _selftest_result_path():
    from app import config
    return Path(config.DATA_DIR) / "selftest_result.json"


def _write_selftest_result(ok, error=""):
    from app.version import APP_VERSION
    path = _selftest_result_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "ok": bool(ok),
            "version": APP_VERSION,
            "error": error,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def main():
    selftest = "--selftest" in sys.argv
    from app.ui import run
    if selftest:
        _write_selftest_result(False, "selftest did not finish")
        try:
            run(selftest=True)
        except Exception:
            error = traceback.format_exc()
            _write_selftest_result(False, error)
            if sys.stderr:
                sys.stderr.write("selftest failed:\n" + error)
            return 1
        _write_selftest_result(True)
        if sys.stdout:
            print("selftest ok")
    else:
        run(selftest=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
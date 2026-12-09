"""连点器入口。

用法：
    python main.py             启动图形界面
    python main.py --selftest  冒烟测试（构建界面后自动退出，用于校验）
"""

import sys


def main():
    selftest = "--selftest" in sys.argv
    from app.ui import run
    run(selftest=selftest)
    if selftest:
        print("selftest ok")


if __name__ == "__main__":
    main()

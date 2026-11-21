#!/usr/bin/env python
"""兼容入口 —— 保持 `python backtest_guard.py` 可用。

v2.9.2 起实际实现位于 chipdeep/tools/backtest_guard.py。
"""
import os, sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from chipdeep.tools.backtest_guard import main  # noqa: E402

if __name__ == '__main__':
    raise SystemExit(main())

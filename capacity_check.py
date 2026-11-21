#!/usr/bin/env python
"""兼容入口 —— 保持 `python capacity_check.py` 可用。

v2.9.2 起实际实现位于 chipdeep/tools/capacity_check.py。
"""
import os, sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from chipdeep.tools.capacity_check import main  # noqa: E402

if __name__ == '__main__':
    raise SystemExit(main())

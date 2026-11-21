#!/usr/bin/env python
"""兼容入口 —— 保持 `python run_daily.py` 可用。

v2.9.2 起实际实现位于 chipdeep/apps/run_daily.py。
本文件用 runpy 等效执行其 __main__ 块，行为与重构前完全一致。
"""
import os, sys, runpy

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

runpy.run_module("chipdeep.apps.run_daily", run_name="__main__")

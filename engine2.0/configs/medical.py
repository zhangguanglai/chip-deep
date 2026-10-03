"""Medical pool config — 化学制药+生物制药 215 stocks

配置单一化 (v2.9)
-----------------
CGS_STRONG / REGIME_BASE 以 `pools/config_medical.py` 为**唯一来源**。
此前本文件写死 CGS_STRONG=5、pools 写 10，而文档写 10 —— 同一参数三处口径不一致。
现统一从 pools 导入。

注: core.py 的医疗池星级分支（analyze() 内 _pool_id=='medical'）**不使用**
    _cgs_strong（仅科技池分支使用），因此本次统一不改变任何历史结果。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pools.config_medical import MEDICAL_CODES, CGS_STRONG, REGIME_BASE  # noqa: E402,F401

CODES = MEDICAL_CODES
DB = os.path.join(os.path.dirname(__file__), '..', 'data', 'medical.db')
NAME = "medical"

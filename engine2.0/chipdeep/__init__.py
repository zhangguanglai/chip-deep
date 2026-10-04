"""chip-deep Analysis Engine — 模块目录（**非 Python 包**）

重要说明
--------
目录名 `engine2.0` 含点号且以数字开头，**不是合法的 Python 标识符**，
因此 `import engine2.0` 在语法层面就不可能成功 —— 本文件不会作为包被加载。

本项目一律采用「sys.path 注入 + 绝对导入」：
    from chipdeep.engine.core import analyze_one

保留本文件的目的
----------------
1. 避免误导：原内容导入了 4 个**不存在**的符号，让读者误以为存在
   signal_benchmarks / batch_report 等模块（详见下方修复记录）；
2. 若将来将目录重命名为合法标识符（如 `engine2/`），本文件可立即作为包入口使用。

修复记录 (v2.9)
---------------
原 __init__.py 的无效导出：
  - signal_benchmarks.SIGNAL_BENCHMARKS / get_signal_benchmark / compute_signal_rank  (模块不存在)
  - batch_report.print_ranked_table / print_stars_table / compute_fusion_tier          (模块不存在)
  - report.save_report                                                                 (函数不存在)
  - market_momentum.market_momentum                                                    (已更名 _market_momentum)
以上均已移除/更正，并由 tests/test_static.py::TestPackageExports 静态守住。
"""
import os as _os
import sys as _sys

_HERE = _os.path.dirname(_os.path.abspath(__file__))
if _HERE not in _sys.path:
    _sys.path.insert(0, _HERE)

from chipdeep.engine.core import analyze, analyze_one, VERSION, verify          # noqa: E402
from chipdeep.apps.report import format_full_report                            # noqa: E402
from chipdeep.primitives.market_momentum import _market_momentum as market_momentum  # noqa: E402

__all__ = [
    "analyze", "analyze_one", "VERSION", "verify",
    "format_full_report", "market_momentum",
]

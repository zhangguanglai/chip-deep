"""端到端黄金回归测试（安全网）

用途
----
`analyze_one` 的输出必须与 `golden_baseline.json` **逐字段一致**。
任何对 core.py 的重构（例如拆分 analyze()、提取数据加载）都必须让它保持通过。

依赖
----
`data/tech.db` + `data/medical.db` + tushare —— CI 环境（无数据/无依赖）会自动跳过。

运行
----
    python engine2.0/tests/test_golden.py
    # 重新生成基线（仅在**确认行为变更是有意的**之后）:
    #   见项目根 README 说明
"""
import contextlib
import io
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASELINE = os.path.join(ROOT, "tests", "golden_baseline.json")
FLOAT_TOL = 1e-6


def _ready():
    if not os.path.exists(BASELINE):
        return False
    if not (os.path.exists(os.path.join(ROOT, "data", "tech.db"))
            and os.path.exists(os.path.join(ROOT, "data", "medical.db"))):
        return False
    try:
        import tushare  # noqa: F401
    except ImportError:
        return False
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    return True


@unittest.skipUnless(_ready(), "需要 data/*.db + tushare（CI 环境跳过）")
class TestGoldenRegression(unittest.TestCase):
    def test_analyze_one_matches_baseline(self):
        from chipdeep.engine.core import analyze_one

        with open(BASELINE, encoding="utf-8") as fh:
            cases = json.load(fh)

        diffs = []
        for c in cases:
            with contextlib.redirect_stdout(io.StringIO()):
                r = analyze_one(c["code"], 30, d_today_str=c["day"], _market_regime=c["regime"],
                                _cgs_strong=10, _pool_id=c["pool"])
            tag = "%s/%s@%s" % (c["pool"], c["code"], c["day"])
            for k, want in c["expect"].items():
                got = r.get(k)
                if isinstance(got, float):
                    got = round(got, 4)
                if k == "_error":
                    if (got is None) != (want is None):
                        diffs.append("%s.%s: got %r want %r" % (tag, k, got, want))
                elif isinstance(want, (int, float)) and isinstance(got, (int, float)):
                    if abs(got - want) > FLOAT_TOL:
                        diffs.append("%s.%s: got %r want %r" % (tag, k, got, want))
                elif got != want:
                    diffs.append("%s.%s: got %r want %r" % (tag, k, got, want))

        self.assertEqual(diffs, [], "与黄金基线不一致（重构引入了行为变更）:\n  " + "\n  ".join(diffs))


if __name__ == "__main__":
    unittest.main(verbosity=2)

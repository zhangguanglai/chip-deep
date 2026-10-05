"""端到端黄金回归测试（安全网）

用途
----
`analyze_one` 的输出必须与 `golden_baseline.json` **逐字段一致**。
任何对 core.py 的重构（例如拆分 analyze()、提取数据加载）都必须让它保持通过。

v3.0.0 的两处增强（步0）
-----------------------
1. **跳过条件修正**：原 `_ready()` 只判断 `import tushare` 成功与否，
   无凭据时**不跳过而是直接报错**（该文件因此完全无法运行）。
   现要求 data/*.db 存在 **且** `TUSHARE_TOKEN` 非空。
2. **覆盖率断言**：原基线只有 18/86 字段（21%），而"未覆盖的 69 个字段"
   恰好包含 `_peak_fracture`/`chip_divergence` —— 包化重构引入的路径失效
   正是从这些字段漏过去的。现增加断言：基线必须覆盖 analyze() 产出的
   **全部**字段与 analyze_one() 追加的全部字段，覆盖不足即 FAIL。

依赖
----
`data/tech.db` + `data/medical.db` + 非空 TUSHARE_TOKEN（缺失则跳过）。

运行
----
    python tests/test_golden.py
    # 重新生成基线（仅在确认行为变更是有意的之后）:
    #   python tests/regen_golden.py
"""
import contextlib
import io
import ast
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASELINE = os.path.join(ROOT, "tests", "golden_baseline.json")
FLOAT_TOL = 1e-6
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _ast_utils import produced_keys      # noqa: E402

# 不参与逐字段比对的字段（每次运行都会变/随版本变化）
VOLATILE = {"engine_version"}


def _produced_keys():
    """analyze() 返回键 ∪ analyze_one() 追加键（兼容 `return _as_native({...})`）。"""
    return produced_keys()


def _ready():
    if not os.path.exists(BASELINE):
        return False
    if not (os.path.exists(os.path.join(ROOT, "data", "tech.db"))
            and os.path.exists(os.path.join(ROOT, "data", "medical.db"))):
        return False
    if not os.environ.get("TUSHARE_TOKEN"):
        return False
    try:
        import tushare  # noqa: F401
    except ImportError:
        return False
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    return True


# operator 模式：把"跳过"变成"失败"。
# 动机（对抗性复核指出）：无 token/无数据时本测试**静默跳过**，于是在 CI 里
# 最强的安全网（89 字段逐字段比对）根本不会运行。重构者在改动 core 之前应使用
#     CHIPDEEP_REQUIRE_GOLDEN=1 python tests/test_golden.py
# 强制要求安全网是"活的"。
_REQUIRE = os.environ.get("CHIPDEEP_REQUIRE_GOLDEN") == "1"


class TestGoldenMustBeRunnableWhenRequired(unittest.TestCase):
    """operator 模式：设了 CHIPDEEP_REQUIRE_GOLDEN=1 就必须**真跑**，不可用即失败。"""

    def test_golden_is_live_when_required(self):
        if not _REQUIRE:
            self.skipTest("未设置 CHIPDEEP_REQUIRE_GOLDEN=1（默认允许跳过）")
        self.assertTrue(_ready(),
                        "CHIPDEEP_REQUIRE_GOLDEN=1 但前置条件不满足：缺 data/*.db 或 TUSHARE_TOKEN")


class TestBaselineCoverage(unittest.TestCase):
    """**不需要 DB**：只检查基线自身是否覆盖全部产出字段。"""

    def test_baseline_covers_every_produced_field(self):
        produced = _produced_keys()
        # 防"空守卫"：提取器失效时这条断言会静默恒真（v3.0 踩过一次）
        self.assertGreaterEqual(len(produced), 80,
                                "产出键提取器失效（只得 %d 个键）" % len(produced))
        with open(BASELINE, encoding="utf-8") as fh:
            cases = json.load(fh)
        covered = set()
        for c in cases:
            covered |= set(c["expect"])
        missing = (produced - VOLATILE) - covered
        self.assertEqual(
            missing, set(),
            "黄金基线未覆盖 %d 个产出字段（安全网有洞）: %s" % (len(missing), sorted(missing)))


@unittest.skipUnless(_ready(), "需要 data/*.db + 非空 TUSHARE_TOKEN")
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


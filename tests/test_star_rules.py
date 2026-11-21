"""星级规则单元测试（纯函数，无需数据库）

覆盖 `core.base_stars()` —— v2.9 从 `analyze()` 中提取的策略核心规则。
这是本项目**第一次**能对策略规则做直接单元测试（此前规则埋在 720 行函数里）。

依赖 core（间接依赖 tushare）；CI 无依赖时自动跳过。
运行: python engine2.0/tests/test_star_rules.py
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    from chipdeep.engine.core import base_stars
except ImportError:          # 缺 tushare 等依赖
    base_stars = None

_skip = unittest.skipUnless(base_stars is not None, "需要 core 依赖（tushare）")


@_skip
class TestTechPoolStars(unittest.TestCase):
    """科技池：5★ 仅在弱势 + drive_up；熊市 accumulate 按 cgs 分 4/3。"""

    def test_drive_up_bear_is_5(self):
        self.assertEqual(base_stars("tech", "drive_up", -3.0, 5, 50, 0), 5)

    def test_accumulate_bear_strong_cgs_is_4(self):
        self.assertEqual(base_stars("tech", "accumulate", -3.0, 12, 50, 0, 10), 4)

    def test_accumulate_bear_weak_cgs_is_3(self):
        self.assertEqual(base_stars("tech", "accumulate", -3.0, 5, 50, 0, 10), 3)

    def test_cgs_strong_boundary(self):
        # 阈值取闭区间：cgs >= cgs_strong 才算强
        self.assertEqual(base_stars("tech", "accumulate", -1.0, 9.99, 50, 0, 10), 3)
        self.assertEqual(base_stars("tech", "accumulate", -1.0, 10.0, 50, 0, 10), 4)

    def test_wash_bear_is_2(self):
        self.assertEqual(base_stars("tech", "wash", -3.0, 0, 50, 0), 2)

    def test_accumulate_bull_strong_cgs_is_4(self):
        self.assertEqual(base_stars("tech", "accumulate", 2.0, 12, 50, 0, 10), 4)

    def test_drive_up_bull_is_3(self):
        self.assertEqual(base_stars("tech", "drive_up", 2.0, 5, 50, 0), 3)

    def test_accumulate_bull_weak_cgs_is_2(self):
        self.assertEqual(base_stars("tech", "accumulate", 2.0, 5, 50, 0, 10), 2)

    def test_distribute_is_1(self):
        self.assertEqual(base_stars("tech", "distribute", 2.0, 5, 50, 0), 1)

    def test_unknown_pattern_is_0(self):
        self.assertEqual(base_stars("tech", "none", 2.0, 5, 50, 0), 0)

    def test_regime_zero_is_bull_side(self):
        # mr >= 0 走牛市分支
        self.assertEqual(base_stars("tech", "drive_up", 0.0, 5, 50, 0), 3)


@_skip
class TestMedicalPoolStars(unittest.TestCase):
    """医疗池：弱势才给 2-4★，强势一律 1★；不使用 cgs_strong。"""

    def test_accumulate_bear_mid_wr_is_4(self):
        self.assertEqual(base_stars("medical", "accumulate", -1.0, 5, 60, 0), 4)

    def test_wr_lower_bound_inclusive(self):
        self.assertEqual(base_stars("medical", "accumulate", -1.0, 5, 40, 0), 4)

    def test_wr_upper_bound_exclusive(self):
        # wr >= 80 不满足 [40, 80) -> 落到"弱势 + wr_delta>0" -> 3
        self.assertEqual(base_stars("medical", "accumulate", -1.0, 5, 80, 5), 3)

    def test_bear_with_positive_delta_is_3(self):
        self.assertEqual(base_stars("medical", "drive_up", -1.0, 5, 30, 5), 3)

    def test_bear_without_delta_is_2(self):
        self.assertEqual(base_stars("medical", "drive_up", -1.0, 5, 30, -5), 2)

    def test_bull_is_1(self):
        self.assertEqual(base_stars("medical", "accumulate", 1.0, 5, 60, 5), 1)

    def test_distribute_is_1(self):
        self.assertEqual(base_stars("medical", "distribute", -1.0, 5, 60, 5), 1)

    def test_unrecognized_pattern_is_0(self):
        self.assertEqual(base_stars("medical", "none", -1.0, 5, 60, 5), 0)

    def test_cgs_strong_is_not_used(self):
        # 医疗池分支不读 cgs_strong：不同 cgs 值结果必须相同
        self.assertEqual(
            base_stars("medical", "accumulate", -1.0, 0, 60, 0, 10),
            base_stars("medical", "accumulate", -1.0, 99, 60, 0, 10))


if __name__ == "__main__":
    unittest.main(verbosity=2)

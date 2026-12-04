"""盘中模块静态契约 + 融合标签纯函数测试（无需数据库 / Tushare 凭据）。

TASK-0001 修复了两个只有在真正调用 `intraday` 时才会暴露的问题：
1. 顶层 `from chipdeep.engine.core import pro` 会 ImportError（core 自 v2.0 起
   不再有模块级 `pro`）；
2. `_cg(...)` 调用了从未定义的函数，且返回值从未使用。

前 4 项只解析 AST；后 5 项直接测试已抽出的纯函数，二者在 CI 的离线环境都能运行。
运行: python tests/test_intraday_static.py
"""
import ast
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
INTRADAY = os.path.join(ROOT, "chipdeep", "apps", "intraday.py")

from chipdeep.primitives.intraday_signal import intraday_fused_signal


class TestIntradayStaticContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(INTRADAY, encoding="utf-8") as fh:
            cls.tree = ast.parse(fh.read(), INTRADAY)

    def test_does_not_import_pro_from_core(self):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.ImportFrom) and node.module == "chipdeep.engine.core":
                names = {alias.name for alias in node.names}
                self.assertNotIn(
                    "pro", names,
                    "intraday 不应从 core 导入已移除的模块级 pro；请用 get_provider()",
                )

    def test_imports_get_provider(self):
        modules = {
            node.module
            for node in ast.walk(self.tree)
            if isinstance(node, ast.ImportFrom)
        }
        self.assertIn("chipdeep.storage.provider", modules)

    def test_does_not_reference_removed_cg_helper(self):
        used = {
            node.id
            for node in ast.walk(self.tree)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
        }
        self.assertNotIn("_cg", used, "_cg 已确认是死代码，禁止回归")

    def test_provider_is_lazily_constructed_inside_function(self):
        # 顶层不应出现 pro = get_provider()，否则导入即要求凭据
        for node in self.tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "pro":
                        self.fail("pro = get_provider() 必须放在 analyze_intraday() 内")


class TestIntradayFusedSignal(unittest.TestCase):
    """锁定 fused_signal 的既有规则；TASK-0001 让这段逻辑首次真正生效。"""

    def test_ice_wash_takes_priority(self):
        self.assertEqual(
            intraday_fused_signal(5, '冰点洗盘', '短线恐慌❄️', 0, 0, 0, 0),
            '🟡 波段看多',
        )

    def test_strong_resonance(self):
        self.assertEqual(
            intraday_fused_signal(4, '锁仓拉升', '短线强势↑↑', 3, 0.4, 1.0, 0.3),
            '🟢 强共振',
        )

    def test_wave_bull_when_short_signal_not_up(self):
        self.assertEqual(
            intraday_fused_signal(4, '锁仓拉升', '短线诱多⚠️', 3, 0.4, 1.0, 0.3),
            '🟡 波段看多',
        )

    def test_bearish_when_weak_and_distributing(self):
        self.assertEqual(
            intraday_fused_signal(2, '恐慌出逃', '短线恐慌❄️', 0, 0, 0, 0),
            '🔴 全信号看空',
        )

    def test_watch_when_no_condition_matches(self):
        self.assertEqual(
            intraday_fused_signal(3, '方向不明', '短线分歧⇅', 1, 0.1, 0.2, 0.1),
            '⚪ 观望',
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)

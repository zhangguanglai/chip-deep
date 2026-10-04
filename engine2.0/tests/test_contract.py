"""返回值契约测试（SignalResult）

两层校验
--------
**静态层（CI 可跑，仅标准库 + AST）**
  · `core.analyze()` 的 return dict 键 ⊆ `models.SignalResult` 声明   （防「返回了没声明的字段」）
  · `analyze_one()` 动态赋值的键 ⊆ 契约                              （防动态漂移）
  · 契约声明的键 ⊆ 实际产生的键                                      （防「声明了不存在的东西」）
  · `REQUIRED_FIELDS` ⊆ analyze() 返回键                             （防关键字段被误删）

**运行时层（需 data/*.db + tushare，CI 自动跳过）**
  · 实际调用 `analyze_one()`，校验真实返回字段落在契约内且必备字段齐全
"""
import ast
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from chipdeep.primitives.models import REQUIRED_FIELDS, SignalResult        # noqa: E402  (仅依赖 typing)


def _core_tree():
    with open(os.path.join(ROOT, "chipdeep", "engine", "core.py"), encoding="utf-8") as fh:
        return ast.parse(fh.read())


def _analyze_return_keys():
    """analyze() 内 return dict 字面量的全部键。"""
    keys = set()
    for n in ast.walk(_core_tree()):
        if isinstance(n, ast.FunctionDef) and n.name == "analyze":
            for node in ast.walk(n):
                if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
                    for k in node.value.keys:
                        if isinstance(k, ast.Constant):
                            keys.add(k.value)
    return keys


def _analyze_one_assigned_keys():
    """analyze_one() 中 `r['xxx'] = ...` 形式的动态键。"""
    keys = set()
    for n in ast.walk(_core_tree()):
        if isinstance(n, ast.FunctionDef) and n.name == "analyze_one":
            for node in ast.walk(n):
                if isinstance(node, ast.Assign):
                    for tgt in node.targets:
                        if isinstance(tgt, ast.Subscript) and isinstance(tgt.slice, ast.Constant):
                            keys.add(tgt.slice.value)
    return keys


class TestSignalResultContractStatic(unittest.TestCase):
    """静态契约（不需要数据库与第三方依赖）。"""

    def test_returned_keys_are_all_declared(self):
        declared = set(SignalResult.__annotations__)
        produced = _analyze_return_keys() | _analyze_one_assigned_keys()
        missing = produced - declared
        self.assertEqual(missing, set(),
                         "以下返回字段未在 SignalResult 中声明: %s" % sorted(missing))

    def test_declared_keys_are_all_produced(self):
        declared = set(SignalResult.__annotations__)
        produced = _analyze_return_keys() | _analyze_one_assigned_keys()
        unused = declared - produced - {"error"}      # error 仅走异常路径
        self.assertEqual(unused, set(),
                         "SignalResult 声明了但从未产生的字段: %s" % sorted(unused))

    def test_required_fields_are_produced(self):
        produced = _analyze_return_keys()
        missing = set(REQUIRED_FIELDS) - produced
        self.assertEqual(missing, set(),
                         "必备字段未出现在 analyze() 返回中: %s" % sorted(missing))

    def test_analyze_functions_are_annotated(self):
        """analyze / analyze_one 必须标 -> SignalResult（防止标注被改动）"""
        annotated = set()
        for n in ast.walk(_core_tree()):
            if isinstance(n, ast.FunctionDef) and n.name in ("analyze", "analyze_one"):
                r = n.returns
                if isinstance(r, ast.Name) and r.id == "SignalResult":
                    annotated.add(n.name)
        self.assertEqual(annotated, {"analyze", "analyze_one"},
                         "analyze/analyze_one 缺少 -> SignalResult 标注")


def _runtime_ready():
    if not os.path.exists(os.path.join(ROOT, "data", "tech.db")):
        return False
    try:
        import tushare  # noqa: F401
    except ImportError:
        return False
    return True


@unittest.skipUnless(_runtime_ready(), "需要 data/tech.db + tushare（CI 环境跳过）")
class TestSignalResultContractRuntime(unittest.TestCase):
    def test_runtime_keys_within_contract(self):
        from chipdeep.engine.core import analyze_one
        r = analyze_one("688143.SH", 30, d_today_str="20260918", _market_regime=4.29)
        declared = set(SignalResult.__annotations__)
        self.assertEqual(set(r) - declared, set(),
                         "运行时产生了契约外字段: %s" % sorted(set(r) - declared))
        self.assertEqual(set(REQUIRED_FIELDS) - set(r), set(),
                         "运行时缺少必备字段: %s" % sorted(set(REQUIRED_FIELDS) - set(r)))


if __name__ == "__main__":
    unittest.main(verbosity=2)

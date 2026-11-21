"""返回值契约测试（SignalResult）

v3.0.0 增强（步0）
-----------------
原契约**只校验键名、不校验类型**，因此 `blr_weak: str` 而实际是 `bool`
这类"类型说谎"永远测试不出来。现在三层校验：

**静态层（无需 DB / 凭据）**
  · `core.analyze()` 的 return dict 键 ⊆ 契约；契约 ⊆ 实际产生的键
  · `REQUIRED_FIELDS` ⊆ analyze() 返回键
  · analyze / analyze_one 必须标注 `-> SignalResult`
  · **schema 契约**：db_writer.SIGNAL_COLUMNS 与 labels.LABEL_COLUMNS
    必须全部在 `schema/predictions.sql` 中声明，且两者不重叠

**运行时层（需 data/*.db + 非空 TUSHARE_TOKEN）**
  · 真实调用 `analyze_one()`，校验字段落在契约内、必备字段齐全
  · **类型一致**：每个返回值的 Python 类型必须与注解兼容
"""
import os
import sys
import typing
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # tests/ 内的共享工具

from _ast_utils import assigned_keys, produced_keys, return_keys     # noqa: E402
import _ast_utils                                                    # noqa: E402

from chipdeep.primitives.models import REQUIRED_FIELDS, SignalResult        # noqa: E402


def _analyze_return_keys():
    return return_keys("analyze")


def _analyze_one_assigned_keys():
    return assigned_keys("analyze_one")


class TestSignalResultContractStatic(unittest.TestCase):
    """静态契约（不需要数据库与第三方依赖）。"""

    def test_produced_keys_is_non_trivial(self):
        """防"空守卫"：键提取必须真的提取到东西。

        v3.0 教训：把 `return {...}` 改成 `return _as_native({...})` 后，
        原提取器静默返回空集 —— 契约测试与 golden 覆盖率断言会**同时恒真**。
        """
        keys = produced_keys()
        self.assertGreaterEqual(
            len(keys), 80,
            "从 core.py 提取到的产出键只有 %d 个（提取器失效或返回值结构大改）" % len(keys))
        self.assertIn("stars", keys)
        self.assertIn("cgs", keys)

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
        import ast
        annotated = set()
        for n in ast.walk(_ast_utils.core_tree()):
            if isinstance(n, ast.FunctionDef) and n.name in ("analyze", "analyze_one"):
                r = n.returns
                if isinstance(r, ast.Name) and r.id == "SignalResult":
                    annotated.add(n.name)
        self.assertEqual(annotated, {"analyze", "analyze_one"},
                         "analyze/analyze_one 缺少 -> SignalResult 标注")


class TestSchemaContractStatic(unittest.TestCase):
    """v3.0 新增：写入列必须真实存在于 DDL 权威中，且信号列/标签列不重叠。"""

    def test_all_written_columns_are_declared_in_schema(self):
        from chipdeep.storage import schema
        from chipdeep.storage.db_writer import SIGNAL_COLUMNS
        from chipdeep.storage.labels import LABEL_COLUMNS
        declared = set(schema.expected_columns("predictions"))
        self.assertEqual(set(SIGNAL_COLUMNS) - declared, set(),
                         "SIGNAL_COLUMNS 含 DDL 未声明的列（写库会失败）")
        self.assertEqual(set(LABEL_COLUMNS) - declared, set(),
                         "LABEL_COLUMNS 含 DDL 未声明的列")
        self.assertEqual(set(SIGNAL_COLUMNS) & set(LABEL_COLUMNS), set(),
                         "信号列与标签列重叠 → 结构性误删风险（P0-1 根因）")


def _runtime_ready():
    """运行契约测试的前提：库存在 **且** 有非空 token。

    注意 v3.0 的收紧：原实现只判断 `import tushare` 成功，于是无凭据时
    **不跳过而是直接报错**（本文件曾因此完全无法运行）。
    """
    if not os.path.exists(os.path.join(ROOT, "data", "tech.db")):
        return False
    if not os.environ.get("TUSHARE_TOKEN"):
        return False
    try:
        import tushare  # noqa: F401
    except ImportError:
        return False
    return True


def _type_compatible(value, annotation):
    """宽松但真实的一致性判断：bool 不得充当 str/int 等。"""
    if value is None:
        return True                       # None 由 NULLABLE_FIELDS 约束
    if annotation is bool:
        return isinstance(value, bool)
    if annotation is str:
        return isinstance(value, str)
    if annotation is int:
        return isinstance(value, int) and not isinstance(value, bool)
    if annotation is float:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    origin = typing.get_origin(annotation)
    if origin is list:
        return isinstance(value, list)
    if origin is dict:
        return isinstance(value, dict)
    if origin is typing.Union:            # Optional[x]
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        return any(_type_compatible(value, a) for a in args)
    return True                           # 其它注解不做强校验


@unittest.skipUnless(_runtime_ready(), "需要 data/tech.db + 非空 TUSHARE_TOKEN")
class TestSignalResultContractRuntime(unittest.TestCase):
    def test_runtime_keys_within_contract(self):
        from chipdeep.engine.core import analyze_one
        r = analyze_one("688143.SH", 30, d_today_str="20260918", _market_regime=4.29)
        declared = set(SignalResult.__annotations__)
        self.assertEqual(set(r) - declared, set(),
                         "运行时产生了契约外字段: %s" % sorted(set(r) - declared))
        self.assertEqual(set(REQUIRED_FIELDS) - set(r), set(),
                         "运行时缺少必备字段: %s" % sorted(set(REQUIRED_FIELDS) - set(r)))

    def test_runtime_value_types_match_annotations(self):
        """v3.0 新增：类型也必须对。原契约只比键名，`blr_weak: str` 实为 bool 也测不出。"""
        from chipdeep.engine.core import analyze_one
        hints = typing.get_type_hints(SignalResult)
        r = analyze_one("688143.SH", 30, d_today_str="20260918", _market_regime=4.29)
        bad = []
        for key, value in r.items():
            ann = hints.get(key)
            if ann is None:
                continue
            if not _type_compatible(value, ann):
                bad.append("%s: 值 %r (%s) 与注解 %s 不符"
                           % (key, value, type(value).__name__, ann))
        self.assertEqual(bad, [], "返回值类型与 SignalResult 注解不一致:\n  " + "\n  ".join(bad))


if __name__ == "__main__":
    unittest.main(verbosity=2)

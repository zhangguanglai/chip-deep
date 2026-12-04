"""波段结构方向映射回归测试（纯函数 + 源码守卫，无需数据库）。

覆盖 `core.get_struct_direction()` 与 `STRUCT_DIRECTION`：这是 TASK-0001
修复的 F821 缺口。此前函数引用了从未定义的映射，一旦被外部回测脚本调用
就会 `NameError`；本测试锁定 8 类结构的自然方向与弱信号降级规则。

后 2 项用 AST 校验映射键与 `analyze()` 里的 struct 字面量一致，保证 CI
在没有 numpy/tushare 时也真实执行。

运行: python tests/test_struct_direction.py
"""
import ast
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
CORE = os.path.join(ROOT, "chipdeep", "engine", "core.py")

try:
    from chipdeep.engine import core as _core
except ModuleNotFoundError as exc:   # 只接受运行依赖缺失；core 自身坏掉必须报错
    if exc.name not in {"numpy", "tushare", "pandas"}:
        raise
    _core = None

if _core is not None:
    # 符号被删除时必须 FAIL，而不是伪装成“缺依赖”而整体 skip。
    STRUCT_DIRECTION = getattr(_core, "STRUCT_DIRECTION", None)
    get_struct_direction = getattr(_core, "get_struct_direction", None)
    if STRUCT_DIRECTION is None or get_struct_direction is None:
        raise AssertionError("core.py 缺少 STRUCT_DIRECTION / get_struct_direction")
else:
    STRUCT_DIRECTION = None
    get_struct_direction = None

_skip = unittest.skipUnless(
    get_struct_direction is not None, "需要 core 依赖（numpy/tushare）"
)


@_skip
class TestStructDirection(unittest.TestCase):
    def test_all_eight_structs_are_mapped(self):
        self.assertEqual(len(STRUCT_DIRECTION), 8)

    def test_up_structs(self):
        for name in ("锁仓拉升", "温和上涨", "偏冷收集", "冰点洗盘", "砸盘吸筹"):
            with self.subTest(struct=name):
                self.assertEqual(get_struct_direction(name), "up")

    def test_down_structs(self):
        for name in ("边拉边出", "恐慌出逃"):
            with self.subTest(struct=name):
                self.assertEqual(get_struct_direction(name), "down")

    def test_unknown_struct_is_none(self):
        self.assertEqual(get_struct_direction("方向不明"), "none")
        self.assertEqual(get_struct_direction("不存在的结构"), "none")

    def test_weak_up_struct_is_downgraded(self):
        # 弱信号（<=3★）不应当被回测计为方向性信号
        self.assertEqual(get_struct_direction("温和上涨", stars=3), "none")
        self.assertEqual(get_struct_direction("锁仓拉升", stars=1), "none")

    def test_strong_up_struct_keeps_direction(self):
        self.assertEqual(get_struct_direction("锁仓拉升", stars=4), "up")
        self.assertEqual(get_struct_direction("砸盘吸筹", stars=5), "up")

    def test_down_struct_is_not_downgraded_by_stars(self):
        self.assertEqual(get_struct_direction("恐慌出逃", stars=2), "down")
        self.assertEqual(get_struct_direction("边拉边出", stars=1), "down")


class TestStructDirectionSource(unittest.TestCase):
    """不依赖 numpy/tushare 的源码级守卫，保证 CI 无依赖时也真实执行。"""

    @classmethod
    def setUpClass(cls):
        with open(CORE, encoding="utf-8") as fh:
            cls.tree = ast.parse(fh.read(), CORE)

    def _mapping(self):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == 'STRUCT_DIRECTION'
                for t in node.targets
            ):
                return ast.literal_eval(node.value)
        self.fail("core.py 缺少 STRUCT_DIRECTION 赋值")

    def test_mapping_keys_match_analyze_one_literals(self):
        mapping = self._mapping()
        literals = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef) and node.name == 'analyze':
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Assign) and any(
                        isinstance(t, ast.Name) and t.id == 'struct'
                        for t in sub.targets
                    ) and isinstance(sub.value, ast.Constant):
                        literals.add(sub.value.value)
        self.assertEqual(set(mapping), literals)

    def test_mapping_directions(self):
        mapping = self._mapping()
        up = {'锁仓拉升', '温和上涨', '偏冷收集', '冰点洗盘', '砸盘吸筹'}
        down = {'边拉边出', '恐慌出逃'}
        self.assertEqual({k for k, v in mapping.items() if v == 'up'}, up)
        self.assertEqual({k for k, v in mapping.items() if v == 'down'}, down)
        self.assertEqual(mapping.get('方向不明'), 'none')


if __name__ == "__main__":
    unittest.main(verbosity=2)

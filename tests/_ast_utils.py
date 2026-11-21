"""测试用 AST 工具（v3.0）

为什么需要单独抽出
------------------
`analyze()` 的返回值现在被 `_as_native({...})` 包装（统一把 numpy 标量转成原生
Python 类型）。原先"找 `ast.Return` 且其 value 是 `ast.Dict`"的写法随即**静默失效**：
产出键集合变成空集，于是

  * `test_declared_keys_are_all_produced` 报"契约里 91 个字段从未产生"；
  * 更危险的是 golden 覆盖率断言 `missing = produced - covered` 变成**恒真**
    —— 又出现了一个"看起来在守"的空守卫。

因此这里统一实现"从 return 表达式中提取 dict 字面量键"，并让调用方加上
**非空断言**（见 test_contract.py::test_produced_keys_is_non_trivial）。
"""
import ast
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE_PATH = os.path.join(ROOT, "chipdeep", "engine", "core.py")


def core_tree():
    with open(CORE_PATH, encoding="utf-8") as fh:
        return ast.parse(fh.read())


def _dict_keys(node):
    keys = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Dict):
            keys |= {k.value for k in sub.keys if isinstance(k, ast.Constant)}
    return keys


def return_keys(funcname="analyze"):
    """函数内所有 `return {...}` 的键（兼容 `return wrapper({...})`）。"""
    keys = set()
    for n in ast.walk(core_tree()):
        if isinstance(n, ast.FunctionDef) and n.name == funcname:
            for node in ast.walk(n):
                if isinstance(node, ast.Return) and node.value is not None:
                    keys |= _dict_keys(node.value)
    return keys


def assigned_keys(funcname="analyze_one"):
    """`r['xxx'] = ...` 形式的动态键。"""
    keys = set()
    for n in ast.walk(core_tree()):
        if isinstance(n, ast.FunctionDef) and n.name == funcname:
            for node in ast.walk(n):
                if isinstance(node, ast.Assign):
                    for tgt in node.targets:
                        if isinstance(tgt, ast.Subscript) and isinstance(tgt.slice, ast.Constant):
                            keys.add(tgt.slice.value)
    return keys


def produced_keys():
    """analyze() 返回键 ∪ analyze_one() 追加键。"""
    return return_keys("analyze") | assigned_keys("analyze_one")

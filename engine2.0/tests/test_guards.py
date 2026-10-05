"""语义守卫（v3.0 · 步0）—— 替代"扫字符串"式的伪防线

为什么重写
----------
重构前的三条静态防线实测**全部失效**，且失效方式是"看起来在守"：

| 原防线 | 实测问题 |
|:--|:--|
| 禁止裸 except | 只查 `except:`（全项目 0 处，**恒真**）；18 处 `except Exception: pass` 全部放行 |
| 禁止相对路径 | `if "os.path.join" in line: continue` —— 恰好豁免了 `core.py`/`report.py` 两个真 bug；规则文案还把错误写法当规范 |
| 包级导出符号存在 | 不校验 `__all__`；`_defined_names` 递归进嵌套作用域，函数内局部名即可满足 |

本模块的做法：
1. **语义化**：用 AST 判断"处理器是否只 pass 且捕获 Exception 系"，而不是匹配字符串；
2. **自检（mutation test）**：把守卫函数回放到**故意写坏**的合成源码上，
   断言它必须报警 —— 防止再次出现"恒真守卫"（见 falsification_playbook 规则 9）。
"""
import ast
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "chipdeep")
# 必须自举：CI 以 `python tests/test_guards.py` 直接运行（无 PYTHONPATH）。
# 缺失这一行时 `import chipdeep` 会 ModuleNotFoundError —— 本文件第一版就是这样
# 在 CI 第 1 步直接失败（对抗性复核发现；当时的验证总是带 PYTHONPATH，掩盖了它）。
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

SKIP_DIRS = {"__pycache__", "data", "archive", ".reasonix", "tests", ".git"}

# 捕获这些异常名且函数体"无可观测动作"，视为"静默吞异常"
BROAD = {"Exception", "BaseException"}
# 允许的例外必须**显式标注理由**，且理由不得是占位符：
# `# noqa: BLE001 - <至少 8 个字符的说明>`
# 反例（第一版会放过）：`- x`、`-.`、`- TODO`（对抗性复核已证伪）
NOQA_RE = re.compile(r"#\s*noqa:\s*BLE001\s*-\s*(\S.{6,})")
PLACEHOLDER_REASONS = {"todo", "tbd", "fixme", "xxx", "n/a", "none"}
# 棘轮：已标注理由的静默吞异常总数上限。新增必须**故意**上调该常数，
# 让"又多一个"成为一次显式决定，而不是悄悄混过。
MAX_ANNOTATED_SILENT = 9

# 只有这些文件可以推导自身位置（唯一路径权威）
PATH_AUTHORITY = {"chipdeep/paths.py"}


def _py_files(root=PKG):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            if fn.endswith(".py"):
                yield os.path.join(dirpath, fn)


def _rel(path):
    return os.path.relpath(path, ROOT).replace(os.sep, "/")


def _parse(src, filename="<synthetic>"):
    return ast.parse(src, filename=filename)


# ── 守卫 1：静默吞异常 ────────────────────────────────────────
_SILENT_NODES = (ast.Pass, ast.Continue, ast.Break)


def _is_silent_body(body):
    """处理器体是否"无可观测动作"。

    第一版只认 `pass`，因此放过 `continue` / `return None` / `...`
    （对抗性复核指出：`market_momentum.py:74` 的 `except Exception: return None`
    正是"regime 静默变 0"的入口，却完全不报警）。
    """
    if not body:
        return True
    for b in body:
        if isinstance(b, _SILENT_NODES):
            continue
        if isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant) \
                and b.value.value is Ellipsis:
            continue
        if isinstance(b, ast.Return) and (
                b.value is None
                or (isinstance(b.value, ast.Constant) and b.value.value is None)):
            continue
        return False
    return True


def silent_except_violations(src, filename="<synthetic>"):
    """返回 [(行号, 说明)]：捕获 Exception 系、函数体无可观测动作、又无合规理由标注。"""
    lines = src.split("\n")
    out = []
    for node in ast.walk(_parse(src)):
        if not isinstance(node, ast.ExceptHandler):
            continue
        if not _is_silent_body(node.body):
            continue
        caught = ast.unparse(node.type) if node.type is not None else "BARE"
        names = ({n.id for n in ast.walk(node.type) if isinstance(n, ast.Name)}
                 if node.type is not None else set())
        if node.type is None or (names & BROAD):
            line = lines[node.lineno - 1] if node.lineno - 1 < len(lines) else ""
            m = NOQA_RE.search(line)
            if not m:
                out.append((node.lineno, "except %s: 无可观测动作且无合规理由标注" % caught))
            elif m.group(1).strip().lower().split()[0].rstrip(":,.，。") in PLACEHOLDER_REASONS:
                out.append((node.lineno, "except %s: 理由为占位符 %r" % (caught, m.group(1))))
    return out


def annotated_silent_count(root=PKG):
    """全项目"已合规标注"的静默吞异常数量（棘轮用）。"""
    n = 0
    for path in _py_files(root):
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
        lines = src.split("\n")
        for node in ast.walk(_parse(src)):
            if isinstance(node, ast.ExceptHandler) and _is_silent_body(node.body):
                names = ({x.id for x in ast.walk(node.type) if isinstance(x, ast.Name)}
                         if node.type is not None else set())
                if node.type is None or (names & BROAD):
                    if NOQA_RE.search(lines[node.lineno - 1]):
                        n += 1
    return n


# ── 守卫 2：路径推导只能出现在 paths.py ──────────────────────
def path_derivation_violations(src, filename="<synthetic>"):
    """`chipdeep/paths.py` 之外任何 `__file__` 用法（含字符串形式）都算违规。

    直接指向 P0-2：包化重构把 core.py/report.py 移进子包，文件内
    `dirname(__file__)/data` 的语义随之改变 → 静默失效。禁止自推位置即可根除。
    字符串形式（`globals()['__file__']`）是对抗性复核指出的绕过路径，已覆盖。
    """
    out = []
    for node in ast.walk(_parse(src)):
        if isinstance(node, ast.Name) and node.id == "__file__":
            out.append((node.lineno, "使用了 __file__ 推导路径（应改为 chipdeep.paths）"))
        elif isinstance(node, ast.Constant) and node.value == "__file__":
            out.append((node.lineno, "以字符串形式引用 '__file__'（绕过路径权威规则）"))
    return out


# ── 守卫 3：dict 字面量重复键 ────────────────────────────────
def duplicate_dict_key_violations(src, filename="<synthetic>"):
    out = []
    for node in ast.walk(_parse(src)):
        if not isinstance(node, ast.Dict):
            continue
        seen = {}
        for k in node.keys:
            if isinstance(k, ast.Constant) and isinstance(k.value, (str, int, float)):
                if k.value in seen:
                    out.append((k.lineno, "dict 重复字面键 %r（覆盖前值，静默）" % k.value))
                seen[k.value] = k.lineno
    return out


def iter_violations(fn, root=PKG):
    for path in _py_files(root):
        rel = _rel(path)
        if fn is path_derivation_violations and rel in PATH_AUTHORITY:
            continue
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
        for lineno, msg in fn(src, rel):
            yield "%s:%d  %s" % (rel, lineno, msg)


# ── 守卫 4：惰性门面 ─────────────────────────────────────────
def facade_violations():
    """`_EXPORTS` 的每个目标符号必须在目标模块的**顶层**真实定义，且 `__all__` 一致。

    用 AST 而不是 import：导出目标（core / report）依赖 numpy，
    而 CI **不安装第三方依赖**；import 方式会让这条守卫在 CI 里必然失败。
    只用顶层定义（不 `ast.walk`），从而堵住原防线"函数内局部名也算数"的漏洞；
    原防线也**从不校验 `__all__`**。
    """
    import chipdeep
    out = []
    exports = getattr(chipdeep, "_EXPORTS", None)
    if not isinstance(exports, dict) or not exports:
        return ["chipdeep/__init__.py 未定义可校验的 _EXPORTS 映射"]
    if sorted(exports) != sorted(chipdeep.__all__):
        out.append("__all__ 与 _EXPORTS 不一致: %s vs %s"
                   % (sorted(chipdeep.__all__), sorted(exports)))
    for name, (modname, attr) in exports.items():
        rel = modname.replace(".", os.sep) + ".py"
        path = os.path.join(ROOT, rel)
        if not os.path.exists(path):
            out.append("导出 %s 的模块不存在: %s" % (name, modname))
            continue
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        defined = set()
        for node in tree.body:                     # 只顶层作用域
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                defined.add(node.name)
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        defined.add(t.id)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for a in node.names:
                    defined.add(a.asname or a.name.split(".")[0])
        if attr not in defined:
            out.append("导出 %s 指向 %s 中不存在的顶层符号 %s" % (name, modname, attr))
    return out


# ══════════════════════════════════════════════════════════════
# 实际检查
# ══════════════════════════════════════════════════════════════
class TestNoSilentExcept(unittest.TestCase):
    def test_no_unannotated_silent_except(self):
        bad = list(iter_violations(silent_except_violations))
        self.assertEqual(bad, [], "存在未标注理由的静默吞异常:\n  " + "\n  ".join(bad))

    def test_annotated_silent_count_is_ratcheted(self):
        """棘轮：已标注的静默吞异常不得超过上限。

        作用：把"再多一个静默吞异常"变成**需要主动修改常数**的决定。
        数量**下降**说明清理有进展，此时应同步下调 MAX_ANNOTATED_SILENT。
        """
        n = annotated_silent_count()
        self.assertLessEqual(
            n, MAX_ANNOTATED_SILENT,
            "已标注的静默吞异常 %d 个 > 上限 %d：请修复或显式上调 MAX_ANNOTATED_SILENT"
            % (n, MAX_ANNOTATED_SILENT))

    def test_guard_has_no_bare_except_either(self):
        """项目自身 0 个裸 `except:`（原先唯一生效的检查，此处保留）。"""
        bad = []
        for path in _py_files():
            with open(path, encoding="utf-8") as fh:
                tree = _parse(fh.read())
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler) and node.type is None:
                    bad.append("%s:%d" % (_rel(path), node.lineno))
        self.assertEqual(bad, [], "存在裸 except: %s" % bad)


class TestPathAuthority(unittest.TestCase):
    def test_only_paths_module_uses_dunder_file(self):
        bad = list(iter_violations(path_derivation_violations))
        self.assertEqual(bad, [], "只允许 chipdeep/paths.py 推导自身位置:\n  " + "\n  ".join(bad))


class TestNoDuplicateDictKeys(unittest.TestCase):
    def test_no_duplicate_keys(self):
        bad = list(iter_violations(duplicate_dict_key_violations))
        self.assertEqual(bad, [], "存在重复 dict 字面键（后者静默覆盖前者）:\n  " + "\n  ".join(bad))


class TestPackageFacade(unittest.TestCase):
    def test_exports_resolvable_and_all_consistent(self):
        bad = facade_violations()
        self.assertEqual(bad, [], "包级导出门面不一致:\n  " + "\n  ".join(bad))

    def test_bogus_export_is_flagged(self):
        """mutation：凭空加一个指向不存在符号的导出，必须被抓到。"""
        import chipdeep
        original = dict(chipdeep._EXPORTS)
        try:
            chipdeep._EXPORTS["__bogus__"] = ("chipdeep.version", "no_such_symbol")
            violations = facade_violations()
            self.assertTrue(any("no_such_symbol" in v for v in violations),
                            "伪造的导出未被识别: %r" % violations)
        finally:
            chipdeep._EXPORTS.clear()
            chipdeep._EXPORTS.update(original)

    def test_import_has_no_side_effects(self):
        """导入包/子模块不得构造 Tushare 客户端（原 core 在模块级调用 ts.pro_api）。

        断言是精确的：导入完成后 provider 单例必须仍为 None。
        CI（不装第三方依赖）下只导入不需要 numpy 的模块，仍然验证同一件事。
        """
        import importlib.util
        import subprocess
        import sys
        imports = ["import chipdeep", "import chipdeep.storage.provider as p"]
        if importlib.util.find_spec("numpy") is not None:
            imports.append("import chipdeep.engine.core")     # 需要 numpy；CI 无依赖时跳过
        code = (";".join(imports)
                + ";assert p._provider is None, 'import 期构造了 Tushare 客户端';print('OK')")
        env = dict(os.environ)
        env.pop("TUSHARE_TOKEN", None)          # 无凭据也必须能导入
        env["PYTHONPATH"] = ROOT
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True,
                              text=True, env=env, cwd=ROOT)
        self.assertEqual(proc.returncode, 0,
                         "无 TUSHARE_TOKEN 时导入失败（导入期副作用未清除）:\n%s%s"
                         % (proc.stdout, proc.stderr))
        self.assertIn("OK", proc.stdout)


# ══════════════════════════════════════════════════════════════
# Mutation self-check：守卫必须能抓到"故意写坏"的代码
# ══════════════════════════════════════════════════════════════
class TestGuardsAreNotTautological(unittest.TestCase):
    """防止"恒真守卫"复发 —— 原 P0-B 防线就是恒真的。"""

    BAD_EXCEPT = "import logging\nlog = logging.getLogger(__name__)\n"
    GOOD_EXCEPT = "import logging\nlog = logging.getLogger(__name__)\n"

    def test_bare_except_is_flagged(self):
        src = self.BAD_EXCEPT + "def f():\n    try:\n        g()\n    except:\n        pass\n"
        self.assertTrue(silent_except_violations(src), "裸 except 未被识别")

    def test_except_exception_pass_is_flagged(self):
        """原防线对这条**不报警**（只查裸 except），这正是 18 处漏网的原因。"""
        src = self.BAD_EXCEPT + "def f():\n    try:\n        g()\n    except Exception:\n        pass\n"
        self.assertTrue(silent_except_violations(src), "except Exception: pass 未被识别")

    def test_except_baseexception_pass_is_flagged(self):
        src = self.BAD_EXCEPT + "def f():\n    try:\n        g()\n    except BaseException:\n        pass\n"
        self.assertTrue(silent_except_violations(src), "except BaseException: pass 未被识别")

    def test_annotated_reason_is_allowed(self):
        src = (self.GOOD_EXCEPT
               + "def f():\n    try:\n        g()\n"
                 "    except Exception:  # noqa: BLE001 - 辅助字段缺失不阻断\n        pass\n")
        self.assertFalse(silent_except_violations(src), "已标注理由的仍被误报")

    def test_short_or_placeholder_reason_is_rejected(self):
        """对抗性复核指出：`- x` / `-.` / `- TODO` 这类占位理由形同豁免。"""
        for reason in ("x", "-.", "TODO", "n/a"):
            src = (self.GOOD_EXCEPT
                   + "def f():\n    try:\n        g()\n"
                     "    except Exception:  # noqa: BLE001 - %s\n        pass\n" % reason)
            self.assertTrue(silent_except_violations(src),
                            "占位/过短理由 %r 未被拒绝" % reason)

    def test_other_silent_shapes_are_flagged(self):
        """第一版只认 pass，放过了 continue / return None / ...（已证伪的漏洞）。"""
        shapes = {
            "continue": "def f():\n    for i in x:\n        try:\n            g(i)\n        except Exception:\n            continue\n",
            "return None": "def f():\n    try:\n        g()\n    except Exception:\n        return None\n",
            "bare return": "def f():\n    try:\n        g()\n    except Exception:\n        return\n",
            "ellipsis": "def f():\n    try:\n        g()\n    except Exception:\n        ...\n",
            "empty body": "def f():\n    try:\n        g()\n    except Exception:\n        pass\n",
        }
        for name, src in shapes.items():
            self.assertTrue(silent_except_violations(self.GOOD_EXCEPT + src),
                            "形态 %s 未被识别" % name)

    def test_actionable_body_is_allowed(self):
        src = (self.GOOD_EXCEPT
               + "def f():\n    try:\n        g()\n"
                 "    except Exception as e:\n        log.warning('%s', e)\n        return None\n")
        self.assertFalse(silent_except_violations(src), "有日志动作的处理器被误报")

    def test_logging_except_is_allowed(self):
        src = (self.GOOD_EXCEPT
               + "def f():\n    try:\n        g()\n"
                 "    except Exception as e:\n        log.warning('%s', e)\n")
        self.assertFalse(silent_except_violations(src), "有日志的处理器被误报")

    def test_path_derivation_is_flagged(self):
        src = "import os\np = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'x.db')\n"
        self.assertTrue(path_derivation_violations(src), "__file__ 路径推导未被识别")

    def test_string_form_dunder_file_is_flagged(self):
        """对抗性复核指出的绕过：globals()['__file__'] / sys.modules[...].__file__。"""
        for src in ("p = globals()['__file__']\n",
                    "import sys\np = getattr(sys.modules[__name__], '__file__')\n"):
            self.assertTrue(path_derivation_violations(src),
                            "字符串形式的 __file__ 未被识别: %r" % src)

    def test_paths_via_authority_is_allowed(self):
        src = "import os\nfrom chipdeep.paths import DATA_DIR\np = os.path.join(DATA_DIR, 'x.db')\n"
        self.assertFalse(path_derivation_violations(src), "经 paths 取路径被误报")

    def test_duplicate_dict_key_is_flagged(self):
        src = "D = {'price_chg_5d': round(1.0, 1), 'price_chg_5d': round(1.0, 2)}\n"
        self.assertTrue(duplicate_dict_key_violations(src), "重复字面键未被识别")

    def test_unique_dict_keys_are_allowed(self):
        src = "D = {'a': 1, 'b': 2}\n"
        self.assertFalse(duplicate_dict_key_violations(src), "唯一键被误报")


if __name__ == "__main__":
    unittest.main(verbosity=2)

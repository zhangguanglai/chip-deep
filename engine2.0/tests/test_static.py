"""chip-deep 静态回归测试

设计原则
--------
仅用**标准库 + AST**，不依赖 tushare / pandas / numpy ——
这样 CI 与本地都能在**无数据、无凭据**的环境下运行，秒级完成。

覆盖本次 P0 修复的回归防线：
  P0-A  包级导出符号必须真实存在（原 __init__.py 有 4 个死引用）
  P0-B  核心路径禁止裸 except；run_daily 必须收集分析错误（不得静默丢弃）
  P0-C  池配置单一来源（CGS_STRONG 不得本地重复定义）

附带：全项目语法编译、schema 文件与列数一致性。

运行
----
    python -m unittest discover -s engine2.0/tests -v
    # 或
    python engine2.0/tests/test_static.py
"""
import ast
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "chipdeep")

# 核心路径：禁止裸 except（展示/图表层留待后续清理）
# v2.9.2 起代码已迁入 chipdeep/ 子包，以下为包内相对路径
CORE_PATH = [
    "engine/core.py", "apps/run_daily.py", "storage/raw_data.py", "storage/provider.py",
    "primitives/chip_momentum.py", "primitives/market_momentum.py",
    "apps/report.py", "apps/gen_batch_report.py",
]

# 扫描时跳过的目录（顶层文件夹名 + 包内不需要扫的）
SKIP_DIRS = {"__pycache__", "data", "archive", ".reasonix", "tests", ".git"}


def _tree(path):
    with open(path, encoding="utf-8") as f:
        return ast.parse(f.read(), filename=path)


def _defined_names(path):
    """递归收集模块内定义的所有顶层名（函数/类/赋值/导入）。"""
    out = set()
    for n in ast.walk(_tree(path)):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(n.name)
        elif isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    out.add(t.id)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                out.add(a.asname or a.name.split(".")[0])
    return out


class TestPackageExports(unittest.TestCase):
    """P0-A: __init__.py 引用的模块与符号必须真实存在。"""

    def test_init_imports_resolvable(self):
        init = os.path.join(PKG, "__init__.py")
        checked = 0
        for node in ast.walk(_tree(init)):
            if not isinstance(node, ast.ImportFrom) or not node.module:
                continue
            modfile = os.path.join(ROOT, node.module.replace(".", os.sep) + ".py")
            self.assertTrue(os.path.exists(modfile),
                            "__init__.py 导入了不存在的模块: %s" % node.module)
            defined = _defined_names(modfile)
            for alias in node.names:
                self.assertIn(alias.name, defined,
                              "%s.%s 未在 %s.py 中定义" % (node.module, alias.name, node.module))
                checked += 1
        self.assertGreater(checked, 0, "__init__.py 未解析到任何导入（测试自身失效）")


class TestNoBareExcept(unittest.TestCase):
    """P0-B: 全项目禁止裸 except。

    裸 except 会捕获 BaseException（含 KeyboardInterrupt / SystemExit），
    导致 Ctrl+C 无法中断、进程无法正常退出。
    核心路径（CORE_PATH）必须严格为 0；本测试覆盖**所有源文件**（排除 LEGACY/tests）。
    """

    def test_core_path_has_no_bare_except(self):
        offenders = []
        for f in CORE_PATH:
            p = os.path.join(PKG, f)
            if not os.path.exists(p):
                continue
            for n in ast.walk(_tree(p)):
                if isinstance(n, ast.ExceptHandler) and n.type is None:
                    offenders.append("%s:%d" % (f, n.lineno))
        self.assertEqual(offenders, [], "核心路径仍有裸 except: %s" % offenders)

    def test_no_bare_except_anywhere(self):
        offenders = []
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for fn in filenames:
                if not fn.endswith(".py"):
                    continue
                p = os.path.join(dirpath, fn)
                rel = os.path.relpath(p, ROOT).replace(os.sep, "/")
                for n in ast.walk(_tree(p)):
                    if isinstance(n, ast.ExceptHandler) and n.type is None:
                        offenders.append("%s:%d" % (rel, n.lineno))
        self.assertEqual(offenders, [], "全项目仍有裸 except: %s" % offenders)


class TestNoSilentErrorDrop(unittest.TestCase):
    """P0-B: run_daily 必须收集分析错误，不得静默丢弃（曾导致 5 个交易日信号消失）。"""

    def test_run_daily_collects_errors(self):
        with open(os.path.join(PKG, "apps", "run_daily.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("errors.append", src, "run_daily.py 未收集分析错误（P0-B 回归）")
        self.assertIn("r.get('error')", src, "run_daily.py 未显式处理 analyze 返回的 error（P0-B 回归）")


class TestPoolConfigSingleSource(unittest.TestCase):
    """P0-C: 池配置单一来源 —— 禁止同一参数多处定义。

    v2.9.1: 权威已**统一到 configs/**（tech: configs/tech.py, medical: configs/medical.py）。
    历史背景: 同一参数曾三处口径不一致 —— configs/medical.py 写 5、
    pools/config_medical.py 写 10、config.toml [pools.medical] 写 cgs_strong=5，
    且 config.toml 那份还带 50 只（错误）codes，导致医疗池星级错判。
    本测试由「必须从 pools 导入」改为**正向**规范：CGS_STRONG 只允许在 configs/ 定义。
    """

    ALLOWED_CGS_FILES = {"chipdeep/config/tech.py", "chipdeep/config/medical.py"}

    def test_cgs_strong_defined_only_in_configs(self):
        offenders = []
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for fn in filenames:
                if not fn.endswith(".py"):
                    continue
                p = os.path.join(dirpath, fn)
                rel = os.path.relpath(p, ROOT).replace(os.sep, "/")
                for n in ast.walk(_tree(p)):
                    if isinstance(n, ast.Assign):
                        for t in n.targets:
                            if isinstance(t, ast.Name) and t.id == "CGS_STRONG":
                                if rel not in self.ALLOWED_CGS_FILES:
                                    offenders.append("%s:%d" % (rel, n.lineno))
        self.assertEqual(offenders, [],
                         "CGS_STRONG 只应在 configs/ 的池配置中定义，违规处: %s" % offenders)

    def test_medical_pool_config_is_authoritative(self):
        """configs/medical.py 必须是医疗池的完整权威（五项齐备）。"""
        defined = _defined_names(os.path.join(PKG, "config", "medical.py"))
        for k in ("CODES", "CGS_STRONG", "REGIME_BASE", "DB", "NAME"):
            self.assertIn(k, defined, "configs/medical.py 缺少 %s（医疗池权威配置）" % k)

    def test_no_legacy_pool_config_entry(self):
        """防止回退到双入口: pools/config_medical.py 不得重新出现。"""
        self.assertFalse(os.path.exists(os.path.join(PKG, "pools", "config_medical.py")),
                         "pools/config_medical.py 已废弃（v2.9.1 统一到 configs/），不应重新引入")

    def test_config_toml_has_no_medical_pool_section(self):
        """防止死配置复活: config.toml 不应再含 [pools.medical]（旧值 50只/cgs=5 错误）。"""
        import toml
        cfg = toml.load(os.path.join(ROOT, "config.toml"))
        self.assertNotIn("medical", cfg.get("pools", {}),
                         "config.toml 不应含 [pools.medical]（权威在 configs/medical.py）")


class TestCoreModulesImportable(unittest.TestCase):
    """P0-A（运行时）: 以项目**真实方式**导入核心模块。

    注意: 目录名 `engine2.0` 含点号且以数字开头，**不是合法的 Python 标识符**，
    因此 `import engine2.0` 在语法层面就不可能成功。本项目的标准做法是
    `sys.path.insert(0, engine2.0)` + 绝对导入（见 run_daily.py / report.py）。
    此处验证的正是这条真实路径。
    """

    def test_core_modules_import(self):
        try:
            import tushare  # noqa: F401
        except ImportError:
            self.skipTest("未安装 tushare（CI 环境），跳过运行时导入测试")
        if ROOT not in sys.path:
            sys.path.insert(0, ROOT)
        import importlib
        for m in ("chipdeep.engine.core", "chipdeep.apps.report",
                  "chipdeep.primitives.market_momentum", "chipdeep.primitives.chip_momentum",
                  "chipdeep.apps.run_daily"):
            importlib.import_module(m)


class TestStaticIntegrity(unittest.TestCase):
    """附带的工程化检查。"""
    def test_all_modules_compile(self):
        bad = []
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for fn in filenames:
                if not fn.endswith(".py"):
                    continue
                p = os.path.join(dirpath, fn)
                try:
                    with open(p, encoding="utf-8") as fh:
                        compile(fh.read(), p, "exec")
                except Exception as e:                     # noqa: BLE001 - 测试需捕获全部
                    bad.append("%s: %s" % (p, e))
        self.assertEqual(bad, [], "存在无法编译的文件:\n" + "\n".join(bad))

    def test_schema_files_present(self):
        for f in ("schema/predictions.sql", "schema/raw_data.sql"):
            self.assertTrue(os.path.exists(os.path.join(ROOT, f)), "缺少 %s" % f)

    def test_predictions_schema_column_count(self):
        with open(os.path.join(ROOT, "schema", "predictions.sql"), encoding="utf-8") as fh:
            sql = fh.read()
        m = re.search(r"CREATE TABLE predictions\((.*?)\n\);", sql, re.S)
        self.assertIsNotNone(m, "schema/predictions.sql 未找到 CREATE TABLE predictions")
        cols = [ln for ln in m.group(1).split("\n") if ln.strip() and not ln.strip().startswith("--")]
        self.assertEqual(len(cols), 52, "predictions 列数应为 52，实际 %d" % len(cols))


class TestNoRelativeDataPaths(unittest.TestCase):
    """禁止用相对路径访问 data/。

    相对路径依赖 cwd：从非 engine2.0 目录运行时，`sqlite3.connect('data/xxx.db')`
    会静默失败（曾使 turnover_today 静默变 0，被裸 except 掩盖）。
    必须使用 os.path.join(os.path.dirname(__file__), 'data', ...)。
    """

    def test_no_relative_data_path_literal(self):
        bad = []
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for fn in filenames:
                if not fn.endswith(".py"):
                    continue
                p = os.path.join(dirpath, fn)
                rel = os.path.relpath(p, ROOT).replace(os.sep, "/")
                with open(p, encoding="utf-8") as fh:
                    for i, line in enumerate(fh, 1):
                        s = line.strip()
                        if s.startswith("#") or "os.path.join" in line:
                            continue
                        if re.search(r"""['"]data/""", line):
                            bad.append("%s:%d: %s" % (rel, i, s[:70]))
        self.assertEqual(bad, [], "存在相对路径 data/ 字面量:\n  " + "\n  ".join(bad))


class TestNoSecretsInConfig(unittest.TestCase):
    """禁止密钥明文进入仓库配置。

    背景: config.toml 曾含明文 Tushare token（且代码实际读环境变量，该值从未被使用），
    随首次提交进入 git 历史 —— 工作区已于 v2.9 清理，但仍需防止再次发生。
    """

    SECRET_KEYS = ("token", "secret", "password", "passwd", "api_key", "apikey", "access_key")

    def _iter_configs(self):
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for fn in filenames:
                if fn.endswith((".toml", ".ini", ".cfg")) or fn in ("config.json", "secrets.json"):
                    yield os.path.join(dirpath, fn)

    def test_no_plaintext_secret_in_configs(self):
        bad = []
        for p in self._iter_configs():
            rel = os.path.relpath(p, ROOT).replace(os.sep, "/")
            with open(p, encoding="utf-8") as fh:
                for i, line in enumerate(fh, 1):
                    s = line.strip()
                    if s.startswith("#") or "=" not in s:
                        continue
                    key = s.split("=", 1)[0].strip().lower()
                    val = s.split("=", 1)[1].split("#", 1)[0].strip().strip('"').strip("'")
                    if any(k in key for k in self.SECRET_KEYS) and val:
                        bad.append("%s:%d  %s = <非空值>" % (rel, i, key))
        self.assertEqual(bad, [], "配置中存在明文密钥:\n  " + "\n  ".join(bad))


if __name__ == "__main__":
    unittest.main(verbosity=2)

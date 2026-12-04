"""路径权威与兼容入口回归守卫（TASK-0003）。

为什么需要
----------
`chipdeep/paths.py` 是项目内唯一的路径权威，但此前只导出 `RAW_DB` 与
`pool_db()`，调用方要为 tech/medical 池各写一次 `pool_db('...')`；而根目录的
兼容入口（`run_daily.py` 等）又自行推导仓库根。缺少跨 cwd 的回归测试，
"路径单点权威"就无法被证伪：入口在仓库根能跑、换个 cwd 就静默失效。

本文件只守两件事（不涉及业务行为）：

1. 路径常量：`ROOT` 就是仓库根；`RAW_DB` / `TECH_DB` / `MEDICAL_DB` 都落在
   `DATA_DIR` 且文件名正确；`pool_db()` 与两个新常量等价。
2. 兼容入口：4 个根目录 wrapper 从**仓库根**与**临时 cwd**（`PYTHONPATH=仓库根`）
   执行 `--help` 都返回 0、stderr 无 `Traceback`。

CI 无第三方依赖时，入口 `--help` 检查只对"缺 numpy/toml/tushare 等第三方包"
**显式 skip**；项目内部模块缺失或其它异常一律判失败，不会被 skip 掩盖。
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 自举：CI 以 `python tests/test_path_authority.py` 直接运行（无 PYTHONPATH）。
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from chipdeep import paths  # noqa: E402

# 根目录兼容入口（薄 wrapper）。
ENTRYPOINTS = (
    "run_daily.py",
    "backtest_guard.py",
    "capacity_check.py",
    "verify_data_quality.py",
)

# requirements.txt 中的第三方依赖。仅这些缺失才允许 skip 入口 --help 检查；
# 项目内部模块（chipdeep.*）缺失不算"无依赖环境"，必须判失败。
THIRD_PARTY_DEPS = frozenset({
    "numpy", "pandas", "toml", "tushare", "six", "matplotlib", "requests", "dateutil",
})

# `ModuleNotFoundError: No module named 'numpy'` / `No module named 'toml'`
_MISSING_MODULE_RE = re.compile(
    r"(?:ModuleNotFoundError|ImportError):\s*No module named '([^']+)'"
)

HELP_TIMEOUT_SECONDS = 120


def _missing_third_party(stderr):
    """若失败原因只是缺 requirements.txt 里的第三方包，返回该包名；否则返回 None。"""
    for match in _MISSING_MODULE_RE.finditer(stderr):
        top_level = match.group(1).split(".", 1)[0]
        if top_level in THIRD_PARTY_DEPS:
            return top_level
    return None


def _run_help(script, cwd):
    """在 cwd 下执行 `python <repo>/<script> --help`，返回 CompletedProcess。"""
    env = dict(os.environ)
    # 临时 cwd 下必须能 import chipdeep；保留调用方已有的 PYTHONPATH。
    inherited = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = ROOT + (os.pathsep + inherited if inherited else "")
    # 避免在仓库里留下 __pycache__。
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, os.path.join(ROOT, script), "--help"],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=HELP_TIMEOUT_SECONDS,
    )


class TestPathConstants(unittest.TestCase):
    """路径权威自身的断言 —— 不依赖第三方库，CI 无依赖环境也必须跑。"""

    def test_root_is_repository_root(self):
        self.assertEqual(os.path.abspath(paths.ROOT), ROOT)
        for name in ("pyproject.toml", "README.md"):
            with self.subTest(marker=name):
                self.assertTrue(
                    os.path.isfile(os.path.join(paths.ROOT, name)),
                    "ROOT 不是仓库根：找不到 %s" % name,
                )
        self.assertEqual(paths.PKG_DIR, os.path.join(paths.ROOT, "chipdeep"))
        self.assertEqual(paths.DATA_DIR, os.path.join(paths.ROOT, "data"))
        self.assertEqual(paths.CONFIG_TOML, os.path.join(paths.ROOT, "config.toml"))

    def test_db_constants_live_under_data_dir(self):
        cases = (
            ("RAW_DB", paths.RAW_DB, "raw_data.db"),
            ("TECH_DB", paths.TECH_DB, "tech.db"),
            ("MEDICAL_DB", paths.MEDICAL_DB, "medical.db"),
        )
        for label, value, filename in cases:
            with self.subTest(constant=label):
                self.assertEqual(
                    os.path.dirname(value), paths.DATA_DIR,
                    "%s 不在 DATA_DIR 下：%s" % (label, value),
                )
                self.assertEqual(
                    os.path.basename(value), filename,
                    "%s 文件名错误：%s" % (label, value),
                )

    def test_pool_db_matches_db_constants(self):
        self.assertEqual(paths.pool_db("tech"), paths.TECH_DB)
        self.assertEqual(paths.pool_db("medical"), paths.MEDICAL_DB)

    def test_pool_db_preserves_existing_semantics(self):
        """新增常量不得改变 pool_db()/RAW_DB 的既有语义。"""
        self.assertEqual(paths.pool_db("tech"), os.path.join(paths.DATA_DIR, "tech.db"))
        self.assertEqual(paths.pool_db("medical"), os.path.join(paths.DATA_DIR, "medical.db"))
        self.assertEqual(paths.RAW_DB, os.path.join(paths.DATA_DIR, "raw_data.db"))

    def test_entrypoint_wrappers_exist(self):
        for script in ENTRYPOINTS:
            with self.subTest(entrypoint=script):
                self.assertTrue(
                    os.path.isfile(os.path.join(ROOT, script)),
                    "缺少兼容入口 %s" % script,
                )


class TestCompatEntrypointsAcrossCwd(unittest.TestCase):
    """兼容入口必须在仓库根与任意 cwd 下都能跑起来。"""

    def _check_help(self, script, cwd):
        proc = _run_help(script, cwd)
        if proc.returncode != 0:
            missing = _missing_third_party(proc.stderr)
            if missing:
                self.skipTest(
                    "%s --help 需要第三方依赖 %r；本机未安装，"
                    "按 CI 无依赖环境显式 skip（非通过）" % (script, missing)
                )
        self.assertEqual(
            proc.returncode, 0,
            "%s --help 返回 %d（cwd=%s）\nstdout:\n%s\nstderr:\n%s"
            % (script, proc.returncode, cwd, proc.stdout, proc.stderr),
        )
        self.assertNotIn(
            "Traceback", proc.stderr,
            "%s --help 的 stderr 含 Traceback（cwd=%s）:\n%s" % (script, cwd, proc.stderr),
        )
        self.assertIn(
            "usage", proc.stdout.lower(),
            "%s --help 未打印用法（cwd=%s）:\n%s" % (script, cwd, proc.stdout),
        )

    def test_help_from_repository_root(self):
        for script in ENTRYPOINTS:
            with self.subTest(entrypoint=script, cwd="repo-root"):
                self._check_help(script, ROOT)

    def test_help_from_temporary_cwd(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertNotEqual(os.path.abspath(tmp), ROOT)
            for script in ENTRYPOINTS:
                with self.subTest(entrypoint=script, cwd="temp-dir"):
                    self._check_help(script, tmp)


if __name__ == "__main__":
    unittest.main(verbosity=2)

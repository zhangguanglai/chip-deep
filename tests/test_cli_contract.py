"""CLI `--help` 契约测试（TASK-0002）。

锁定四个兼容入口的 `--help` 契约：

    python <entry> --help  ->  退出码 0，且帮助文本非空（argparse 输出到 stdout）。

设计原则
--------
- 仅用**标准库**（subprocess / sys / os / re / unittest），不依赖任何第三方库，
  因此测试本身在无数据、无凭据的 CI 环境也能运行。
- 全依赖环境下：4 个入口全部真实断言退出码 0。
- 无依赖环境下：`capacity_check.py`、`verify_data_quality.py` 仅用标准库，照常断言；
  `run_daily.py`、`backtest_guard.py` 因在 import 阶段需要 `numpy` / `toml` 等运行时
  第三方依赖而无法启动，此时**明确 skip 该入口**并记录缺失模块 —— 与
  `tests/test_static.py::TestCoreModulesImportable` 缺 tushare 即 skip 的既有约定一致，
  避免"0 断言假绿"，也避免"缺依赖假红"。

关键区分：仅当缺失的是**第三方外部模块**（环境缺依赖）才 skip；
若缺失的是 `chipdeep.*` 内部模块，则说明项目自身 import 坏了，属于真实缺陷，必须 FAIL。

运行
----
    python tests/test_cli_contract.py -v
"""
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_MISSING_MODULE = re.compile(r"ModuleNotFoundError: No module named '([^']+)'")


def _missing_modules(stderr):
    """从 stderr 提取所有 ModuleNotFoundError 的模块名；无则返回空列表。"""
    return _MISSING_MODULE.findall(stderr)


def _is_external_dep(module_name):
    """第三方外部依赖返回 True；chipdeep 内部模块返回 False（内部缺失 = 真实缺陷）。"""
    return module_name != "chipdeep" and not module_name.startswith("chipdeep.")


def _assert_help_contract(testcase, entry):
    """对单个入口执行 `--help` 并断言退出码 0 且帮助文本非空。"""
    script = os.path.join(ROOT, entry)
    proc = subprocess.run(
        [sys.executable, script, "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )

    missing = _missing_modules(proc.stderr)
    if proc.returncode != 0 and missing and all(_is_external_dep(m) for m in missing):
        testcase.skipTest(
            "缺少第三方运行时依赖 %s（import 阶段无法启动 %s）；"
            "在安装 requirements.txt 的环境中该入口应退出码 0"
            % (sorted(set(missing)), entry)
        )

    testcase.assertEqual(
        proc.returncode,
        0,
        "%s --help 退出码应为 0。stdout=%r stderr=%r"
        % (entry, proc.stdout, proc.stderr),
    )
    combined = (proc.stdout + proc.stderr).strip()
    testcase.assertTrue(combined, "%s --help 输出不应为空" % entry)
    testcase.assertTrue(proc.stdout.strip(), "%s --help 的帮助文本应输出到 stdout" % entry)


class CliHelpContractTest(unittest.TestCase):
    """四个 CLI 兼容入口的 `--help` 契约。"""

    def test_run_daily_help(self):
        _assert_help_contract(self, "run_daily.py")

    def test_backtest_guard_help(self):
        _assert_help_contract(self, "backtest_guard.py")

    def test_capacity_check_help(self):
        _assert_help_contract(self, "capacity_check.py")

    def test_verify_data_quality_help(self):
        _assert_help_contract(self, "verify_data_quality.py")


if __name__ == "__main__":
    unittest.main(verbosity=2)

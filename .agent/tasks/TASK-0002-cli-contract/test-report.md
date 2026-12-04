# TASK-0002 测试报告

- **分支**：`ai/task-0002-cli-contract`
- **基线**：`4dd5920`；**代码/记录提交**：见 `result.md`
- **环境**：Linux、Python 3.11.2、ruff 0.17.6（本机无 `numpy`/`toml`/`tushare`/`pandas`）
- **结论**：AC-1..AC-3 全部通过；AC-4/AC-5 范围与提交约束满足。

## 一、验收命令与结果

| AC | 命令 | 结果 |
|:--|:--|:--|
| AC-1 | `python tests/test_cli_contract.py -v`（无依赖） | `Ran 4 tests ... OK (skipped=2)` |
| AC-1 | `python tests/test_cli_contract.py -v`（装 numpy+toml） | `Ran 4 tests ... OK`（4 项全过） |
| AC-2 | `python tests/test_static.py -v` | `Ran 13 tests ... OK (skipped=1)` |
| AC-3 | `python -m ruff check . --no-cache` | `All checks passed!` |
| AC-3 | `python -m ruff check . --select F821 --no-cache` | `All checks passed!` |

### AC-1 明细（无依赖环境）

```
test_backtest_guard_help    ... skipped "缺少第三方运行时依赖 ['numpy']..."
test_capacity_check_help    ... ok
test_run_daily_help         ... skipped "缺少第三方运行时依赖 ['numpy']..."
test_verify_data_quality_help ... ok
----------------------------------------------------------------------
Ran 4 tests in 0.207s
OK (skipped=2)
```

- `capacity_check.py`、`verify_data_quality.py` 仅用标准库，真实断言退出码 0 + 帮助文本非空。
- `run_daily.py`、`backtest_guard.py` 在 import 阶段需要 `numpy`（`run_daily` 还需要 `toml`），
  本机未安装 → 对这两个入口**显式 skip** 并记录缺失模块，符合仓库既有约定
  （`test_static.py` 缺 tushare 即 skip）。这不是“0 断言假绿”：stdlib 的两个入口仍真实执行。

### AC-1 明细（补装 numpy+toml 后）

把 `numpy`、`toml` 装入本地 scratch 目录并加入 `PYTHONPATH` 后复跑：

```
test_backtest_guard_help    ... ok
test_capacity_check_help    ... ok
test_run_daily_help         ... ok
test_verify_data_quality_help ... ok
----------------------------------------------------------------------
Ran 4 tests in 0.576s
OK
```

四个入口的 `--help` 均退出码 0 且帮助文本非空，契约在全依赖环境下被完整验证。

## 二、全量测试回归（8 个既有测试文件 + 新测试）

本任务**只新增文件**，不改任何生产代码与既有测试；下述非绿项均为本机缺第三方依赖导致的
**预先存在**现象，与本次改动无关。

| 文件 | 无依赖环境 | 装 numpy+toml |
|:--|:--|:--|
| `test_guards.py` | OK（21） | 1 failure（子进程 `PYTHONPATH=ROOT` 覆盖，丢 numpy） |
| `test_data_safety.py` | 1 error（缺 `toml`） | OK（13） |
| `test_static.py` | OK（13, 1 skip） | OK（13, 1 skip） |
| `test_star_rules.py` | OK（20 skip） | OK（20） |
| `test_contract.py` | OK（8, 2 skip） | OK（8, 2 skip） |
| `test_golden.py` | OK（3, 2 skip） | OK（3, 2 skip） |
| `test_struct_direction.py` | OK（9, 7 skip） | OK（9） |
| `test_intraday_static.py` | OK（9） | OK（9） |
| `test_cli_contract.py`（新） | OK（4, 2 skip） | OK（4） |

说明：

- `test_data_safety.py::test_coverage_cliff_is_caught` 在无依赖时因 `import toml` 失败而 ERROR；
  这是 `chipdeep/config/tech.py` 的既有运行时依赖，与本任务无关（本任务不改 `chipdeep/`）。
- `test_guards.py::test_import_has_no_side_effects` 用 `env["PYTHONPATH"] = ROOT` 覆盖了
  `PYTHONPATH`，导致子进程找不到装在 scratch 目录的 `numpy` 而 FAIL；在正常
  `pip install -r requirements.txt`（装进 site-packages）环境下不会发生。此为既有测试的
  环境假设，与本任务无关。

## 三、验证限制

- 本机只有 Python 3.11（仓库声明 `>=3.12`），且无 `tushare`/`pandas`/真实 DB/token；
  `--help` 不触碰数据与网络，因此不影响本契约测试的结论。
- GitHub 远端未配置，不 push；本地 `ruff`、`test_cli_contract.py`、`test_static.py` 已全部执行。

## 四、证据

- 新增测试：`tests/test_cli_contract.py`
- 任务产物：本目录 `spec.md` / `acceptance.md` / `test-report.md` / `result.md`
- 未改生产代码、未改 `base_stars()`、未碰 `data/`、未提交 `.env`/`*.db`。

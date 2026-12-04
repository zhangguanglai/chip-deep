# TASK-0002 结果

## 一、结论

为 `chip-deep` 的四个 CLI 兼容入口补上 `--help` 契约测试并归档证据，全程**只新增文件、
不改生产代码、不 push**。

- **代码提交**：`390560c`；**记录/最终 HEAD**：见 `git rev-parse HEAD`（`ai/task-0002-cli-contract`，基于 `4dd5920`）
- **变更规模**：新增 1 个测试文件（4 项测试）+ 4 个任务证据文档；生产代码 0 行改动。
- **未做**：未 push、未合并、未发布、未改数据、未改 `base_stars()`、未新增因子/字段。

## 二、改了什么

- `tests/test_cli_contract.py`（新增）：仅用标准库 `subprocess`，对 `run_daily.py`、
  `backtest_guard.py`、`capacity_check.py`、`verify_data_quality.py` 分别执行 `--help`，
  断言退出码 0 且帮助文本非空。缺第三方运行时依赖（`numpy`/`toml` 等）时对**单个入口**显式
  skip 并记录缺失模块；缺失 `chipdeep.*` 内部模块视为真实缺陷 FAIL。
- `.agent/tasks/TASK-0002-cli-contract/`（新增）：`spec.md`、`acceptance.md`、
  `test-report.md`、`result.md`。

## 三、验证

- `python tests/test_cli_contract.py -v`（无依赖）→ `Ran 4 tests ... OK (skipped=2)`；
  补装 numpy+toml 后复跑 → `Ran 4 tests ... OK`（4 项全过，退出码 0）。
- `python tests/test_static.py -v` → `Ran 13 tests ... OK (skipped=1)`。
- `python -m ruff check . --no-cache` / `--select F821` → `All checks passed!`。
- 全量 8 个既有测试文件：无依赖下 `test_data_safety` 有 1 个因缺 `toml` 的既有 ERROR；
  与本次改动无关（本任务不改 `chipdeep/`）。详见 `test-report.md`。

## 四、行为变化与风险

- **无生产行为变化**：本任务只新增测试与文档，`--help` 契约在代码里本就成立，现被测试固化。
- **剩余风险**：本机无 `tushare`/真实 DB/token，未跑 `--help` 之外的运行时路径；契约测试本身
  不依赖数据/网络，结论不因此打折。

## 五、下一步

1. 人类 G6：review 本任务提交，确认范围与验收后合并到 `main`。
2. 后续任务（backlog TASK-0002 原“清理静默异常”等）不在此分支进行。

## 六、回滚

- `git revert <记录提交>`（或合并前直接丢弃 `ai/task-0002-cli-contract` 分支）。
- 纯新增，无数据迁移、无部署依赖。

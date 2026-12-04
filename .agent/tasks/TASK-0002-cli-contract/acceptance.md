# TASK-0002 验收标准

> 每条 AC 必须有命令与证据；无命令的验收视为未验收。
> 环境：仓库根 `shared/chip-deep`，分支 `ai/task-0002-cli-contract`，基线 HEAD `4dd5920`。

## AC-1 四个入口的 --help 契约测试

```bash
python tests/test_cli_contract.py -v
```

预期：

- 全依赖环境下 4 项全过：`run_daily.py`、`backtest_guard.py`、`capacity_check.py`、
  `verify_data_quality.py` 的 `--help` 均退出码 0 且帮助文本非空。
- 无依赖环境下：`capacity_check.py`、`verify_data_quality.py`（仅标准库）照常断言通过；
  `run_daily.py`、`backtest_guard.py`（import 阶段需要 `numpy`/`toml`）显式 skip 并记录
  缺失模块；退出码仍为 0（`OK`），不允许“0 断言假绿”，也不允许“缺依赖假红”。

## AC-2 静态测试回归

```bash
python tests/test_static.py -v
```

预期：`Ran 13 tests ... OK`；仅 `test_core_modules_import` 因缺 tushare 预期 skip。

## AC-3 全量 lint 通过

```bash
python -m ruff check . --no-cache
python -m ruff check . --select F821 --no-cache
```

预期：`All checks passed!`，退出码 0。

## AC-4 范围与冻结约束

```bash
git diff --name-only HEAD~1..HEAD    # 或 git status --short
git diff --name-only main..HEAD
```

预期：

- 仅新增 `tests/test_cli_contract.py` 与 `.agent/tasks/TASK-0002-cli-contract/**`；
- 不出现 `chipdeep/` 生产代码改动、`data/`、`.env`、`*.db`；
- 不出现 `base_stars` 或任何信号/星级规则改动。

## AC-5 提交与不 push

```bash
git log --oneline -2
git status --porcelain
```

预期：

- 分支 `ai/task-0002-cli-contract` 上存在本任务提交（代码 + 记录）；
- `git status` 干净（无未提交的 CRLF/权限差异混入本次提交）；
- 未 push（`remote` 保持指向本地源，无远端写入）。

## 证据归档

- `test-report.md`：AC-1..AC-3 的命令、退出码、关键输出、结论；
- `result.md`：变更摘要、提交 hash、验证结果、风险、回滚。

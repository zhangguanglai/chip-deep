# TASK-0002 · 四个 CLI 入口的 --help 契约测试

- **状态**：submitted（代码提交与记录提交见 `result.md`，待人类 G6 合并）
- **分支**：`ai/task-0002-cli-contract`
- **负责人**：python-dev
- **依赖**：无
- **风险等级**：低（纯新增测试与证据，不改生产代码）

## 背景

仓库根有四个**兼容入口**，都是薄 wrapper，转发到 `chipdeep/apps` 或 `chipdeep/tools`
里的真实实现：

| 入口 | 转发目标 |
|:--|:--|
| `run_daily.py` | `chipdeep.apps.run_daily` |
| `backtest_guard.py` | `chipdeep.tools.backtest_guard` |
| `capacity_check.py` | `chipdeep.tools.capacity_check` |
| `verify_data_quality.py` | `chipdeep.tools.verify_data_quality` |

四个实现都用 `argparse.ArgumentParser`，`--help` 是 argparse 内建动作：打印帮助文本到
stdout 并 `SystemExit(0)`，不会触碰数据库或网络。但此前**没有任何测试**锁定这一契约，
一旦某个入口被改成自定义参数解析、或把重量级 import 前置导致 `--help` 也失败，CI 不会报警。

## 目标

- 新增 `tests/test_cli_contract.py`，仅用标准库 `subprocess` 对四个入口分别执行 `--help`，
  断言**退出码 0** 且**帮助文本非空**。
- 补齐 `.agent/tasks/TASK-0002-cli-contract/` 证据目录。
- 证明 `python tests/test_cli_contract.py -v` 与 `python tests/test_static.py -v` 均通过。

## 范围

只新增（不修改任何现有文件）：

- `tests/test_cli_contract.py`
- `.agent/tasks/TASK-0002-cli-contract/spec.md`
- `.agent/tasks/TASK-0002-cli-contract/acceptance.md`
- `.agent/tasks/TASK-0002-cli-contract/test-report.md`
- `.agent/tasks/TASK-0002-cli-contract/result.md`

## 非目标

- 不改 `chipdeep/` 生产代码，不修任何 CLI 的 import 顺序或参数解析。
- 不改 `base_stars()` 或任何星级/信号规则。
- 不碰 `data/`、`.env`、`*.db`，不读真实数据库、不发网络请求。
- 不 push、不合并、不打 tag、不触发 `cd.yml`。
- 不做无关重构或格式化。

## 约束

- 测试仅用标准库（`subprocess` / `sys` / `os` / `re` / `unittest`），不引入新第三方依赖。
- 缺第三方运行时依赖时，按仓库既有约定（`tests/test_static.py::TestCoreModulesImportable`
  缺 tushare 即 skip）对**单个入口**显式 skip 并记录缺失模块；缺失 `chipdeep.*` 内部模块
  视为真实缺陷，必须 FAIL。
- `python -m ruff check . --no-cache` 通过（含 F821）。
- 只 `git add` 本次新增文件，不提交仓库里已有的 CRLF/权限差异，不 push。

## 影响面

| 对象 | 影响 |
|:--|:--|
| 生产代码 | 无 |
| 测试 | 新增 1 个测试文件（4 项测试） |
| 运行时 | 无；`--help` 本就应退出码 0，本任务只把它固化成契约 |
| 数据/信号 | 无 |

## 风险与回滚

- 风险：极低。测试本身不写库、不联网，失败只可能是环境缺依赖（已按约定 skip）或 CLI
  契约被破坏（这正是本测试要抓的回归）。
- 回滚：`git revert <记录提交>`（或合并前直接丢弃分支）。

# TASK-0003 测试报告（G4 证据）

> 说明：本文件由实现者（python-dev）在提交前自测生成，作为独立 verifier 复核的输入。
> 所有命令均在仓库根 `chip-deep/` 执行；返回码为 shell `$?`。

## 环境

| 项 | 值 |
|:--|:--|
| OS | Linux（仓库从 `D:\MyWorkspace\chip-deep` 镜像到本地） |
| Python（基线环境） | 3.11.2（`/opt/venv/agentteams/bin/python`），无 numpy/toml/tushare |
| Python（隔离验证环境） | 临时 venv `--system-site-packages` + `numpy 2.4.6`、`toml`、`ruff 0.17.6` |
| 分支 | `ai/task-0003-path-authority` |
| 仓库要求 | `pyproject.toml` 声明 `requires-python = ">=3.12"`；本次改动仅用标准库语法，3.11/3.12 均兼容 |
| 依赖安装位置 | 仅任务 scratch（`../.scratch/venv`），**未**写入仓库、未改 `requirements.txt` |

> 本机基线环境没有 `numpy`/`toml`，因此 `run_daily.py --help`、`backtest_guard.py --help`
> 在基线环境会 `ModuleNotFoundError`。为真实执行 AC-8，使用隔离 venv 补齐依赖；
> 未安装依赖时测试按 AC-3 允许的方式**显式 skip 入口子用例**，路径断言仍全部执行。

## 1. 新增回归测试

### 1.1 有依赖环境（numpy + toml，入口子用例真实执行）

```bash
$VP tests/test_path_authority.py -v
```

```
Ran 7 tests in 1.704s

OK
```

- 测试方法数：7（AC-2 要求 ≥6）
- 覆盖：`ROOT` 是仓库根；三个 DB 常量位于 `DATA_DIR` 且文件名正确；
  `pool_db('tech')==TECH_DB`、`pool_db('medical')==MEDICAL_DB`；既有语义不变；
  4 个入口 × 2 个 cwd 的 `--help`。
- 返回码：0

### 1.2 无依赖基线环境（只 skip 入口子用例）

```bash
$ python tests/test_path_authority.py -v
```

```
Ran 7 tests in 0.789s

OK (skipped=4)
  ... (entrypoint='run_daily.py', cwd='repo-root') ... skipped "run_daily.py --help 需要第三方依赖 'numpy'；本机未安装，按 CI 无依赖环境显式 skip（非通过）"
  ... (entrypoint='backtest_guard.py', cwd='repo-root') ... skipped "backtest_guard.py --help 需要第三方依赖 'numpy'；本机未安装，按 CI 无依赖环境显式 skip（非通过）"
  ... (entrypoint='run_daily.py', cwd='temp-dir') ... skipped ...
  ... (entrypoint='backtest_guard.py', cwd='temp-dir') ... skipped ...
```

- 返回码：0；路径常量 5 个方法全部 ok，**未 skip**（满足 AC-3）。
- `capacity_check.py` / `verify_data_quality.py` 无需第三方依赖，两个 cwd 均真实执行并通过。

## 2. AC-8：4 个兼容入口 `--help`（仓库根 + 临时 cwd）

### 2.1 仓库根 cwd

| 命令 | 返回码 | stderr 含 `Traceback` | stdout 含 `usage` |
|:--|:--|:--|:--|
| `python run_daily.py --help` | 0 | 否 | 是 |
| `python backtest_guard.py --help` | 0 | 否 | 是 |
| `python capacity_check.py --help` | 0 | 否 | 是 |
| `python verify_data_quality.py --help` | 0 | 否 | 是 |

### 2.2 临时 cwd（`PYTHONPATH=<repo>`）

```bash
TMPD=$(mktemp -d); cd "$TMPD"
PYTHONPATH=<repo> python <repo>/run_daily.py --help
```

| 入口 | 返回码 | stderr 含 `Traceback` | stdout 含 `usage` |
|:--|:--|:--|:--|
| `run_daily.py` | 0 | 否 | 是 |
| `backtest_guard.py` | 0 | 否 | 是 |
| `capacity_check.py` | 0 | 否 | 是 |
| `verify_data_quality.py` | 0 | 否 | 是 |

### 2.3 基线复现（改动前失败）

```bash
$ python run_daily.py --help      # 基线环境，无 numpy
rc=1
ModuleNotFoundError: No module named 'numpy'
$ python backtest_guard.py --help # 基线环境，无 numpy
rc=1
ModuleNotFoundError: No module named 'numpy'
```

说明动态入口检查此前确实缺失（`test_guards.py` 只是静态 AST 规则）。

## 3. 门禁与回归

### 3.1 ruff

```bash
$VP -m ruff check . --no-cache
All checks passed!
ruff_rc=0
```

### 3.2 9 个测试文件（隔离环境，有依赖）

| 测试文件 | 返回码 | 汇总 |
|:--|:--|:--|
| `tests/test_guards.py` | 0 | Ran 21 tests — OK |
| `tests/test_data_safety.py` | 0 | Ran 13 tests — OK |
| `tests/test_static.py` | 0 | Ran 13 tests — OK (skipped=1) |
| `tests/test_star_rules.py` | 0 | Ran 20 tests — OK |
| `tests/test_contract.py` | 0 | Ran 8 tests — OK (skipped=2) |
| `tests/test_golden.py` | 0 | Ran 3 tests — OK (skipped=2) |
| `tests/test_struct_direction.py` | 0 | Ran 9 tests — OK |
| `tests/test_intraday_static.py` | 0 | Ran 9 tests — OK |
| `tests/test_path_authority.py` | 0 | Ran 7 tests — OK |

- `tests/test_guards.py` **未修改**，21 项全绿；`MAX_ANNOTATED_SILENT` 仍为 9（AC-4）。
- `tests/test_static.py` 全绿（AC-5）。

### 3.3 基线环境（无 numpy/toml）的全量结果

| 测试文件 | 返回码 | 说明 |
|:--|:--|:--|
| `test_data_safety.py` | 1 | 仅 `test_coverage_cliff_is_caught` 因 `No module named 'toml'` 报错 |
| 其余 8 个文件 | 0 | 与新改动无关 |

**该失败是基线既有环境问题，非本任务引入**：在种子提交 `718c013` 的干净导出
（`git archive 718c013 | tar -x -C /tmp/chipdeep-baseline`）上复跑：

```
rc=1
ModuleNotFoundError: No module named 'toml'
Ran 13 tests in 0.582s
FAILED (errors=1)
```

## 4. AC 对照

| AC | 结论 | 证据 |
|:--|:--|:--|
| AC-1 | 通过 | `chipdeep/paths.py` 末尾 `TECH_DB = pool_db('tech')`、`MEDICAL_DB = pool_db('medical')` |
| AC-2 | 通过 | `tests/test_path_authority.py`，7 个测试方法，覆盖常量/等价/4 入口 × 2 cwd |
| AC-3 | 通过 | §1.1 全绿；§1.2 仅入口子用例显式 skip，路径断言未 skip |
| AC-4 | 通过 | `test_guards.py` Ran 21 — OK；未改该文件，`MAX_ANNOTATED_SILENT` 仍 9 |
| AC-5 | 通过 | `test_static.py` Ran 13 — OK (skipped=1) |
| AC-6 | 通过 | `ruff check . --no-cache` → All checks passed! |
| AC-7 | 通过 | `git diff --stat a802844..4b6fbc5` 仅 4 个允许文件（见 `result.md`） |
| AC-8 | 通过 | §2.1（仓库根 4 入口 rc=0） |
| AC-9 | 通过 | 本文件 + `result.md`；`result.md` 含 commit hash、命令、diff 摘要 |

## 5. 结论

路径 API 与跨 cwd 回归守卫已补齐，全部验收命令通过；唯一失败项
（`test_data_safety` 缺 `toml`）在种子提交上同样失败，属基线环境限制，
已如实记录，未通过删断言/放 skip 掩盖。

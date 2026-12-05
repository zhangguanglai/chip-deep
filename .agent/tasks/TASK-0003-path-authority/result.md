# TASK-0003 结果（result）

## 结论

路径权威 API 与兼容入口跨 cwd 回归守卫已实现，本地验收通过；提交在
`ai/task-0003-path-authority` 分支，**未 push、未合并、未打 tag**。

## 提交

| 项 | 值 |
|:--|:--|
| 分支 | `ai/task-0003-path-authority` |
| 实现提交 | `c765f96` — `feat(paths): add TECH_DB/MEDICAL_DB and cross-cwd regression test` |
| 平台评审提交 | rebase 前 `4b6fbc5` / `e913467`；rebase 后对应 `c765f96` / `fbf49f9` |
| 证据提交 | 本文件所在提交（backlog 状态 + `.agent/tasks/TASK-0003-path-authority/`） |
| 基线 | `a802844`（`origin/main` 合并点） |

## 变更摘要

`git diff --stat a802844..c765f96`：

```
 .../tasks/TASK-0003-path-authority/acceptance.md   |  21 +++
 .agent/tasks/TASK-0003-path-authority/spec.md      |  44 ++++++
 chipdeep/paths.py                                  |  13 +-
 tests/test_path_authority.py                       | 174 +++++++++++++++++++++
 4 files changed, 250 insertions(+), 2 deletions(-)
```

- `chipdeep/paths.py`：新增 `TECH_DB = pool_db('tech')`、`MEDICAL_DB = pool_db('medical')`；
  文档用法示例同步；`RAW_DB` / `DATA_DIR` / `CONFIG_TOML` / `pool_db()` 语义不变。
- `tests/test_path_authority.py`（新增）：7 个测试方法，锁定路径常量 + 4 个兼容入口
  在仓库根与临时 cwd（`PYTHONPATH=仓库根`）的 `--help`。
- `docs/agent-squad/backlog.md`：仅 TASK-0003 状态 `todo` → `submitted` 并补证据路径。
- `.agent/tasks/TASK-0003-path-authority/`：spec（种子）/acceptance（种子）/plan/progress/test-report/result。

## 验证

完整命令、返回码与关键输出见 `test-report.md`。要点：

| 命令 | 结果 |
|:--|:--|
| `ruff check . --no-cache` | All checks passed!（rc 0） |
| `tests/test_path_authority.py -v`（有依赖） | Ran 7 tests — OK |
| `tests/test_path_authority.py -v`（无依赖） | OK (skipped=4，仅入口子用例显式 skip) |
| `tests/test_guards.py -v` | Ran 21 — OK（文件未改，`MAX_ANNOTATED_SILENT` 仍 9） |
| `tests/test_static.py -v` | Ran 13 — OK (skipped=1) |
| 其余 6 个测试文件 + 新文件 | 全部 rc 0（详见 §3.2） |
| 4 入口 `--help`（仓库根） | 全部 rc 0，stderr 无 Traceback |
| 4 入口 `--help`（临时 cwd + PYTHONPATH） | 全部 rc 0，stderr 无 Traceback |

## 风险与说明

1. **基线环境缺 `toml`**：`tests/test_data_safety.py` 在无 `toml` 的环境下
   `test_coverage_cliff_is_caught` 报 `ModuleNotFoundError`。该失败在种子提交
   `718c013` 的干净导出上可复现，属环境缺依赖，非本任务引入；装有 `toml` 后 13 项全绿。
2. **无第三方依赖的 CI**：入口 `--help` 子用例会对缺失的 `numpy`/`toml` 等显式 skip，
   并在输出中写明原因；路径常量断言从不 skip。项目内部模块缺失不会被 skip 掩盖。
3. **未改 `data/`**：三个 DB 常量只是路径字符串，不创建、不读写数据库。
4. 未新增第三方依赖；`requirements.txt` 未改。

## 回滚

```bash
git revert c765f96   # 代码 + 测试
# 证据提交可单独 revert（不影响运行时代码）
```

两个新常量当前无调用方，回滚不改变任何既有代码路径。

## 待人类（G6/G7）

- 人类评审并合并到 `main`（G6）；Agent 不执行合并、不 push、不发布（G7）。

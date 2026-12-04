# TASK-0001 测试报告

- **分支**：`ai/task-0001-fix-f821`
- **代码提交**：`54d1813`；**记录提交/最终 HEAD**：`6d99ff8`（基线 `main` = `10ae783`）
- **环境**：Windows 10、Python 3.12.1、ruff 0.17.6
- **结论**：AC-1..AC-8 全部 PASS；仓库侧闭环可交付人类 G6。

## 一、验收命令与结果

| AC | 命令 | 结果 |
|:--|:--|:--|
| AC-1 | `python -m ruff check . --select F821 --no-cache` | `All checks passed!`，0 error |
| AC-2 | `python -m ruff check . --no-cache` | `All checks passed!`，`select` 含 F821 |
| AC-3 | `python tests/test_struct_direction.py -v` | 9 项 OK（7 运行时 + 2 源码守卫） |
| AC-4 | `python tests/test_intraday_static.py -v` | 9 项 OK（4 AST + 5 融合标签） |
| AC-5 | `python -c "import chipdeep.apps.intraday"` | `import intraday OK` |
| AC-6 | 8 个测试文件全量 | **93 项 OK**，4 项预期 skip |
| AC-7 | `git diff --name-only main..HEAD` | 仅代码/测试/文档/模板；无 `data/`、`.env`、`*.db`；`base_stars` 未改 |
| AC-8 | YAML `safe_load_all` | 7 docs：5 Worker + 1 Team + 1 Human；Team 5 成员、1 leader |

AC-6 明细：

```
guards 21 / data_safety 13 / static 13 / star_rules 20
contract 6（2 skip）/ golden 2（2 skip）
struct_direction 9 / intraday_static 9
合计 93，OK（skipped=4）
```

skip 原因是本机无 `TUSHARE_TOKEN` / `data/*.db`，与本次改动无关。

## 二、CI 无依赖场景复核

CI tests job 现安装最小依赖 `numpy`，同时新增测试本身带无依赖兜底。用 `python -S` 模拟干净环境：

| 文件 | 结果 |
|:--|:--|
| `tests/test_struct_direction.py` | 2 项源码守卫执行并通过；7 项运行时用例因缺 numpy/tushare skip |
| `tests/test_intraday_static.py` | 9 项全部执行并通过（纯函数模块不依赖 tushare） |

因此 CI 不会再出现“0 tests 也绿”的假通过；`numpy` 安装后 star_rules/contract 也会真实执行。

## 三、行为变化说明（review B1）

`intraday.py` 原内联 `fused_signal` 块在 `_cg` 处抛 `NameError`，被外层宽 `except` 吞掉，基线实际上从不写入该字段。本次删除死代码后，该标签**首次真正生效**。

- 判定规则未改：抽到 `chipdeep/primitives/intraday_signal.py` 的 `intraday_fused_signal()`，逐行保留原分支；
- 5 个纯函数用例锁定：冰点洗盘优先、强共振、仅波段看多、全信号看空、观望；
- `spec.md` / `plan.md` 已明确这是“有意的行为修复”，不再写“行为不变”。

## 四、验证限制

- 本机无行情库与 token，未实际跑 `analyze_intraday()` 的完整盘中路径，也未跑 golden 端到端；纯函数与静态层已覆盖规则，但**合并前建议人类在有数据环境补一次盘中输出**。
- GitHub Actions 未实际触发：远端仓库当前 404，无法 push；本地等价命令已全部执行。
- `compileall` 通过；生成的 `__pycache__` 已被 `.gitignore` 忽略。

## 五、证据

- 代码 + 记录 diff：`git diff main..6d99ff8`
- 任务产物：本目录 `spec.md` / `acceptance.md` / `plan.md` / `progress/` / `review.md` / `result.md`
- 未改数据、未改 `base_stars()`、未提交 `.env` / `*.db`。

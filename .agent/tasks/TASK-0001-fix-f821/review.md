# TASK-0001 评审记录

## 一、独立评审（初审）

- **结论**：REQUEST_CHANGES（4 项阻断、9 项建议）
- **对象**：工作区 diff（当时分支 0 提交，`main...HEAD` 为空）
- **阻断项**：
  - B1 `fused_signal` 从“永不写入”变为“首次写入”，spec 却写“行为不变”；
  - B2 CI tests job 不装依赖，新增 struct 测试 7 项全 skip，步骤仍绿；
  - B3 0 提交、缺 `test-report.md` / `review.md` / `result.md`，AC-7 平凡通过；
  - B4 README 测试明细与总数矛盾（86 vs 75，contract 8 / golden 3 过期）。

## 二、修复与关闭

| 项 | 修复 | 证据 |
|:--|:--|:--|
| B1 | 抽出 `chipdeep/primitives/intraday_signal.py`，规则逐行保留；spec/plan 承认“修复后首次生效”；新增 5 个纯函数用例 | `tests/test_intraday_static.py` 9 项；`spec.md` 非目标/影响面 |
| B2 | CI 安装 `numpy`；`test_struct_direction.py` 增 2 个无依赖 AST 守卫；`test_intraday_static.py` 的纯函数测试无需 tushare | `python -S` 下 2 + 9 项真实执行；CI `ci.yml` |
| B3 | 代码提交 `54d1813`；补齐本文件、`test-report.md`、`result.md`；AC-7 改为 `main..HEAD` | `git diff --name-only main..HEAD` |
| B4 | README 统一为 93 项：guards21/data13/static13/star20/contract6/golden2/struct9/intraday9 | `README.md:94,172` |

## 三、建议项处理

- **P1 收窄 skip**：`test_struct_direction` 只捕获 `ModuleNotFoundError` 且仅放过 `numpy/tushare/pandas`；core 自身导入错误会直接失败。
- **P1 struct drift**：新增 AST 用例，校验 `STRUCT_DIRECTION` 键集合与 `analyze()` 中 8 个 `struct` 字面量一致。
- **P1 状态词表**：`docs/agent-squad/README.md` 统一为 `todo → in_progress → submitted → verified → done`；`backlog` 的 TASK-0001 改为 `verified`。
- **P2 `__all__`**：`STRUCT_DIRECTION` 已加入 `core.__all__`，与导出的 `get_struct_direction` 配套。
- **P3 范围超限**：本次作为“首个闭环样例”一次性引入小队资产（21 文件 / 1524 行，其中代码约 60 行，其余为文档/模板/任务记录），已在 `result.md` 说明例外；后续任务恢复 ≤3 模块 / ≤400 行约束。

## 四、未关闭/后续项

- `intraday.py` 外层 `except Exception: pass` 仍在；它正是 `_cg` 潜伏至今的原因，列入 TASK-0002。
- 本机无数据/token，未跑 `analyze_intraday()` 完整路径与 golden；合并前由人类在有数据环境补一次。
- GitHub Actions 未实际触发（远端 404），本地等价命令已通过。

## 五、复评

- **对象**：`6d99ff8`（`54d1813` 代码 + 记录提交）。
- **结论**：**APPROVE**（代码与测试无剩余阻断项）。
- **B1–B4 复核**：
  - B1：`intraday_signal.py` 与原内联规则逐分支一致；reviewer 用 2 万组随机输入对比新旧实现，结果全同；5 个纯函数用例通过。
  - B2：CI 已装 `numpy`；模拟“只有 numpy、屏蔽 tushare/pandas”环境，`test_struct_direction` 9 项全部真实执行；`python -S` 下仍有 2 项 AST + 9 项 intraday 执行。
  - B3：`54d1813` 已提交；`6d99ff8` 补齐 `test-report.md` / `review.md` / `result.md`；AC-7 改为 `main..HEAD`；`spec`、`backlog` 标为 `verified`。
  - B4：README 93 项与实测一致（21/13/13/20/6/2/9/9）。
- **复评实测**：ruff 0；8 文件 93 项 0 failed；YAML 7 docs；`git status` 干净；未触碰 `data/`、`.env`、`base_stars()`。
- **平台侧**：部署不在本任务范围；本机无 Docker/模型网关，未启动 AgentTeams。

# TASK-0001 结果

## 一、结论

仓库侧闭环已完成：问题定位 → 修复 → 回归测试 → 独立验证/评审 → 修复阻断 → 提交（未 push）。
人类 G6 合并后即可作为 `chip-deep` Agent 小队的首个基线样例。

- **代码提交**：`54d1813`；**记录/最终 HEAD**：`6d99ff8`（`ai/task-0001-fix-f821`，基于 `main` `10ae783`）
- **变更规模**：21 文件 / 1524 行；其中生产代码约 60 行，其余为测试、AGENTS、小队文档、YAML、模板与任务记录。
- **未做**：未 push、未合并、未发布、未改数据、未改 `base_stars()`、未新增因子。

## 二、改了什么

### 代码

- `chipdeep/engine/core.py`：新增唯一权威 `STRUCT_DIRECTION`（8 类结构）；`get_struct_direction()` 查表并保留 `stars<=3` 的 up→none 降级；常量加入 `__all__`。
- `chipdeep/apps/intraday.py`：删除 `from core import pro`，改为 `get_provider()` 函数内惰性构造；删除 `_cg` 死代码；`fused_signal` 改调纯函数。
- `chipdeep/primitives/intraday_signal.py`（新增）：承载原内联 `fused_signal` 规则，无第三方依赖。
- `pyproject.toml` / `.github/workflows/ci.yml`：F821 纳入 ruff；CI 安装最小 `numpy`，新增两个测试步骤。
- 测试：`test_struct_direction.py` 9 项（含 2 项 AST 守卫）；`test_intraday_static.py` 9 项（4 AST + 5 纯函数）；全量 93 项。

### 工程化资产

- `AGENTS.md`：项目硬约束、G0–G7、任务目录、分支/提交、DoD、角色边界。
- `docs/agent-squad/README.md`：三者分工、架构、5 角色、流程、指标、路线图。
- `docs/agent-squad/runbook.md`：安装、模型/网关、GitHub/MCP、技能、apply、冒烟、故障、回滚。
- `docs/agent-squad/backlog.md`：TASK-0001..0006。
- `docs/agent-squad/agentteams-dsh-chipdeep.yaml`：5 个 DSH Worker + Team + L2 Human。
- `.github/ISSUE_TEMPLATE/agent-task.yml`、`.github/pull_request_template.md`。

## 三、验证

- `ruff check . --no-cache` → 0 error；F821 清零。
- 8 个测试文件 → 93 项 OK，4 项预期 skip。
- `import chipdeep.apps.intraday` → OK；`compileall` → 0。
- YAML → 7 docs，5 Worker + Team + Human，Team 5 成员 / 1 leader。
- 无依赖模拟（`python -S`）：struct 2 项、intraday 9 项真实执行，不再“0 tests 假绿”。

## 四、行为变化与风险

- **有意行为变化**：`fused_signal` 修复前被 `NameError` 吞掉、从不写入；修复后首次生效，规则本身未改。5 个纯函数用例已锁定。
- **剩余风险**：本机无行情库/token，未跑完整盘中路径与 golden；合并前建议人类在有数据环境补跑。
- **范围例外**：首个闭环样例一次性引入小队资产，超过“单任务 ≤3 模块/≤400 行”的常规约束；后续任务恢复该约束。
- **平台侧未验证**：AgentTeams/DSH 未实际安装；GitHub 远端 404，无法 push/开 PR。需可访问仓库、Docker、模型网关后再 apply YAML。

## 五、下一步

1. 人类 G6：review `54d1813`，在有数据环境补跑 `analyze_intraday()` 与 golden，合并到 main。
2. 平台侧：准备 Linux/Docker 主机、模型网关、Matrix、GitHub 凭据；上传 `chipdeep-*` skills；按 Runbook apply YAML。
3. TASK-0002：清理 `intraday.py` 的宽 `except`，把静默降级改为日志/窄捕获。
4. TASK-0003..0006：路径权威、数据质量离线检查、部署脚本、文档一致性。

## 六、回滚

- 代码：`git revert 54d1813`（或合并前直接丢弃分支）。
- CI 紧急回退：移除 `pyproject.toml` 的 `"F821"` 并回退 `ci.yml` 注释/步骤，不涉及数据迁移。

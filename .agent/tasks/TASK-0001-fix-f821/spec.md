# TASK-0001 · 修复 F821 与盘中模块未定义名

- **状态**：verified（代码 `54d1813` + 记录 `6d99ff8`，待人类 G6 合并）
- **分支**：`ai/task-0001-fix-f821`
- **负责人**：python-dev（模拟）
- **依赖**：无
- **风险等级**：低

## 背景

`ruff --select F821` 暴露两处未定义名，而 `pyproject.toml` 明确把 F821 排除在门禁外：

1. `chipdeep/engine/core.py:933` 引用从未定义的 `STRUCT_DIRECTION`；
2. `chipdeep/apps/intraday.py:216` 调用从未定义的 `_cg()`，且返回值 `_g/_gn` 从未使用。

另外，`intraday.py:7` 从 `core` 导入 `pro`，但 core 自 v2.0 起已移除模块级 `pro`；
真实导入会 `ImportError`，而现有测试不导入 intraday，所以 CI 一直没发现。

## 目标

- 让 F821 真正清零并纳入 CI 门禁；
- 修复 `intraday` 的 provider 获取方式，恢复可导入/可调用；
- 为 8 类 `struct` 建立唯一方向映射，锁定弱信号降级语义；
- 用回归测试防止两类问题再次出现。

## 范围

允许修改：

- `chipdeep/engine/core.py`
- `chipdeep/apps/intraday.py`
- `chipdeep/primitives/intraday_signal.py`（新增，纯函数）
- `pyproject.toml`
- `.github/workflows/ci.yml`
- `README.md`（仅测试数/入口）
- `architecture.md`（仅追加“测试数已更新”备注）
- `docs/devops/software_engineering_plan.md`（仅追加 TASK-0001 基线备注）
- `tests/test_struct_direction.py`（新增）
- `tests/test_intraday_static.py`（新增）
- `docs/agent-squad/**`、`AGENTS.md`、`.agent/tasks/TASK-0001-fix-f821/**`
- `.github/ISSUE_TEMPLATE/agent-task.yml`、`.github/pull_request_template.md`

## 非目标

- 不改 `base_stars()` 或任何星级规则；
- 不改 `data/`、不重建标签、不下载行情；
- 不改变 `fused_signal` 的判定规则；但修复后该标签**首次真正写入**（此前被 NameError 吞掉），属有意的行为修复，需在测试与报告中说明；
- 不接入真实 Tushare/GitHub，不部署 AgentTeams；
- 不做无关格式化/大规模重构。

## 约束

- Python >=3.12；`ruff check .` 全绿；
- 8 个测试文件全绿（允许 contract/golden 按预期 skip）；
- 不引入新第三方依赖；
- 不回退冻结声明，不新增因子/字段/结论。

## 影响面

| 模块 | 影响 |
|:--|:--|
| `engine/core.py` | 新增模块级映射；`get_struct_direction` 不再 NameError；不影响 `analyze()` |
| `apps/intraday.py` | 导入不再依赖 core.pro；调用时惰性取 provider；删除死代码 |
| 测试/CI | 新增 18 项测试；F821 纳入 lint；CI 装最小依赖 numpy |
| 运行时 | 无数据/接口变更；盘中路径不再抛 NameError，`fused_signal` 首次生效（规则未改） |

## 风险与回滚

- 风险：`STRUCT_DIRECTION` 的 8 类映射是首次显式定义，若外部调用方依赖旧行为会从 NameError 变为返回方向；
  这是修复而非兼容性破坏，且函数此前不可用。
- 回滚：revert 本任务提交；F821 门禁可临时回退 `pyproject.toml` 的 select，但不建议。

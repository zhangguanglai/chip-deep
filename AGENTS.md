# AGENTS.md — chip-deep Agent 研发小队

> 本文件是 AgentTeams / DeepSeek Harness 小队进入本仓库后的**第一入口**。
> 人类协作者也应把这里当作任务边界与验收口径的权威。

## 项目是什么

`chip-deep` 是 A 股筹码动能**观察工具**（v3.0.0），不是交易策略，也不是收益承诺。
2026-10-05 起项目进入**冻结观察**状态：不新增因子、不改写信号结论、不把观察结果包装成投资建议。

权威事实来源，按优先级：

1. `README.md` 顶部的冻结声明与有效性声明
2. `docs/analysis/` 的负结论与复核报告
3. 代码与测试
4. `architecture.md` 仅作历史参考（自述 v2.9，已过期）

## 硬约束（违反即拒绝合入）

- **不新增因子/字段/策略**，不调整 `base_stars()` 规则来“提升收益”。
- **不改写历史结论**；如果发现结论错误，新增分析文档并标注证伪过程。
- **不读写 `data/` 下的数据库**做“顺手修复”；数据变更必须单独立项、备份、可回滚。
- **不提交** `.env`、`*.db`、令牌、真实持仓/账户信息。
- 生产部署由人类执行；Agent 不触发 `cd.yml`、不合并 PR、不打 tag。
- 只允许改 `ai/**` 分支；`main` 由人类合并。
- 测试不得依赖网络或真实 Tushare 凭据；缺依赖时按现有模式 `skip`。
- Python `>=3.12`；新增代码必须通过 `ruff check .`（含 F821）与全部测试。

## 常用命令

```bash
python -m compileall -q chipdeep
python tests/test_guards.py -v
python tests/test_data_safety.py -v
python tests/test_static.py -v
python tests/test_star_rules.py -v
python tests/test_contract.py -v
python tests/test_golden.py -v
python tests/test_struct_direction.py -v
python tests/test_intraday_static.py -v
python -m ruff check . --no-cache
```

本地无数据/无 token 时，`test_contract.py` 的运行时层与 `test_golden.py` 会 skip；这不是失败。
需要完整黄金回归时由人类提供 `TUSHARE_TOKEN` 与 `data/*.db`，并设置
`CHIPDEEP_REQUIRE_GOLDEN=1`。

## 任务闭环（G0–G7）

| 门 | 责任 | 产物 |
|:--|:--|:--|
| G0 接单 | Team Leader | 任务目录、负责人、分支名 |
| G1 需求 | repo-analyst | `spec.md`、`acceptance.md` |
| G2 方案 | python-dev | `plan.md`（影响面/回滚/测试策略） |
| G3 实现 | python-dev | 代码 + 单测 + `progress/` |
| G4 独立验证 | verifier | `test-report.md`（命令、输出、结论） |
| G5 评审 | code-reviewer | `review.md`（阻断项/建议项） |
| G6 合并 | 人类 | PR 批准、合并到 `main` |
| G7 发布 | 人类 | 版本/tag/部署，Agent 不执行 |

任务目录固定为：

```text
.agent/tasks/<TASK-ID>/
  spec.md
  acceptance.md
  plan.md
  progress/YYYY-MM-DD.md
  test-report.md
  review.md
  result.md
```

## 分支与提交

- 分支：`ai/<task-id>-<slug>`，例如 `ai/task-0001-fix-f821`。
- 提交：Conventional Commits，例如 `fix(intraday): lazy-load provider`。
- 一个任务一个 PR；PR 描述必须引用任务目录与验收命令。
- 不 force-push 共享分支；不 amend 人类已经 review 的提交。

## Definition of Done

- `acceptance.md` 中每条 AC 都有对应命令/证据；
- 新增/修改行为有测试，且测试在无凭据环境可运行或明确 skip；
- `ruff check .` 与 8 个测试文件全绿；
- `review.md` 无未解决的阻断项；
- `result.md` 记录变更、验证、风险、回滚方式；
- 人类在 PR 上批准。

## 角色与升级

- `dev-lead`：拆任务、定依赖、汇总，不直接写业务代码。
- `repo-analyst`：澄清范围/影响面/验收，不实现。
- `python-dev`：实现与单测，不改验收口径。
- `verifier`：只读代码与数据，独立跑验收，不修代码。
- `code-reviewer`：只读评审，重点看数据安全、冻结约束、回归风险。
- 人类 `rd-owner`：策略结论、数据变更、合并、发布、凭证。

范围不清、验收不可执行、需要改数据/信号规则、需要生产权限时，**停止并升级给人类**。

## 相关文档

- `docs/agent-squad/README.md`：小队落地方案与编制
- `docs/agent-squad/runbook.md`：部署、联调、故障处理
- `docs/agent-squad/backlog.md`：首批工程债任务
- `docs/agent-squad/agentteams-dsh-chipdeep.yaml`：AgentTeams 资源清单
- `.agent/tasks/TASK-0001-fix-f821/`：首个已跑通的闭环样例

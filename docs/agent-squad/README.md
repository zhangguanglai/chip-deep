# chip-deep Agent 研发小队落地方案

> 目标：在 `chip-deep` 这个真实仓库上，用 **AgentTeams 编排 + DeepSeek Harness 执行 + GitHub 交付审计**，
> 把“重构优化”变成可重复、可验收、可回滚的工程闭环，而不是让 Agent 自由发挥。
>
> 首个闭环样例：`.agent/tasks/TASK-0001-fix-f821/`。

## 1. 为什么是这三个组件

| 组件 | 负责 | 不负责 |
|:--|:--|:--|
| **AgentTeams** | 组织、房间、任务/节点、权限、审批、Trace、共享文件、运行时编排 | 不提供研发能力，不替代 GitHub/CI |
| **DeepSeek Harness（DSH）** | 在 Worker 容器内执行：读仓库、改代码、跑命令、写产物、按房间续聊 | 不负责团队治理，不持有真实密钥 |
| **GitHub** | 单一事实源：Issue、分支、Draft PR、CI、Review、合并、Release | 不是 Agent 的“共享内存” |

三者组合后，Agent 的产出不是聊天记录，而是：**分支 + 提交 + PR + 测试证据 + 评审记录**。

## 2. 当前项目基线（决定了小队必须“保守”）

- 项目已于 **2026-10-05 冻结为观察工具**：不新增因子、不改写信号结论、不承诺收益。
- 已有 8 个测试文件、黄金基线、语义守卫、数据安全回归；工程质量基础较好。
- 主要工程债：`intraday.py` 的 `core.pro` 导入错误与 `_cg` 死代码、`core.py` 缺失
  `STRUCT_DIRECTION`、F821 长期未纳入 lint、README 测试数过期、Agent 协作契约缺失。
- `chip-deep` 是**单机 Docker + SQLite** 形态，不引入 K8s；AgentTeams 小队独立部署，
  不改变 chip-deep 的运行架构。

结论：第一批任务只做**低风险、可验证的工程修复**，不做策略研究，不碰数据。

## 3. 目标架构

```text
人类 rd-owner（L2）
   │  Matrix / Dashboard：提需求、审批、合并、发布
   ▼
AgentTeams Manager（DSH）
   │  只编排，不写代码
   ▼
Team `chipdeep-squad`
   ├── dev-lead（Team Leader，DSH）
   │     ├── repo-analyst（DSH）：Issue → spec/acceptance
   │     ├── python-dev（DSH）：实现 + 单测
   │     ├── verifier（DSH）：独立跑验收
   │     └── code-reviewer（DSH）：只读评审
   │
   ├── 共享目录：tasks/<task-id>/{spec,plan,progress,artifacts,test-report,review,result}
   └── 出口：ai/<task-id>-<slug> 分支 → Draft PR → CI → 人类合并
```

### 委派边界

- Manager 不绕过 `dev-lead` 直接指挥 Team Worker。
- `dev-lead` 不直接改业务代码；它负责拆节点、定依赖、验收汇总。
- `verifier` 与 `code-reviewer` 不修代码；发现问题退回 `python-dev`，保留返工原因。
- 人类保留：合并、发布、数据变更、策略结论、凭证与生产权限。

## 4. 编制（Phase 1 → Phase 2）

### Phase 1：4 个 Agent，先跑通一条闭环（建议 4 周）

| Worker | 职责 | 关键产出 |
|:--|:--|:--|
| `dev-lead` | 接单、拆节点、排依赖、汇总、对人类汇报 | 任务目录、节点状态、`result.md` |
| `repo-analyst` | 澄清需求、影响面、验收标准、风险 | `spec.md`、`acceptance.md` |
| `python-dev` | 实现、补测试、跑本地门禁 | 代码、单测、`progress/` |
| `verifier` | 独立复跑验收、黄金/数据安全回归 | `test-report.md` |

Phase 1 由人类兼任 Review 与 Release，避免一开始就增加协调成本。

### Phase 2：加 1 个只读评审（稳定后）

| Worker | 职责 | 关键产出 |
|:--|:--|:--|
| `code-reviewer` | 冻结约束、数据安全、回归风险、可维护性 | `review.md`（阻断/建议分级） |

不建议首期加“产品经理/UI/数据科学家”：当前项目是冻结的工程维护，不是产品扩张。

## 5. 任务闭环（G0–G7）

```text
G0 接单 → G1 需求 → G2 方案 → G3 实现 → G4 独立验证 → G5 评审 → G6 人类合并 → G7 人类发布
```

| 门 | 通过条件 | 失败动作 |
|:--|:--|:--|
| G0 | 任务有 ID、范围、负责人、分支名 | 退回人类澄清 |
| G1 | `spec.md` + `acceptance.md` 可执行、可证伪 | 退回分析 |
| G2 | `plan.md` 含影响面、测试策略、回滚 | 退回方案 |
| G3 | 代码 + 单测 + 本地门禁绿 | 回 G2/G3 |
| G4 | verifier 独立复跑，证据落盘 | 退回 G3，记录原因 |
| G5 | 无未解决阻断项 | 退回 G3 |
| G6 | 人类批准 PR，CI 绿 | 不合入 |
| G7 | 人类打 tag/部署/观察 | Agent 不执行 |

### 状态语义

`pending` → `in_progress` → `submitted` → `verified` / `rework` → `approved` → `merged` → `released`；
任意阶段可 `blocked`（需人类输入）或 `cancelled`（范围撤销）。

### 返工与恢复

- 返工必须写 `progress/`：失败命令、失败原因、修复点、重跑结果。
- 中断恢复顺序：`result.md` → `plan.md` → `progress/` 最新日期 → git 分支状态。
- 同一任务最多 2 次返工；第 3 次必须人类重新定义范围。

## 6. 工程契约

### 任务目录

```text
.agent/tasks/TASK-0001-fix-f821/
  spec.md            # 目标、范围、非目标、约束
  acceptance.md      # AC-1..N，每条有命令/证据
  plan.md            # 影响面、步骤、测试策略、回滚
  progress/2026-12-04.md
  test-report.md     # 命令、输出摘要、结论
  review.md          # 阻断项/建议项/结论
  result.md          # 变更、证据、风险、后续
```

### 分支/PR

- 分支：`ai/task-0001-fix-f821`。
- 提交：Conventional Commits；一个任务一个 PR。
- PR 必须是 **Draft**，由人类转 Ready 并合并；禁止 auto-merge。
- PR 描述必须链接任务目录、验收命令、风险与回滚。

### 证据规范

每个 AC 至少包含：

```text
命令：python tests/test_struct_direction.py -v
结果：Ran 7 tests ... OK
结论：AC-2 通过
```

禁止只写“已测试”“没问题”。没有命令输出的验收视为未验收。

## 7. 部署形态

### 7.1 平台侧（独立主机）

- AgentTeams 本地模式：4C8G 起，Docker/Podman；生产建议独立 Linux 主机。
- Manager 与 Worker 均用 `deepseek-harness`；Manager 若版本不支持，先用 QwenPaw 过渡。
- DSH 镜像必须 pin 到与 `@deepseek-ai/dsh@0.1.1-rc.2` 兼容的 tag/digest。
- Matrix 必须关闭 E2EE（DSH 启动会拒绝加密房间）。
- 模型密钥只放 Higress/AI Gateway；Worker 只拿消费者令牌。

### 7.2 仓库侧

- GitHub 仓库必须可访问；当前 `https://github.com/zhangguanglai/chip-deep` 返回 404，
  需人类先创建/开放仓库，或先用本地 bare remote 做 dry run。
- 建议用 GitHub App（最小权限）而不是个人 PAT；bot 账号只允许写 `ai/**` 分支。
- 分支保护：`main` 要求 PR + CI 绿 + 1 人类批准；禁止 force-push。
- GitHub MCP 通过 Higress 暴露；MCP 只授予 `repo:read`、`pull_request:write`、
  `contents:write`（仅 `ai/**`），不授予 Actions secrets / admin。

### 7.3 应用顺序

```bash
# 1) 确认人类 Matrix 账号存在
agt get humans

# 2) 先 Worker
agt apply -f docs/agent-squad/agentteams-dsh-chipdeep.yaml

# 3) 再 Team（引用上面的 Worker）
# 4) 最后 Human（引用 Team）
```

YAML 中的 `admin` / `@admin:agentteams.local` 是占位，必须替换为真实 Matrix 用户。

## 8. 首批任务（按风险从低到高）

| ID | 任务 | 价值 | 风险 |
|:--|:--|:--|:--|
| TASK-0001 | 修复 F821 + intraday provider + 结构方向映射 | 让 lint 真正能拦住运行时错误 | 低 |
| TASK-0002 | 清理 `except Exception: pass` 与静默异常 | 提升可观测性 | 低-中 |
| TASK-0003 | 统一路径权威，清理兼容入口的相对路径 | 降低部署漂移 | 中 |
| TASK-0004 | 数据质量门禁接入 CI（无数据时 skip） | 防止坏数据入库 | 中 |
| TASK-0005 | 部署脚本幂等/回滚演练 | 降低发布风险 | 中 |
| TASK-0006 | README/架构/测试文档一致性 | 降低认知负担 | 低 |

TASK-0001 已在本分支完成，作为闭环样例；其余任务按同样契约推进。

## 9. 验收指标（试运行 4 周）

| 指标 | 目标 | 说明 |
|:--|:--|:--|
| 一次验收通过率 | ≥70% | G4 首次通过 / 总任务 |
| 平均返工次数 | ≤1.2 | 超过 2 次触发人类复盘 |
| PR 首轮 CI 通过率 | ≥80% | 反映 G3 自检质量 |
| 人类介入次数 | 每任务 ≤2 | 只在 G6/G7 与范围澄清 |
| 任务周期 | 简单修复 ≤1 天 | 从 G0 到 G5 |
| 证据完整率 | 100% | 每个 AC 有命令/输出 |
| 回归逃逸 | 0 | 合并后 7 天内无 P0/P1 |

成本按 Token + 容器小时统计；第一阶段目标是“单位任务成本可解释”，不是最低成本。

## 10. 路线图

| 阶段 | 周期 | 交付 |
|:--|:--|:--|
| Phase 0 基线 | 1 周 | 仓库可访问、CI 绿、AgentTeams 可启动、DSH 冒烟 |
| Phase 1 单闭环 | 2–3 周 | 4 Agent + TASK-0001/0002/0003 完成 |
| Phase 2 稳定化 | 2 周 | 加 reviewer、指标看板、返工复盘 |
| Phase 3 扩展 | 1–2 周 | 第二仓库/第二小队，模板复用 |

## 11. 风险与对策

| 风险 | 对策 |
|:--|:--|
| DSH 实验性，版本漂移 | pin 镜像 digest；每周一次冒烟；保留 QwenPaw Manager 回退 |
| GitHub 仓库不可访问 | 先本地 bare remote dry run；人类修复权限后再接 MCP |
| Agent 改坏冻结逻辑 | `AGENTS.md` 硬约束 + verifier 独立验收 + 人类合并 |
| 评审 Agent 放水 | reviewer 只读、与 dev 不同 Worker、阻断项必须给证据 |
| 数据/密钥泄露 | 数据不入库；密钥只在网关；gitleaks + 分支保护 |
| 任务膨胀 | 一任务一 PR；超过 400 行或 3 个模块必须拆分 |

## 12. 相关文件

- `AGENTS.md`：Agent 进入仓库的第一入口与硬约束
- `docs/agent-squad/runbook.md`：部署/联调/故障处理
- `docs/agent-squad/backlog.md`：任务池与验收口径
- `docs/agent-squad/agentteams-dsh-chipdeep.yaml`：AgentTeams 资源清单
- `.agent/tasks/TASK-0001-fix-f821/`：首个闭环证据

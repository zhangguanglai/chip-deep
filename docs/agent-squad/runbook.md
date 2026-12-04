# chip-deep Agent 小队 Runbook

> 适用：AgentTeams v1.2.9+、DeepSeek Harness Worker、GitHub 仓库 `chip-deep`。
> 本 Runbook 只描述**可执行步骤**；未实际执行的步骤会明确标注“待平台侧”。

## 0. 前置检查

| 项 | 命令/证据 | 通过标准 |
|:--|:--|:--|
| 仓库可访问 | `git remote -v` + `git ls-remote` | 能读到 `main` |
| 工作区干净 | `git status --short` | 无未提交改动 |
| 测试基线 | `python tests/test_guards.py -v` 等 8 个文件 | 全绿或按预期 skip |
| lint 基线 | `python -m ruff check . --no-cache` | 0 error |
| Docker | `docker info` | 可创建容器 |
| 模型网关 | `curl -s <gateway>/v1/models` | 200 + 目标模型可见 |
| Matrix | Element 可登录 | 能进 Admin 房间 |

当前仓库侧基线：8 个测试文件全绿、F821 已清零（TASK-0001），可作为 Phase 0 证据。

## 1. 安装 AgentTeams（平台主机）

```bash
# Linux 推荐
curl -fsSL https://agentteams.cloud/install.sh | \
  AGENTTEAMS_VERSION=v1.2.9 \
  AGENTTEAMS_DASHBOARD_VERSION=v1.4.4 \
  bash
```

Windows 仅建议 Docker Desktop（Linux 容器）；官方安装包不支持 Windows 虚拟机场景。
安装后确认：

- Dashboard `http://127.0.0.1:13000`
- Element `http://127.0.0.1:18088`
- Gateway `http://127.0.0.1:18080`
- Controller `http://127.0.0.1:8090`

## 2. 配置模型与网关

1. 在 Higress / AI Gateway 配置模型供应商与真实 API Key。
2. 为每个 Worker 创建**消费者令牌**；Worker 只拿消费者令牌，不拿真实 Key。
3. 记录网关模型 ID，填入 YAML 的 `spec.model`。
4. 若使用 Responses API，给 DSH 容器加 `DSH_MODEL_API=openai-responses`；
   否则按 OpenAI-compatible Chat Completions 配置。

DSH 侧关键环境变量：

```text
AGENTTEAMS_MODEL_MAX_TOKENS=16384      # reasoning 也计入，截断会被判失败
AGENTTEAMS_DSH_TASK_TIMEOUT_SECONDS=3600
DSH_PERMISSION_MODE=workspace-write
```

超时不要设得太短：DSH 任务轮次没有隐式 1 小时上限，长测试/构建需要预留时间。

## 3. 配置 GitHub

### 3.1 仓库与分支

```bash
git clone <accessible-repo-url> chip-deep
cd chip-deep
git switch -c ai/task-0001-fix-f821
```

> 当前 `https://github.com/zhangguanglai/chip-deep` 返回 404。必须由人类先创建/开放仓库，
> 或先用本地 bare remote 做 dry run；否则 Agent 无法 clone/push。

### 3.2 权限

- 优先 GitHub App：`contents:write`（仅 `ai/**`）、`pull_requests:write`、`issues:write`、
  `metadata:read`；不要 `administration`、`secrets`、`actions:write`。
- 备选 fine-grained PAT：只选目标仓库，最短有效期，存 Higress，不存 Worker。
- `main` 分支保护：PR + CI + 1 人类批准；禁止 force-push；禁止直接 push。

### 3.3 GitHub MCP

通过 Higress 暴露 MCP，示例（按实际网关替换）：

```yaml
mcpServers:
  - name: github
    url: http://<higress-gateway>/mcp/github
    transport: http
```

MCP 工具最小集：读仓库/Issue/PR、创建分支/提交、创建 Draft PR、评论；
不授予合并、发布、Actions secrets。

## 4. 准备技能

`docs/agent-squad/agentteams-dsh-chipdeep.yaml` 引用了 `chipdeep-*` 自定义技能。
先上传技能包，或在 Pilot 阶段删除 `skills` 中不存在的条目（否则 reconcile 会告警）。

技能包要求：

- ZIP 恰好一个顶层目录，根目录有 `SKILL.md`；
- frontmatter `name` 与目录名一致，kebab-case，≤64 字符；
- ≤64MB；无符号链接/zip-slip；
- 上传后先在 1 个 Worker 验证，再全队启用。

建议先上传 4 个最小技能：

| 技能 | 用途 |
|:--|:--|
| `chipdeep-repo-recon` | 读 README/AGENTS/测试，输出影响面 |
| `chipdeep-test-map` | 把改动映射到 8 个测试文件与命令 |
| `chipdeep-guardrails` | 冻结约束、数据安全、禁止事项检查 |
| `chipdeep-independent-verification` | 只读复跑验收并出报告 |

## 5. 应用资源清单

```bash
# 1) 确认人类账号
agt get humans

# 2) 改占位：admin / @admin:agentteams.local / rd-owner
# 3) 先 Worker
agt apply -f docs/agent-squad/agentteams-dsh-chipdeep.yaml

# 4) 检查
agt get workers
agt get teams
agt get humans
```

注意：

- `agt apply` 没有 `--dry-run` / `--prune`；按文件内文档顺序执行。
- 删除 Team 不会自动删除 Worker；清理要单独删。
- Worker 只能属于一个 Team；Team 必须且只能有一个 `team_leader`。
- `expose` 的路由默认无认证，只用于内网预览；不要暴露公网。

## 6. 冒烟测试

### 6.1 平台冒烟

1. Dashboard 能看到 `chipdeep-squad` 与 5 个 Worker。
2. Manager 房间发：“列出当前团队与每个 Worker 的运行时”。
3. Leader 房间发：“读取仓库 README 顶部冻结声明，用 3 条 bullet 复述，不要改代码”。
4. 确认 Trace 有模型/工具调用与 Token；确认 DSH 容器日志无 E2EE 报错。

### 6.2 仓库冒烟（首个闭环）

```bash
git switch -c ai/task-0001-fix-f821
python tests/test_struct_direction.py -v
python tests/test_intraday_static.py -v
python -m ruff check . --no-cache
```

预期：9 + 9 项测试通过，ruff 0 error。TASK-0001 证据已落盘。

## 7. 故障处理

| 现象 | 可能原因 | 处理 |
|:--|:--|:--|
| DSH 启动即退出，日志含 `E2EE` | Matrix 房间开了加密 | 关闭 E2EE，重建房间 |
| `intraday` 导入失败 `cannot import name 'pro'` | 旧代码未修 | 确认 TASK-0001 已合入；用 `get_provider()` |
| `ruff` 报 F821 | 新代码未定义名 | 本地先跑 `ruff check .`，不要关闭门禁 |
| Worker 一直 `Pending` | 镜像/资源/Matrix 账号失败 | `agt get workers` 看状态；查 controller 日志 |
| Worker 收不到消息 | `groupAllowFrom` 不含发送者 | 检查 Team/Human 的 Matrix ID 与房间成员 |
| GitHub MCP 401/403 | 消费者令牌/网关路由/权限不足 | 先在网关测 MCP，再查 App 安装范围 |
| PR 创建成功但不能推送 | bot 无 `ai/**` 写权限 | 检查分支保护与 App 权限 |
| Golden 测试 skip | 无 `data/*.db` 或 token | 属预期；完整回归由人类提供数据 |

## 8. 回滚

- 平台：`agt delete team chipdeep-squad` → 删除 Worker → 保留 Manager；
  或直接回退 AgentTeams 版本并恢复 Docker 卷。
- 仓库：关闭 Draft PR，删除 `ai/**` 分支；`main` 不受影响。
- 生产：不自动回滚；按 `scripts/deploy.sh` 的上一镜像 tag 由人类执行。

## 9. 安全清单

- [ ] Matrix E2EE 已关闭（DSH 要求）
- [ ] Worker 只有消费者令牌，无真实模型 Key/GitHub PAT
- [ ] GitHub App 权限最小化，`main` 受保护
- [ ] `data/`、`.env`、`*.db` 未入库
- [ ] `expose` 未暴露公网
- [ ] 人类保留合并/发布/数据变更审批
- [ ] Trace/日志中无密钥、无账户数据

## 10. 待平台侧确认

以下事项本次仓库改造无法替代，需在目标主机验证：

1. AgentTeams v1.2.9 的 Manager 是否接受 `deepseek-harness`（Release 称可，Chart 可能滞后）。
2. DSH 镜像 tag/digest 与 `@deepseek-ai/dsh@0.1.1-rc.2` 的兼容性。
3. GitHub MCP 在 DSH 下的工具调用/大文件行为。
4. 长任务（>1 小时测试/构建）的 DSH session 恢复与输出预算。

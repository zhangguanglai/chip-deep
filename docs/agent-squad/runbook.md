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

### 6.3 每日运行与告警（TASK-0009）

生产由容器内 cron 调用 `scripts/daily_run.sh`（转发 `python -m chipdeep.ops.daily`）：
工作日 16:xx 全池扫描 → 健康检查 → 飞书告警 → 写 `logs/daily_<date>.log`。

**机器可读 run summary（推荐消费方式）**

`run_daily` 新增 `--summary-json PATH`：

```bash
python -m chipdeep.apps.run_daily --pool all --date 20261204 \
  --summary-json logs/run_summary_20261204.json
```

- 单池写**一个 JSON 对象**；`--pool all` 写 `{"tech": {...}, "medical": {...}}`。
- 关键字段：`schema_version / pool / target_date / generated_at / engine_version /
  counts{total,written,skipped_zero_star,errors} / errors[{code,type,message,stage}] /
  regime{value,degraded,reason} / raw{need_daily,need_perf,floor,downloaded,data_missing}`。
- `status` 归并主状态：`ok / errors / data_missing / regime_degraded / zero_signal`，
  可据此区分「0★无信号」「分析失败」「数据缺失」「regime 降级」。
- stdout 人类可读文本**保持兼容**，仅在末尾追加一行 `SUMMARY_JSON: <path>`。
- 退出码语义不变：`0` = 成功；`2` = 有标的最终失败，或全池写入 0 条（0 信号）。
  summary 写出失败只记 error 日志，**不会**改变退出码。

**ops/daily 的消费与回退**

`chipdeep.ops.daily` 调用扫描子进程时自动传入 `--summary-json <LOG_DIR>/run_summary_<date>.json`
（可用环境变量 `CHIPDEEP_SUMMARY_JSON` 覆盖路径；每轮扫描前先删除旧文件）。
- summary 存在且合法 → 告警计数直接取 `counts`（不再依赖中文 stdout）。
- 文件缺失或 JSON 损坏 → 打印一条 `warning`，**回退**旧的 stdout 正则解析。
- `alerts.send_scan_result` / `alerts.send_alert` 返回 `False`（未配置 webhook、
  网络失败等）→ 写 `error` 日志，告警失败不再静默。

**查看与排查**

```bash
tail -n 50 logs/daily_$(date +%Y%m%d).log      # 扫描 stdout/stderr + 健康检查
python -m json.tool logs/run_summary_$(date +%Y%m%d).json | head -40
```

- `status=zero_signal`：当日无 ≥1★ 信号，属正常空仓日；关注 `regime.degraded`。
- `status=data_missing`：`raw.need_daily/need_perf` 低于 `raw.floor`，先补数据再重扫
  （`--rebuild-day` 会连标签一起删，慎用）。
- `status=errors`：看 `errors[].type/stage/message` 定位是抓数（`analyze`）还是
  后处理（`postprocess`）失败；`errors[].code` 为具体标的。
- `status=regime_degraded`：`regime.reason` 说明降级原因（raw 数据不足等）；
  此时 regime 退化为 0，星级结论需谨慎解读。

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

### 8.1 回滚处置（生产）

- 平台：`agt delete team chipdeep-squad` → 删除 Worker → 保留 Manager；
  或直接回退 AgentTeams 版本并恢复 Docker 卷。
- 仓库：关闭 Draft PR，删除 `ai/**` 分支；`main` 不受影响。
- 生产：`scripts/deploy.sh` 在构建前把**当前运行的旧镜像**显式打 tag
  `chipdeep:prev-<UTC>`（旧镜像 ID 是 `sha256:...` 时为 digest 引用，不依赖浮动的
  `chipdeep:latest`）；部署失败时脚本**自动回滚**：
  `docker tag chipdeep:prev-<UTC> chipdeep:latest` →
  `docker compose up -d --force-recreate chipdeep` → **再次**执行
  `health_check --post-deploy` 确认恢复。
  - 退出码：`0` 成功 / 幂等 no-op，`1` 部署失败但已回滚，`2` 参数错误，
    `3` 部署锁等待超时，`4` 回滚失败（需人工介入）。
  - 退出码 `4`：说明无可回滚的旧镜像引用、旧镜像替换失败或回滚后仍不健康，
    按 `docs/devops/ops_runbook.md` 的「部署失败」章节人工处置；已打 tag 的旧镜像
    用 `docker images --filter=reference='chipdeep:prev-*'` 找回。
  - 互斥：脚本用 `flock` 持锁（默认 `/var/lock/chipdeep-deploy.lock`，可用
    `DEPLOY_LOCK_FILE` 覆盖），并发部署的第二个进程等待超时后以退出码 `3` 失败；
    锁文件所在目录必须对部署用户可写。
  - 脚本支持 `bash scripts/deploy.sh --dry-run` 只打印计划（不调用任何
    `git`/`docker`/`health_check`、不取锁），用于人工预检与演练。

### 8.2 回滚演练（测试 VM，人工执行；本任务不执行）

> 演练只允许在**测试 VM**上做。Agent 不 SSH、不启停任何生产容器、不触发
> `.github/workflows/cd.yml`。本节只定义步骤，**TASK-0005 未执行演练**。

1. **确认上一版镜像引用**：在测试 VM 执行
   `docker images --filter=reference='chipdeep:prev-*'`，或从部署日志中取
   `previous image ... tagged as chipdeep:prev-<UTC>`；没有 `prev-` tag 时使用
   部署前记录的镜像 ID（`sha256:...`）。
2. **用上一版镜像启动**：
   ```bash
   docker tag chipdeep:prev-<UTC> chipdeep:latest
   docker compose up -d --force-recreate chipdeep
   ```
   必须带 `--force-recreate`：`docker-compose.yml` 未变时 `up -d` 不会替换容器。
3. **健康检查**：
   ```bash
   docker compose exec -T chipdeep python -m chipdeep.ops.health_check --post-deploy
   echo "exit=$?"
   ```
   期望退出码 `0`；非 0 视为演练失败，保留现场并停止后续步骤。
4. **记录证据**：日期、操作人、旧镜像引用（tag 或 `sha256:...`）、
   `docker compose ps` 输出、健康检查 stdout 原文与耗时，写入演练记录。
5. **恢复新版本**：`bash scripts/deploy.sh`（或先 `docker tag <新镜像引用>
   chipdeep:latest` 再 `docker compose up -d --force-recreate chipdeep`），
   随后再执行一次 `health_check --post-deploy` 确认退出码 `0`。
6. **回填**：把演练结论（通过/失败 + 证据路径）写回本节或对应 issue 评论；
   失败需人工介入，不得由 Agent 在生产补做。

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

## 11. 健康检查与数据时效哨兵（TASK-0008）

`chipdeep/ops/health_check.py` 是数据管道的只读体检入口。每日 09:00 cron 与人工排障
都跑它；**任何检查非 ok 都会让退出码为 1**，`daily.py` 会据此发飞书 critical 告警。

```bash
python -m chipdeep.ops.health_check                # 人类可读
python -m chipdeep.ops.health_check --json         # 单行 JSON（告警/看板消费）
python -m chipdeep.ops.health_check --post-deploy  # 部署后轻量检查（见下方差异）
python -m chipdeep.ops.health_check --date 20261120
```

### 11.1 四类时效哨兵（本轮新增）

既有检查只比对**库内日期**（如 `raw_daily` 最新日 vs `raw_cal` 最近交易日），
整条管道停摆时两个日期会一起停、仍然自洽。新增检查改用**墙钟**做基准：

| 检查 name | 判据 | 阈值 | 含义 / 处置 |
|:--|:--|:--|:--|
| `calendar_freshness` | `raw_cal` 最新交易日 vs 墙钟期望日（周末回退最近周五） | 落后 >7 天 crit；3–7 天 warn | 日历不再同步＝整条管道可能已停；查 cron / 数据源凭据 / 网络 |
| `signal_freshness` | 两池 `predictions` 最新 `T_day` 落后 raw 层最近交易日 | 落后 >1 个交易日 crit | 扫描没跑或写库失败；看当日扫描日志、`tech_scan/medical_scan` |
| `label_coverage` | 可打标行（T+10 已到期，排除 `data_flag` 污染行）中已填 `correct10` 的比例 | <95% warn；<80% crit | 标签刷新中断；跑 `python -m chipdeep.tools.rebuild_labels` 补齐 |
| `backup_age` | 最新 `backups/YYYYMMDD_HHMMSS` 目录年龄 | >48h warn；>7d crit；目录/备份缺失 warn | 02:00 备份漏跑或保留策略已清空；查 `scripts/setup_cron.sh` 与备份日志 |

阈值集中定义在 `chipdeep/ops/health_check.py` 模块顶部（`CAL_*` / `SIGNAL_*` /
`LABEL_*` / `BACKUP_*` 常量），改阈值只改常量并同步本节。

### 11.2 `--json` 契约

stdout **只有一行**合法 JSON，字段固定为：

```json
{"checks": [{"name": "calendar_freshness", "status": "crit", "detail": "..."}],
 "healthy": false, "target_date": "20261206", "generated_at": "2026-12-06T09:00:00"}
```

- `status` ∈ `ok / warn / crit`；`healthy` 等价于全部 `ok`；退出码与之一致（0/1）。
- `target_date` 是**扫描目标日**，与 `generated_at`（墙钟）不是同一概念，排障时别混用。
- 无 `data/` 的环境不崩溃：缺库的检查给可解释的 warn/crit，退出码 1；测试不依赖真实数据。

### 11.3 `--post-deploy` 的差异（红线）

`--post-deploy` 被 `scripts/deploy.sh`（失败即回滚）、`docker-compose.yml`（6h
healthcheck）与 CI 调用，语义是"只确认库可打开、不要求当日已扫描"。
**四类时效哨兵在 `--post-deploy` 下完全不执行**，否则数据停更会让部署回滚、容器
变 unhealthy，等于改变既有行为。部署流程排障请改用完整模式与本节表格。
4. 长任务（>1 小时测试/构建）的 DSH session 恢复与输出预算。

## 12. 数据质量门禁（周度）

周度门禁由容器内 cron 触发（`scripts/setup_cron.sh` 写入 `/etc/cron.d/chipdeep`）：

| 项 | 值 |
|:--|:--|
| 调度 | 每周一 03:00（`0 3 * * 1`） |
| 命令 | `cd /app && python -m chipdeep.tools.verify_data_quality` |
| 日志 | `/app/logs/weekly_YYYYMMDD.log`；未通过时 `chipdeep.ops.alerts` 发飞书告警 |
| 退出码 | `0` = 无 FAIL（允许 WARN）；`1` = 存在 FAIL |

> 历史坑：旧 cron 直接跑裸 `python verify_data_quality.py`，依赖仓库根目录的兼容
> wrapper 与 `cwd`/`sys.path` 技巧。TASK-0007 起统一走 `-m` 模块入口，包导入不再
> 依赖 wrapper 是否在 `sys.path` 上。

### 12.1 手动执行

```bash
cd /app
python -m chipdeep.tools.verify_data_quality            # 人类可读（默认）
python -m chipdeep.tools.verify_data_quality --quiet    # 仅总结行
python -m chipdeep.tools.verify_data_quality --json     # 单行 JSON（告警/看板）
```

`--json` 的 stdout **只有一行**合法 JSON（不再混入人类文本），字段：

```json
{"generated_at": "2026-12-09T04:00:00", "pass": 0, "warn": 0, "fail": 0,
 "checks": [{"level": "PASS", "section": "[1] 覆盖度", "message": "..."}],
 "exit_code": 0}
```

- `checks[]` 每项固定含 `level`（`PASS`/`WARN`/`FAIL`）、`section`、`message`；
- `exit_code` 与进程真实退出码一致（存在 FAIL → `1`）；
- 人类文本模式（默认与 `--quiet`）输出格式保持不变，已有日志解析脚本无需改动。

### 12.2 本地验收（离线，不读 `data/`、不联网）

```bash
python tests/test_data_quality_tool.py -v
```

测试用临时 sqlite fixture + monkeypatch 模块级 `RAW_DB` / `pool_db`，构造
“覆盖缺口 → FAIL（退出码 1）”与“全 PASS（退出码 0）”两种场景，并断言 `--json`
契约与人类文本模式不变。

检查口径（覆盖度/完整性/一致性/数值健康/血缘/schema/时效/标签覆盖/覆盖瀑布）以
`chipdeep/tools/verify_data_quality.py` 模块 docstring 为准；**不得**为让门禁变绿而
改阈值、删检查或用 `--quiet` 掩盖 FAIL。

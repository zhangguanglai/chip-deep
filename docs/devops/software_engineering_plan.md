# chip-deep 软件工程方案 · DevOps / CI-CD / 监控 / 运维

> **版本**：v1.0 ｜ **日期**：2026-11-21 ｜ **适用**：仓库根 (v3.0.0 冻结基线)
> **配套文档**：[`user_action_checklist.md`](./user_action_checklist.md)（需您执行的逐步操作指引）
> **定位重申**：本引擎为「筹码形态观察工具」，非交易依据（见根 README）。本方案聚焦**工程化与可运维性**，不改变策略有效性结论。
>
> **2026-12 更新（TASK-0001）**：测试已增至 **8 个文件 / 93 项**，F821 已纳入 lint 门禁；
> 本文“6 个测试文件 / 仅跑 6 个文件”的描述属于 2026-11 基线，当前以 `README.md` 与
> `.github/workflows/ci.yml` 为准。Agent 小队协作见 `docs/agent-squad/`。

---

## 〇、执行摘要

本方案为 chip-deep 建立一套**可云端部署、可持续迭代、可观测可运维**的工程体系：

| 维度 | 现状 (As-Is) | 目标 (To-Be) | 本方案交付 |
|:--|:--|:--|:--|
| **CI** | 仅跑 6 个测试文件，无依赖缓存、无 lint、无安全扫描、无制品 | push/PR 即跑：编译 + 全测试 + lint + 密钥扫描 + 镜像构建校验 + 测试报告 | 增强 `.github/workflows/ci.yml` |
| **CD** | 无；全靠本地手动 `python run_daily.py` | 推 `main` 自动构建镜像 → SSH 部署到云 VM → 健康检查 → 飞书通知 | `.github/workflows/cd.yml` |
| **云端部署** | 无 | 单机 Docker Compose：应用容器 + 持久数据卷 + 日志卷 | `Dockerfile` / `docker-compose.yml` / `bootstrap_vm.sh` |
| **定时调度** | 手动，易忘 | VM 内 cron 每日 16:35 自动扫描两池 + 健康检查 + 飞书推送 | `scripts/daily_run.sh` + compose cron |
| **运行监控** | 无 | 数据时效 / DB 完整性 / 扫描完成度 / 磁盘 / 退出码，异常飞书告警 | `chipdeep/ops/health_check.py` + `alerts.py` |
| **备份** | 无（raw_data.db 1.6GB 单文件无副本） | 每日快照备份 + 保留 N 份 + 可选上传对象存储 | `chipdeep/ops/backup.py` |
| **告警** | 无 | 飞书机器人：扫描结果、部署结果、健康异常 | `chipdeep/ops/alerts.py`（webhook） |
| **迭代优化** | 靠纪律 + 黄金基线 | 固化为「想法→容量→防伪→回归→PR→CI→部署→监控」闭环 + 周度数据质量门禁 | 文档化流程 + 周度 cron |
| **安全** | ⚠️ git remote 内嵌明文 PAT | 轮换 + 改用 SSH/凭据管理器；密钥仅走环境变量/Secret | 见 §八 与 user_action_checklist |

**核心理念**：
1. **单机 Docker 足够**——本系统是单写者批量管道，SQLite 即可，不引入 K8s/托管 DB 的复杂度与成本。
2. **云厂商无关**——所有脚本基于通用 Linux + Docker，推荐阿里云轻量服务器，腾讯云/华为云/已有主机同样适用。
3. **不碰业务代码**——所有工程化设施以新增包/脚本/配置形式落地，不修改 `chipdeep/` 业务逻辑（除 `.gitignore` 外不改已有源文件），不与您当前未提交的改动冲突。

---

## 一、现状评估 (As-Is)

### 1.1 已有的良好基础
- ✅ 76+ 项测试（静态 / 规则 / 契约 / 黄金 / 守卫 / 数据安全），且**无凭据、无第三方依赖也能全过**——这是最珍贵的回归安全网。
- ✅ `.github/workflows/ci.yml` 已存在并在 push/PR 触发。
- ✅ 路径单一权威（`paths.py`）、配置单一权威、密钥仅走环境变量（有测试守卫）。
- ✅ `run_daily.py` 已返回正确退出码（0=成功 / 2=失败或 0 信号），可被 cron/CI 感知。
- ✅ `verify_data_quality.py` / `backtest_guard.py` / `capacity_check.py` 三道质量门禁已存在。

### 1.2 缺失的工程能力
| # | 缺失 | 风险 |
|--:|:--|:--|
| 1 | **无 CD / 无云端部署** | 只能在本机跑；换机器/本机宕机即停；无法远程访问结果 |
| 2 | **无定时调度** | 每日扫描靠记忆，漏跑即数据断档 |
| 3 | **无运行监控** | 扫描失败、数据过期、DB 损坏都静默，事后才发现 |
| 4 | **无告警** | 出问题无人通知 |
| 5 | **无备份** | 1.6GB raw_data.db 单文件，损坏/误删即不可恢复；重建耗时数小时 |
| 6 | **CI 单薄** | 无 lint、无密钥扫描、无依赖缓存、无测试报告、不校验镜像可构建 |
| 7 | **无容器化** | 环境漂移；部署靠手工装依赖 |
| 8 | **无运维 Runbook** | 故障处理无标准流程 |
| 9 | **⚠️ 安全：git remote 内嵌明文 PAT** | token 泄露，可被他人读写仓库（见 §八，**最高优先级**） |

---

## 二、目标架构 (To-Be)

```
┌────────────────────── 开发机（您） ──────────────────────┐
│  git push / PR                                           │
└───────────────────────────┬──────────────────────────────┘
                            ▼
┌──────────────────── GitHub ─────────────────────────────┐
│  CI (push/PR): 编译+测试+lint+密钥扫描+镜像构建校验        │
│  CD (push main): 构建→SSH 部署→健康检查→飞书通知          │
│  Secrets: TUSHARE_TOKEN / VM_SSH_KEY / FEISHU_WEBHOOK ...│
└───────────────────────────┬──────────────────────────────┘
                            │ SSH (仅 22 端口，密钥登录)
                            ▼
┌──────────────── 云 VM（Linux + Docker，单机）─────────────┐
│                                                           │
│   ┌────────────────  docker-compose  ────────────────┐   │
│   │  chipdeep 容器 (Python 3.12 + 依赖 + 代码)         │   │
│   │    ├─ cron: 每日 16:35  daily_run.sh              │   │
│   │    ├─ cron: 每日 02:00  backup.py                 │   │
│   │    ├─ cron: 每周一 03:00 verify_data_quality      │   │
│   │    │       → 全部经 alerts.py 飞书推送            │   │
│   │    └─ health_check.py  (被 cron 与 CD 调用)        │   │
│   │                                                   │   │
│   └───────────────┬───────────────────┬───────────────┘   │
│                   ▼ 挂载                ▼ 挂载             │
│   ./data (持久卷)              ./logs  ./backups          │
│   raw_data.db(1.6G)                                    │
│   tech.db / medical.db                                 │
│                                                        │
│   安全组：仅放行 22(SSH, 限您 IP)；不开放业务端口           │
└──────────────────────────────────────────────────────────┘
```

**设计取舍**：
- **为什么单机 Docker 而不是 K8s / Serverless**：单写者批量管道，QPS≈0，SQLite 够用；引入 K8s 只会增加运维负担与成本。Serverless 不适合 1.6GB 持久 SQLite。
- **为什么 VM 内 cron 而不是 GitHub Actions cron 跑扫描**：Actions 运行时存储临时、单次最长 6h、冷启动装依赖慢；VM 持久数据卷 + 本地 cron 更稳更省。Actions 只负责 CI/CD 触发与远程部署。
- **为什么不开放 Web 端口**：本系统是后台管道，结果通过飞书推送 + （可选）下载报告查看，不暴露攻击面。

---

## 三、云端部署环境准备

### 3.1 推荐规格（阿里云轻量应用服务器，其它云同等配置即可）

| 项 | 推荐 | 说明 |
|:--|:--|:--|
| 实例 | 2核 4G / 系统盘 60G + **数据盘 100G** | raw_data.db 1.6G + 增长，数据盘独立便于备份/扩容 |
| 系统 | Ubuntu 22.04 LTS | 脚本基于 Debian 系；CentOS 需微调包管理器 |
| 带宽 | 3Mbps 起步 | 主要是飞书 webhook 出流量，很小 |
| 地域 | 国内（如华东/华北） | 访问 Tushare 延迟低 |
| 快照 | 开启自动快照（每日） | VM 级兜底备份 |

> 月成本约 ¥50–120（轻量服务器包年更便宜）。

### 3.2 网络与安全组
| 端口 | 来源 | 用途 |
|:--|:--|:--|
| 22/TCP | 仅您的固定公网 IP | SSH（密钥登录，禁用密码） |
| 其它入站 | 全部拒绝 | 不开放任何业务端口 |
| 出站 | 全部允许 | 访问 Tushare API、飞书 webhook、GitHub（拉代码） |

### 3.3 数据盘挂载
数据盘挂载到 `/data`，容器内 `./data` → `/data/chipdeep/data`（持久化）。`bootstrap_vm.sh` 会自动完成格式化与挂载（首次）。

---

## 四、CI/CD 方案

### 4.1 分支策略
- `main`：生产分支，受保护。所有变更走 PR。
- `feature/*`：开发分支，CI 必过才能合并。
- 不直接 push `main`（建议在 GitHub 仓库设置分支保护规则）。

### 4.2 CI 流水线（`.github/workflows/ci.yml`，增强后）

触发：`push` 到任意分支 / `pull_request` / 手动 `workflow_dispatch`。

```
job 1: 语法编译 + 全部测试（现有，保留）
  ├─ compileall chipdeep
  └─ test_guards / test_data_safety / test_static / test_star_rules / test_contract / test_golden

job 2: lint + 安全（新增，并行）
  ├─ pip install ruff（仅装 ruff，不装业务依赖）
  ├─ ruff check chipdeep scripts tests  （规则见 pyproject 或默认，E/F 级错误即失败）
  ├─ 密钥扫描：gitleaks 或 git-secrets（防止 token 进库）
  └─ 配置校验：config.toml 可解析、无明文密钥

job 3: 镜像构建校验（新增）
  ├─ docker build -t chipdeep:ci .
  └─ 验证：docker run --rm chipdeep:ci python -c "import chipdeep; print(chipdeep.VERSION)" 成功
```

说明：
- 测试保持「无凭据/无第三方依赖也能过」的设计——不装 pandas 等，相关用例自动 skip。
- 依赖缓存（`actions/setup-python` cache）加速 ruff 安装。
- 测试报告作为 artifact 上传，便于 PR 审阅。

### 4.3 CD 流水线（`.github/workflows/cd.yml`，新增）

触发：`push` 到 `main`（合并 PR 后）/ 手动 `workflow_dispatch`。

```
1. checkout
2. 通过 SSH 连接 VM（用 Secret VM_SSH_KEY）
3. 在 VM 上执行 deploy.sh：
   cd /opt/chipdeep
   git pull origin main
   docker compose build chipdeep
   docker compose up -d
   docker compose exec -T chipdeep python -m chipdeep.ops.health_check --post-deploy
4. 根据健康检查退出码：成功→飞书「部署成功」；失败→飞书「部署失败」+ 回滚（docker compose up -d 上一镜像）
```

> 回滚策略：`deploy.sh` 记录当前镜像 ID，若新镜像健康检查失败，`docker compose up -d` 回退到旧镜像。简单可靠。

### 4.4 密钥管理（GitHub Secrets）
| Secret 名 | 用途 | 配置位置 |
|:--|:--|:--|
| `TUSHARE_TOKEN` | VM 上扫描取数；CI 中可选注入（测试默认不需要） | GitHub 仓库 Settings → Secrets |
| `VM_HOST` | VM 公网 IP | 同上 |
| `VM_USER` | SSH 用户名（如 `root` 或 `ubuntu`） | 同上 |
| `VM_SSH_KEY` | SSH 私钥（**对应 VM 上已加入 authorized_keys 的公钥**） | 同上 |
| `FEISHU_WEBHOOK` | 飞书机器人 webhook URL（含签名密钥） | 同上 |
| `FEISHU_SECRET` | 飞书机器人签名密钥（如开启签名校验） | 同上 |

> ⚠️ VM 上的 `.env` 由 `bootstrap_vm.sh` 从 GitHub Secrets 生成，**永不入库**。

---

## 五、运行监控方案

### 5.1 健康检查 `chipdeep/ops/health_check.py`

可独立运行，输出结构化 JSON + 人类可读摘要，退出码 0=健康 / 1=异常。被 daily cron 与 CD 调用。

检查项：

| 检查 | 内容 | 异常判定 |
|:--|:--|:--|
| **数据时效** | `raw_daily` 最新交易日 == 最近交易日（按 raw_cal） | 最新日落后 > 1 个交易日 |
| **扫描完成度** | `tech.db` / `medical.db` 的 `predictions` 含目标日数据；覆盖率 ≥ 50% 池规模 | 目标日无数据 / 覆盖率过低 |
| **DB 完整性** | `PRAGMA integrity_check` 三库均返回 `ok` | 任一库返回非 ok |
| **标签时效** | T+5/T+10 标签回填进度（若启用） | 长期未回填 |
| **磁盘** | 数据盘使用率 | > 85% 警告 / > 95% 严重 |
| **退出码** | 最近一次 daily_run 的退出码 | 非 0 |

用法：
```bash
python -m chipdeep.ops.health_check                 # 完整检查，退出码 0/1
python -m chipdeep.ops.health_check --post-deploy   # 部署后只做轻量检查（不触发扫描）
python -m chipdeep.ops.health_check --json          # 输出 JSON，便于上报
```

### 5.2 告警 `chipdeep/ops/alerts.py`

飞书自定义机器人 webhook 封装。支持：
- `send_scan_result(pool, date, written, errors, skipped)` —— 每日扫描摘要
- `send_alert(title, level, text)` —— 通用告警（info/warning/critical）
- `send_deploy(status, version, detail)` —— 部署结果

**飞书机器人创建**：群设置 → 群机器人 → 添加机器人 → 自定义机器人 → 复制 webhook。建议开启「签名校验」，把签名密钥存入 `FEISHU_SECRET`。

告警矩阵：

| 事件 | 级别 | 推送时机 |
|:--|:--|:--|
| 每日扫描完成 | info | 每日扫描结束（含 5★/4★ 数量、失败数） |
| 扫描失败 / 0 信号 | warning | 退出码 2 |
| 健康检查异常 | critical | 数据过期 / DB 损坏 / 磁盘满 |
| 部署成功 | info | CD 完成 |
| 部署失败 | critical | CD 健康检查未过 |
| 备份失败 | critical | 每日备份失败 |

### 5.3 监控频率
- 每日 16:35 扫描 → 结束即推送结果 + 健康检查。
- 健康检查额外在每日 09:00 跑一次（确保非交易日也能发现数据盘/DB 问题）。
- 不引入 Prometheus/Grafana（对单管道过重）；如需可视化，后续可把 health_check 的 JSON 推到飞书多维表格或简单仪表盘。

---

## 六、运行管理

### 6.1 备份 `chipdeep/ops/backup.py`
- 每日 02:00（非交易时段）把 `data/*.db` 复制到 `backups/YYYYMMDD/`，保留最近 14 份。
- 备份前对 SQLite 做 `PRAGMA wal_checkpoint(TRUNCATE)` 确保一致性。
- 可选：设置 `OSS_ENDPOINT / OSS_BUCKET / OSS_AK / OSS_SK` 环境变量后，自动上传到阿里云 OSS / 腾讯云 COS（用 `rclone` 或 boto 兼容 SDK）。**默认关闭**，开启需用户配置。
- 备份失败 → 飞书 critical 告警。

恢复：`backup.py --restore YYYYMMDD --pool tech`（文档化在 Runbook）。

### 6.2 日志
- 容器 stdout/stderr → `docker logs`，同时挂载 `./logs` 落盘。
- `daily_run.sh` 把每次扫描输出写到 `logs/daily_YYYYMMDD.log`，保留 30 天（logrotate 或脚本清理）。
- 故障排查：`docker compose logs chipdeep --tail 200`。

### 6.3 运维 Runbook
见 `docs/devops/` 下的操作场景：
- 扫描漏跑怎么办 → 手动 `docker compose exec chipdeep python run_daily.py --pool all --date YYYYMMDD`
- 数据损坏 → 从备份恢复
- 飞书不告警 → 检查 webhook 连通性 `python -m chipdeep.ops.alerts --test`
- 升级 Python 依赖 → 改 `requirements.txt` → PR → CI → CD 自动重建
- VM 迁移 → 停容器 → rsync `/data` 到新 VM → 新 VM 跑 bootstrap → 改 DNS/IP

---

## 七、可持续迭代优化机制

### 7.1 固化的迭代闭环（每个想法都走一遍）
```
想法/新因子
   │
   ▼
capacity_check.py（秒级，可执行性筛查）── 不过就停
   │ 过
   ▼
backtest_guard.py --splits auto（多切分点稳健性）── 0/N 即记录为负结论，停
   │ 过
   ▼
改代码（遵循 new_factor_guide.md）
   │
   ▼
CHIPDEEP_REQUIRE_GOLDEN=1 python tests/test_golden.py（黄金回归不可跳过）
   │ 过（如行为变更则 regen_golden --dry-run 评审后更新基线）
   ▼
PR → CI 全绿 → 合并 main → CD 自动部署 → 次日健康检查 + 飞书确认
   │
   ▼
监控：新因子上线后 1 周内关注扫描成功率与信号分布
```

### 7.2 周度质量门禁
cron 每周一 03:00 跑：
- `verify_data_quality.py`（数据体检）
- 全部测试（含 `CHIPDEEP_REQUIRE_GOLDEN=1`）
- 结果飞书推送。FAIL 即阻塞式提醒人工介入。

### 7.3 变更记录
- 每次 PR 描述必须包含：动机、行为变更、是否更新黄金基线、回测证据（若涉策略）。
- 建议在 `docs/analysis/` 持续记录分析；负结论记入 `docs/methodology/negative_results.md`。

---

## 八、安全

### 8.1 ⚠️ 最高优先级：git remote 泄露的 GitHub PAT
**现状**：本地 `git remote -v` 显示 origin URL 内嵌了一个明文 Personal Access Token（`ghp_...`）。该 token 已暴露在您的本地配置中，且若曾被推送到任何共享位置即等同于泄露。

**必须立即执行**（详见 `user_action_checklist.md` 第 0 步）：
1. 登录 GitHub → Settings → Developer settings → Personal access tokens → 找到该 token → **Revoke（撤销）**。
2. 改用 SSH 克隆（推荐）或 Git 凭据管理器，**不要再把 token 放进 remote URL**。
3. 用新方式重新设置 remote：`git remote set-url origin git@github.com:zhangguanglai/chip-deep.git`。

### 8.2 密钥纪律
- `TUSHARE_TOKEN`：仅存在于 VM 的 `.env`（不入库）和 GitHub Secrets。
- `FEISHU_WEBHOOK` / `FEISHU_SECRET`：同上。
- `tests/test_guards.py` 已有「禁止配置明文密钥」守卫，保持。
- 新增 `.env.example` 模板（占位符，无真值），`.env` 加入 `.gitignore`。

### 8.3 VM 安全
- SSH 仅密钥登录，禁用密码登录（`bootstrap_vm.sh` 会配置）。
- 安全组仅放行 22 端口且限源 IP。
- 不开放业务端口；容器不做端口映射到宿主机。
- 定期 `apt update && apt upgrade`（可纳入 bootstrap 或手动）。

---

## 九、实施路线图

| 阶段 | 内容 | 负责方 | 状态 |
|:--:|:--|:--|:--|
| **P0** | 撤销泄露 PAT + 改 SSH remote | 您 | ⏳ 待执行（最紧急） |
| **P1** | 落地 CI 增强 / CD / Docker / 监控 / 备份 / 脚本 / 文档 | 我 | ✅ 本次已完成 |
| **P2** | 创建云 VM + 配 GitHub Secrets + 跑 bootstrap | 您 | ⏳ 待执行 |
| **P3** | 迁移 1.6GB 数据上云 + 首次部署验证 + 飞书确认 | 您+我 | ⏳ 待执行 |
| **P4** | 观察 1 周：每日飞书是否准时、健康检查是否正常 | 您 | ⏳ |
| **P5（可选）** | 开启 OSS 异地备份 / 加飞书多维表格看板 | 您 | 后续 |

---

## 十、本次已落地内容清单

> 以下文件均为**新增**，不修改已有业务源码，不与您未提交的改动冲突。

| 文件 | 作用 |
|:--|:--|
| `.github/workflows/ci.yml` | 增强：+lint +密钥扫描 +镜像构建校验（保留原测试） |
| `.github/workflows/cd.yml` | 新增：push main → SSH 部署 → 健康检查 → 飞书 |
| `Dockerfile` | 容器镜像（Python 3.12-slim + 依赖 + 代码） |
| `docker-compose.yml` | 单机编排：应用 + 数据卷 + 日志卷 |
| `.dockerignore` | 排除 data/、.env、__pycache__ 等 |
| `.env.example` | 环境变量模板（无真值） |
| `chipdeep/ops/__init__.py` | 运维包 |
| `chipdeep/ops/health_check.py` | 健康检查（时效/完整性/完成度/磁盘） |
| `chipdeep/ops/alerts.py` | 飞书 webhook 告警 |
| `chipdeep/ops/backup.py` | DB 备份/恢复 |
| `scripts/bootstrap_vm.sh` | VM 一键引导（装 Docker/挂载数据盘/拉代码/写 .env） |
| `scripts/daily_run.sh` | 每日扫描 + 健康检查 + 飞书（容器内 cron 调用） |
| `scripts/migrate_data.sh` | 从本地迁移 1.6GB 数据到 VM（rsync） |
| `scripts/deploy.sh` | VM 端部署+回滚（被 CD 远程调用） |
| `scripts/setup_cron.sh` | 容器内 cron 安装与注册 |
| `docs/devops/software_engineering_plan.md` | 本文档 |
| `docs/devops/user_action_checklist.md` | 您需执行的逐步操作指引 |
| `docs/devops/ops_runbook.md` | 运维 Runbook（故障场景处置） |
| `.gitignore`（更新） | 增加 `.env` / `backups/` / `logs/` |

---

## 十一、待澄清 / 决策项

| # | 事项 | 默认处理 | 需要您确认时 |
|--:|:--|:--|:--|
| 1 | 云厂商最终选择 | 按通用 Linux + Docker 实现，阿里云优先 | 若选腾讯云/华为云/已有主机，bootstrap 同样适用，仅控制台开通步骤不同 |
| 2 | 是否开启异地备份（OSS） | 默认关闭，仅本地保留 14 份 | 决定开启时提供 OSS bucket 与密钥 |
| 3 | 扫描时间点 | 默认每个交易日 16:35 | 如需调整告知 |
| 4 | 飞书告警级别阈值 | 数据过期 >1 交易日 / 磁盘 >85% 告警 | 如需更敏感/更宽松告知 |
| 5 | 是否需要结果 Web 看板 | 默认不做，结果走飞书 + 报告文件 | 后续如需可加轻量 dashboard |

---

## 附录：关键命令速查（VM 上）

```bash
# 查看容器状态
docker compose -f /opt/chipdeep/docker-compose.yml ps

# 查看日志
docker compose -f /opt/chipdeep/docker-compose.yml logs -f --tail 100 chipdeep

# 手动补扫某日
docker compose exec chipdeep python run_daily.py --pool all --date 20261120

# 手动健康检查
docker compose exec chipdeep python -m chipdeep.ops.health_check

# 手动备份
docker compose exec chipdeep python -m chipdeep.ops.backup --run

# 测试飞书连通
docker compose exec chipdeep python -m chipdeep.ops.alerts --test

# 重启调度
docker compose restart chipdeep
```

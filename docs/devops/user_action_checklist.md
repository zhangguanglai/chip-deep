# 用户操作指引 · 需您执行的工作与逐步操作

> 配套：[`software_engineering_plan.md`](./software_engineering_plan.md)（完整方案）｜[`ops_runbook.md`](./ops_runbook.md)（故障处置）
> 我已落地的代码/配置见方案 §十。**以下 0–8 步需您执行**，按顺序进行。每步都给了可复制的命令。

---

## ⚠️ 第 0 步：处理泄露的 GitHub Token（最紧急，5 分钟）

**问题**：您本地 `git remote -v` 的 origin URL 内嵌了一个明文 Personal Access Token（`ghp_...`）。这是安全隐患，必须先处理。

1. 登录 GitHub → 右上角头像 → **Settings** → **Developer settings** → **Personal access tokens** → 找到那个 token → **Revoke / 删除**。
2. 改用 SSH（推荐）或凭据管理器，**不要再把 token 写进 remote URL**：
   ```bash
   # 生成 SSH key（如已有可跳过）
   ssh-keygen -t ed25519 -C "your_email" -f ~/.ssh/id_ed25519 -N ""
   # 把公钥加到 GitHub：Settings → SSH and GPG keys → New SSH key
   cat ~/.ssh/id_ed25519.pub
   # 改 remote 为 SSH
   git remote set-url origin git@github.com:zhangguanglai/chip-deep.git
   # 验证
   git remote -v          # 应显示 git@github.com:...，不含 token
   git fetch origin       # 应成功（首次会提示确认指纹，输 yes）
   ```
3. > Windows 用户：以上命令在 **Git Bash** 或 **WSL** 中执行（PowerShell 无原生 ssh-keygen，但 Windows 10+ 自带 `ssh-keygen.exe`，也可用）。

---

## 第 1 步：创建云 VM（推荐阿里云轻量应用服务器）

> 腾讯云轻量 / 华为云 / 已有 Linux 主机同理，只需满足「Ubuntu 22.04、能装 Docker、有数据盘」。

| 配置项 | 选择 |
|:--|:--|
| 镜像 | Ubuntu 22.04 LTS |
| 规格 | 2核 4G |
| 系统盘 | 60G |
| **数据盘** | 100G（单独挂载，存 1.6GB 数据，便于备份/扩容） |
| 地域 | 国内（华东/华北，访问 Tushare 快） |
| 带宽 | 3Mbps+ |

**安全组 / 防火墙**（关键，不暴露攻击面）：
- 入站：仅放行 **22/TCP**，来源填**您的固定公网 IP**（不知道可先填 `0.0.0.0/0` 完成部署，之后务必收窄）。
- 入站其余全部拒绝；出站全部允许。

**SSH 密钥**：创建 VM 时选择「使用密钥对」，下载私钥（如 `chipdeep-vm.pem`），本地保存好。或创建后用密码登录再改密钥。

记录：VM 的**公网 IP**（记为 `<VM_IP>`）、**登录用户名**（通常 `root` 或 `ubuntu`）。

---

## 第 2 步：创建飞书机器人（告警通道）

1. 打开飞书 → 新建一个群（或用已有群）→ 群设置 → **群机器人** → **添加机器人** → **自定义机器人**。
2. 机器人名称：`chip-deep 监控`；复制 **Webhook 地址**（形如 `https://open.feishu.cn/open-apis/bot/v2/hook/xxxxxxxx`）。
3. 安全设置：勾选**签名校验** → 复制**签名密钥**（记为 `<FEISHU_SECRET>`）。
4. 记录两个值：
   - `FEISHU_WEBHOOK` = 完整 webhook URL
   - `FEISHU_SECRET` = 签名密钥（若没勾选签名则留空）

---

## 第 3 步：配置 GitHub 仓库 Secrets

在 GitHub 仓库 `zhangguanglai/chip-deep` → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**，逐个添加：

| Secret 名 | 值 | 说明 |
|:--|:--|:--|
| `TUSHARE_TOKEN` | 您的 Tushare token | VM 取数用（积分需 ≥2000） |
| `FEISHU_WEBHOOK` | 第 2 步的 webhook URL | 告警推送 |
| `FEISHU_SECRET` | 第 2 步的签名密钥（无则填空字符串占位） | 签名校验 |
| `VM_HOST` | `<VM_IP>` | VM 公网 IP |
| `VM_USER` | `root`（或您的用户名） | SSH 用户名 |
| `VM_SSH_KEY` | VM SSH **私钥**全文（`-----BEGIN ... PRIVATE KEY-----` 到 `-----END ...-----`） | CD 部署用 |

> `VM_SSH_KEY` 是第 1 步下载的私钥内容（**不是**公钥）。Linux 查看：`cat ~/.ssh/chipdeep-vm.pem`。

---

## 第 4 步：VM 引导（装 Docker + 拉代码 + 生成配置）

1. 本地 SSH 登录 VM：
   ```bash
   ssh -i /path/to/chipdeep-vm.pem root@<VM_IP>
   ```
2. 把 bootstrap 脚本传到 VM 并执行（在 VM 上执行；密钥作为环境变量传入，不写进文件）：
   ```bash
   # 先把仓库脚本搞到 VM（bootstrap 会自己 clone，这里只需脚本本身）
   # 方式 A：本地推送脚本
   #   scp -i key.pem scripts/bootstrap_vm.sh root@<VM_IP>:/root/
   # 方式 B：VM 上直接从已 clone 的仓库拿（先 clone 一次）—— 推荐用下面一行直接拉
   curl -fsSL https://raw.githubusercontent.com/zhangguanglai/chip-deep/main/scripts/bootstrap_vm.sh -o /root/bootstrap_vm.sh
   # 如果仓库是私有的，curl 拿不到，请用 scp 从本地传：
   #   scp -i key.pem scripts/bootstrap_vm.sh root@<VM_IP>:/root/

   # 执行（替换为真实值；DATA_DISK 是您的数据盘设备名，如 /dev/vdb，没有数据盘则不填）
   TUSHARE_TOKEN=xxxx FEISHU_WEBHOOK=https://open.feishu.cn/open-apis/bot/v2/hook/xxxx \
   FEISHU_SECRET=xxxx DATA_DISK=/dev/vdb bash /root/bootstrap_vm.sh
   ```
3. 脚本会打印一个 **SSH 公钥**（`/root/.ssh/chipdeep_deploy.pub`）。复制它，到 GitHub 仓库 → **Settings** → **Deploy keys** → **Add deploy key** → 粘贴公钥，**不勾选**写权限（只读即可）→ 保存。
4. 回到 VM，**重跑一次** bootstrap（让它完成 clone）：
   ```bash
   TUSHARE_TOKEN=xxxx FEISHU_WEBHOOK=xxxx FEISHU_SECRET=xxxx DATA_DISK=/dev/vdb bash /root/bootstrap_vm.sh
   ```
   看到 `bootstrap 完成 ✅` 即成功（镜像也已构建）。

> ⚠️ 数据盘格式化：若 `DATA_DISK` 是新盘无文件系统，脚本会提示回车确认后 `mkfs.ext4`。**确认盘上无重要数据**再回车。

---

## 第 5 步：迁移本地 1.6GB 数据到 VM

在**本地**（Windows 用 Git Bash 或 WSL）执行：
```bash
# 进入项目根目录
cd /path/to/chip-deep
# 迁移（替换 VM 信息；会先做 WAL checkpoint 保证一致性，再 rsync/scp）
VM_USER=root VM_HOST=<VM_IP> bash scripts/migrate_data.sh
```
- 若提示 `rsync 未找到，使用 scp`：1.6GB 传输请勿中断（rsync 支持断点续传，scp 不支持；推荐装 rsync：Git Bash 可用 `winget install rsync` 或用 WSL）。
- 传输完成会自动远程校验行数，应显示 `raw_daily rows: 167866`、`tech pred rows: 28542`、`medical pred rows: 48845`（与本地一致）。

> Windows 无 bash 的替代：先在本地 PowerShell 跑 checkpoint，再 scp：
> ```powershell
> cd d:\MyWorkspace\chip-deep
> python -c "import sqlite3;[sqlite3.connect(f'data/{d}.db').execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchall() for d in ['raw_data','tech','medical']];print('checkpoint done')"
> scp data\raw_data.db data\tech.db data\medical.db root@<VM_IP>:/data/chipdeep/data/
> ```

---

## 第 6 步：启动容器 + 验证

在 VM 上：
```bash
cd /opt/chipdeep
docker compose up -d
docker compose ps                 # 应显示 chipdeep  running (healthy)
```

验证三连：
```bash
# 1) 飞书通道（应在飞书群收到测试消息）
docker compose exec -T chipdeep python -m chipdeep.ops.alerts --test

# 2) 健康检查（数据刚迁移，应显示数据时效到迁移日；返回 0 或 1 皆可，关键是不报错）
docker compose exec -T chipdeep python -m chipdeep.ops.health_check

# 3) 日志确认 cron 已启动
docker compose logs --tail 30 chipdeep
```

---

## 第 7 步：触发首次 CD，验证端到端

1. 本地提交并推送（让 CI/CD 跑起来）：
   ```bash
   git add -A
   git commit -m "devops: 建立 CI/CD + 云端部署 + 运行监控/告警/备份"
   git push origin main
   ```
2. 到 GitHub 仓库 → **Actions** 查看：
   - `CI` 工作流应三个 job 全绿（tests / lint / docker）。
   - `CD` 工作流应触发 → SSH 部署 → 飞书群收到「✅ chip-deep 部署成功」。
3. 若 `CD` 失败：看 Actions 日志。常见原因：`VM_SSH_KEY` 未加 Deploy key、安全组未放行 22、VM 上 `/opt/chipdeep` 不存在（bootstrap 没成功）。

> 💡 建议在 GitHub 仓库 → Settings → Branches 给 `main` 开**分支保护**：要求 CI 通过才能合并、禁止直接 push。

---

## 第 8 步：观察 1 周（确认无人值守运行）

| 检查项 | 预期 | 在哪看 |
|:--|:--|:--|
| 交易日 16:35 后飞书收到扫描摘要 | 有 ✅ 消息，含 5★/4★ 数量 | 飞书群 |
| 每日 09:00 无异常告警 | 没有 🚨 消息（健康即静默） | 飞书群 |
| 每日 02:00 备份 | `/data/chipdeep/backups/` 下有新目录 | VM 上 `ls /data/chipdeep/backups` |
| 容器持续运行 | `docker compose ps` 显示 healthy | VM |
| 磁盘未暴涨 | `df -h /data` 使用率 < 85% | VM |

一周内一切正常 → 工程体系建成。

---

## 可选：开启异地备份（OSS）

1. 阿里云创建 OSS Bucket（私有），获取 `Endpoint` / `Bucket` / `AccessKey`。
2. 在 VM 的 `/opt/chipdeep/.env` 追加：
   ```
   OSS_ENDPOINT=https://oss-cn-hangzhou.aliyuncs.com
   OSS_BUCKET=your-bucket
   OSS_AK=your-access-key-id
   OSS_SK=your-access-key-secret
   ```
3. 容器内需 boto3：在 `Dockerfile` 的 `pip install` 后加 `&& pip install boto3`（改后提交，CD 自动重建），或临时 `docker compose exec chipdeep pip install boto3`。
4. `docker compose exec -T chipdeep python -m chipdeep.ops.backup --run` 测试，检查 bucket 是否有 `chipdeep/<时间戳>/`。

---

## 回滚与卸载

**代码回滚**（部署后出问题）：
```bash
cd /opt/chipdeep
git log --oneline -5                          # 找到上一版 commit
git reset --hard <上一版commit>
docker compose build chipdeep && docker compose up -d
```
CD 的 `deploy.sh` 在健康检查失败时已**自动回滚**到上一镜像，通常无需手动。

**数据恢复**（从备份）：
```bash
docker compose exec -T chipdeep python -m chipdeep.ops.backup --list
docker compose stop chipdeep
docker compose exec -T chipdeep python -m chipdeep.ops.backup --restore 20261120 --pool all
docker compose start chipdeep
```

**完全卸载**：
```bash
cd /opt/chipdeep && docker compose down -v   # 删容器（数据卷 /data 不受影响）
# 数据保留在 /data/chipdeep；要彻底清除再 rm -rf /data/chipdeep /opt/chipdeep
```

---

## 常见问题速查

| 现象 | 原因 | 处理 |
|:--|:--|:--|
| CD 部署连不上 VM | 安全组没放行 22 / VM_SSH_KEY 不对 | 检查安全组来源 IP；确认私钥全文粘进 Secret |
| 飞书收不到消息 | webhook 错 / 签名密钥错 | `docker compose exec chipdeep python -m chipdeep.ops.alerts --test` 看返回 |
| 扫描 0 信号且告警 | 非交易日误判 / 数据未迁移 | 确认 `--date` 是交易日；确认数据已迁移到 `/data/chipdeep/data` |
| `TUSHARE_TOKEN` 频率超限 | 同时多处跑扫描 | 只在 VM 跑；本地停掉定时任务 |
| 容器反复重启 | entrypoint/cron 报错 | `docker compose logs chipdeep` 看堆栈 |

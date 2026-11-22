# 运维 Runbook · chip-deep 故障处置

> 日常操作命令见 `software_engineering_plan.md` 附录。本文档只覆盖**异常场景**的标准处置流程。
> 所有命令默认在 VM 上 `/opt/chipdeep` 目录执行（除非注明）。

---

## 1. 飞书告警总览

| 告警 | 级别 | 触发 | 处置章节 |
|:--|:--|:--|:--|
| 每日扫描完成 | info | 16:35 cron | 正常，无需处理 |
| 扫描有失败标的 / 0 信号 | warn | daily_run 退出码 2 | §2 |
| 健康检查异常 | critical | daily 后 / 09:00 巡检 | §3 |
| 部署成功 | info | CD 完成 | 无需处理 |
| 部署失败 | critical | CD 健康检查未过 | §4 |
| 备份上传失败 | critical | 02:00 备份 | §5 |

---

## 2. 扫描出现失败标的 / 0 信号

**现象**：飞书 16:35 消息显示「失败 N 只」或「0 信号」，或当日无扫描消息。

**排查**：
```bash
# 看当日日志
docker compose exec -T chipdeep ls -lh /app/logs/
docker compose exec -T chipdeep tail -80 /app/logs/daily_$(date +%Y%m%d).log
```

**常见原因与处置**：
- **Tushare 频率/权限超限**：日志含 `每分钟最多访问该接口 200 次` 或 `抱歉，您没有访问该接口的权限`。
  - 处置：确认 `TUSHARE_TOKEN` 积分 ≥2000（cyq_chips/cyq_perf 需要）；若多个进程同时取数会触发限流，确保只在 VM 跑。补跑：`docker compose exec -T chipdeep python run_daily.py --pool all --date <日期>`。
- **0 信号但非故障**：可能是节假日（daily.py 应已跳过）。确认：`python -c "import sqlite3;print(sqlite3.connect('/app/data/raw_data.db').execute('select is_open from raw_cal where cal_date=?',('$(date +%Y%m%d)',)).fetchone())"` —— 返回 `(0,)` 即休市，正常。
- **数据未迁移/路径错**：`ls /app/data/` 应有 `raw_data.db tech.db medical.db`；没有则检查 `docker-compose.yml` 的 `DATA_DIR_HOST` 与 `.env`。
- **某标的持续失败**：看日志中失败的 ts_code，单独复跑 `python run_daily.py --pool tech --codes 600519.SH --date <日期>` 定位（需先排除单标的数据问题）。

---

## 3. 健康检查异常（🚨）

飞书消息会列出失败检查项。对照处置：

| 失败项 | 含义 | 处置 |
|:--|:--|:--|
| `raw_freshness` | raw_daily 落后于最近交易日 | 手动补数据：`python run_daily.py --pool tech --date <最新交易日>`（会触发 ensure_raw_data 下载）；若 Tushare 不可达，等网络恢复 |
| `tech_scan` / `medical_scan` | predictions 缺当日数据 | 补扫：`python run_daily.py --pool all --date <日期>`；若覆盖率 < 50%，看日志是否大量失败（见 §2） |
| `*_integrity` | DB 损坏（quick_check 非 ok） | **立即恢复备份**：`docker compose stop chipdeep` → `python -m chipdeep.ops.backup --restore <日期> --pool <池>` → `docker compose start chipdeep`；若备份也坏，从 VM 快照恢复磁盘 |
| `disk` | 数据盘 > 85% | 清理：`python -m chipdeep.ops.backup --list` 删旧备份；扩容数据盘（阿里云控制台扩容后 `growpart` + `resize2fs`）；检查 `raw_data.db` 是否异常膨胀 |
| `import` | chipdeep 导入失败 | 镜像构建可能缺依赖；`docker compose build chipdeep && docker compose up -d` 重建 |

**手动健康检查**：`docker compose exec -T chipdeep python -m chipdeep.ops.health_check`

---

## 4. 部署失败（CD 回滚后）

**现象**：飞书「🚨 部署失败」，deploy.sh 已自动回滚到上一镜像。

**排查**：
```bash
# 看 CD Actions 日志（GitHub → Actions → CD run）确认失败阶段：build / up / health
# VM 上看容器状态
docker compose ps
docker compose logs --tail 100 chipdeep
```

**处置**：
- **build 失败**：通常是 `requirements.txt` 新增依赖装不上或 Dockerfile 改动。本地复现 `docker build -t chipdeep:test .`，修好后重推。
- **up 失败 / 容器起不来**：看 `docker compose logs` 堆栈，常见为 `.env` 缺变量或挂载路径不存在。修复 `.env` 后 `docker compose up -d`。
- **健康检查失败但容器在跑**：新代码引入问题。先确认回滚生效（`docker compose ps` 正常、飞书恢复正常），再在本地定位问题，修复后重新发版。
- **回滚也失败**：手动指定上一镜像：
  ```bash
  docker images | grep chipdeep        # 找旧镜像 ID
  docker tag <旧镜像ID> chipdeep:latest
  docker compose up -d
  ```

---

## 5. 备份失败

**现象**：02:00 后飞书「🚨 备份上传失败」或 `backups/` 无新目录。

**排查**：
```bash
docker compose exec -T chipdeep tail -50 /app/logs/backup.log
docker compose exec -T chipdeep python -m chipdeep.ops.backup --list
```

**处置**：
- **本地备份失败**：磁盘满（见 §3 disk）或文件被锁（有扫描在写）。等扫描结束后手动 `python -m chipdeep.ops.backup --run`。
- **OSS 上传失败**：检查 `.env` 的 `OSS_*` 配置、网络、bucket 权限。未配置 OSS 属正常（仅本地备份），不会告警。
- **备份保留份数不足**：`BACKUP_KEEP` 默认 14；调大需改 `.env` 并重启容器。

---

## 6. 数据恢复（完整流程）

当 DB 损坏 / 误删 / 误改时：

```bash
cd /opt/chipdeep
# 1. 停掉容器（停止写库）
docker compose stop chipdeep

# 2. 看可用备份
docker compose run --rm --no-deps chipdeep python -m chipdeep.ops.backup --list

# 3. 恢复（--pool all 恢复三库；也可 tech/medical/raw 单独恢复）
docker compose run --rm --no-deps -v /data/chipdeep/data:/app/data \
  chipdeep python -m chipdeep.ops.backup --restore 20261120 --pool all

# 4. 重启
docker compose start chipdeep
# 5. 验证
docker compose exec -T chipdeep python -m chipdeep.ops.health_check
```

> 若备份目录本身丢失，用**云盘快照**恢复整个 `/data`（阿里云控制台 → 云盘 → 从快照创建云盘 → 挂载）。

---

## 7. VM 迁移 / 换机器

1. 旧 VM：`docker compose stop chipdeep`，`rsync -avz /data/chipdeep/ root@<新VM>:/data/chipdeep/`。
2. 新 VM：跑 `bootstrap_vm.sh`（数据盘选已有数据的盘，跳过格式化；或先迁数据再 bootstrap）。
3. 新 VM 改 `deploy.sh` 的路径不变（仍是 `/opt/chipdeep`）。
4. 更新 GitHub Secret `VM_HOST` 为新 IP；更新 `VM_SSH_KEY`（新 VM 的私钥）。
5. `docker compose up -d`，验证飞书 `--test`。

---

## 8. 依赖 / 版本升级

- **改 `requirements.txt`**：提交 → CI 构建校验 → 合并 → CD 自动重建镜像。无需登 VM。
- **改 `Dockerfile`**（如加系统依赖）：同上，CD 重建。
- **Python 大版本升级**：改 `Dockerfile` 的 `FROM python:3.x`，本地跑全测试确认通过后再推。

---

## 9. 紧急静默 / 暂停自动扫描

如需临时停止每日自动扫描（如维护 Tushare 账号）：
```bash
# 注释掉 crontab 中的扫描行并重载
docker compose exec chipdeep sed -i 's|^35 16|#35 16|' /etc/cron.d/chipdeep
docker compose exec chipdeep cron reload   # 或重启容器
# 恢复
docker compose exec chipdeep sed -i 's|^#35 16|35 16|' /etc/cron.d/chipdeep
docker compose restart chipdeep
```
或直接 `docker compose stop chipdeep`（容器停则 cron 停，但健康检查/备份也停）。

---

## 关键文件索引

| 文件 | 位置 |
|:--|:--|
| 健康检查 | `chipdeep/ops/health_check.py` |
| 飞书告警 | `chipdeep/ops/alerts.py` |
| 备份/恢复 | `chipdeep/ops/backup.py` |
| 每日编排 | `chipdeep/ops/daily.py` |
| 部署+回滚 | `scripts/deploy.sh` |
| VM 引导 | `scripts/bootstrap_vm.sh` |
| 数据迁移 | `scripts/migrate_data.sh` |
| crontab | `scripts/setup_cron.sh` |
| 环境变量模板 | `.env.example` |

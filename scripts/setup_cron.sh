#!/usr/bin/env bash
# 注册定时任务到 /etc/cron.d/chipdeep（容器内）。由 entrypoint.sh 调用。
set -e

cat > /etc/cron.d/chipdeep <<'CRON'
SHELL=/bin/bash
PATH=/usr/local/bin:/usr/bin:/bin

# 周一至周五 16:35 扫描两池 + 健康检查 + 飞书（节假日由 daily.py 自动识别并跳过）
35 16 * * 1-5 root . /etc/chipdeep.env; /app/scripts/daily_run.sh >> /app/logs/cron.log 2>&1

# 每日 02:00 备份（保留 14 份，见 BACKUP_KEEP）
0 2 * * * root . /etc/chipdeep.env; cd /app && python -m chipdeep.ops.backup --run >> /app/logs/backup.log 2>&1

# 每日 09:00 健康巡检（含非交易日，发现磁盘/DB 问题即告警）
0 9 * * * root . /etc/chipdeep.env; cd /app && python -m chipdeep.ops.health_check >> /app/logs/health.log 2>&1 || python -m chipdeep.ops.alerts --text "🚨 健康检查异常（09:00 巡检），详见 /app/logs/health.log"

# 每周一 03:00 周度数据质量门禁
0 3 * * 1 root . /etc/chipdeep.env; cd /app && python -m chipdeep.tools.verify_data_quality > /app/logs/weekly_$(date +\%Y\%m\%d).log 2>&1 || python -m chipdeep.ops.alerts --text "⚠️ 周度数据质量门禁未通过，详见 /app/logs/weekly_*.log"
CRON

chmod 0644 /etc/cron.d/chipdeep
touch /app/logs/cron.log /app/logs/backup.log /app/logs/health.log
echo "[setup_cron] installed /etc/cron.d/chipdeep"

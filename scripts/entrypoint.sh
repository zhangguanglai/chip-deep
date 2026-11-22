#!/usr/bin/env bash
# 容器入口：导出环境变量给 cron（cron 不继承 compose 环境）→ 注册 crontab → 前台运行 cron
set -e

env | grep -E '^(TUSHARE_TOKEN|FEISHU_WEBHOOK|FEISHU_SECRET|LOG_DIR|BACKUP_|OSS_|CHIPDEEP_|TZ)' \
    > /etc/chipdeep.env 2>/dev/null || true
chmod 0600 /etc/chipdeep.env 2>/dev/null || true

/app/scripts/setup_cron.sh
mkdir -p /app/logs /app/backups

echo "[entrypoint] $(date -Iseconds) cron starting; env exported to /etc/chipdeep.env"
exec cron -f

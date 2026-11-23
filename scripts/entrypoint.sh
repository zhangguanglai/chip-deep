#!/usr/bin/env bash
# 容器入口：导出环境变量给 cron（cron 不继承 compose 环境）→ 注册 crontab → 前台运行 cron
set -e

# 生成可被 cron 子进程继承的环境文件：
# cron 环境极简，crontab 里 `. /etc/chipdeep.env` 后，未 export 的变量不会传给子进程（python 等），
# 导致日扫拿不到 TUSHARE_TOKEN 而 api init error。用 set -a 让后续赋值自动 export，
# set +a 收尾，无需逐行加 export、也能兼容含特殊字符的值。
{
  echo "set -a"
  env | grep -E '^(TUSHARE_TOKEN|FEISHU_WEBHOOK|FEISHU_SECRET|LOG_DIR|BACKUP_|OSS_|CHIPDEEP_|TZ)'
  echo "set +a"
} > /etc/chipdeep.env 2>/dev/null || true
chmod 0600 /etc/chipdeep.env 2>/dev/null || true

/app/scripts/setup_cron.sh
mkdir -p /app/logs /app/backups

echo "[entrypoint] $(date -Iseconds) cron starting; env exported to /etc/chipdeep.env"
exec cron -f

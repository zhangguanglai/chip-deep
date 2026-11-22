#!/usr/bin/env bash
# 每日扫描入口（被 cron 调用）：扫描 → 健康检查 → 飞书告警 → 写日志
set -uo pipefail
cd /app || cd "$(dirname "$0")/.."
exec python -m chipdeep.ops.daily "$@"

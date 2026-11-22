#!/usr/bin/env bash
# VM 端部署 + 健康检查 + 失败回滚。由 GitHub Actions CD 经 SSH 调用，也可手动执行。
# 退出码：0=成功 1=失败（已回滚）
set -uo pipefail
cd /opt/chipdeep || { echo "[deploy] repo not found at /opt/chipdeep"; exit 1; }

# 记录当前镜像，供失败回滚
PREV_IMAGE=$(docker inspect --format='{{.Image}}' chipdeep 2>/dev/null || true)
echo "[deploy] prev image: ${PREV_IMAGE:-none}"

echo "[deploy] pull latest main..."
git fetch --depth 1 origin main
git reset --hard origin/main

echo "[deploy] build image..."
if ! docker compose build chipdeep; then
  echo "[deploy] BUILD FAILED"
  exit 1
fi

echo "[deploy] recreate container..."
if ! docker compose up -d chipdeep; then
  echo "[deploy] UP FAILED, rolling back..."
  if [ -n "$PREV_IMAGE" ]; then docker tag "$PREV_IMAGE" chipdeep:latest 2>/dev/null || true; docker compose up -d chipdeep || true; fi
  exit 1
fi

sleep 10
echo "[deploy] post-deploy health check..."
if docker compose exec -T chipdeep python -m chipdeep.ops.health_check --post-deploy; then
  VER=$(docker compose exec -T chipdeep python -c "import chipdeep;print(chipdeep.__version__)" 2>/dev/null | tr -d '\r')
  echo "[deploy] SUCCESS version=${VER:-unknown}"
  exit 0
else
  echo "[deploy] HEALTH CHECK FAILED, rolling back..."
  if [ -n "$PREV_IMAGE" ]; then
    docker tag "$PREV_IMAGE" chipdeep:latest 2>/dev/null || true
    docker compose up -d chipdeep || true
  fi
  exit 1
fi

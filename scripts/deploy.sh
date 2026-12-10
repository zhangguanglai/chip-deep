#!/usr/bin/env bash
# VM 端部署 + 健康检查 + 失败回滚。由 GitHub Actions CD 经 SSH 调用，也可手动执行。
#
# 用法：
#   bash scripts/deploy.sh              # 完整部署（CD 无参调用路径，行为保持不变）
#   bash scripts/deploy.sh --dry-run    # 只打印执行计划，不执行任何 git/docker/health_check
#   bash scripts/deploy.sh --help
#
# 退出码：
#   0  部署成功，或幂等 no-op（目标 SHA == 已部署 SHA 且容器健康）
#   1  部署失败但已回滚成功（构建失败时容器未替换，旧版本仍在运行）
#   2  参数错误
#   3  部署互斥锁不可用 / 等待超时（另一个部署正在进行）
#   4  回滚失败（无显式旧镜像引用 / 替换失败 / 回滚后健康检查仍失败），需人工介入
#
# 可选环境变量（默认值保持生产与 CD 兼容；测试/演练可覆盖）：
#   DEPLOY_ROOT             仓库根目录                 默认 /opt/chipdeep
#   DEPLOY_LOCK_FILE        互斥锁文件                 默认 /var/lock/chipdeep-deploy.lock
#   DEPLOY_LOCK_WAIT        等锁超时秒数               默认 60
#   DEPLOY_STATE_DIR        部署状态目录（记录已部署 SHA） 默认 /var/lib/chipdeep
#   DEPLOY_HEALTH_TRIES     部署后健康检查尝试次数     默认 3
#   DEPLOY_SETTLE_SECONDS   重建后首次检查前的等待秒数 默认 10
#   DEPLOY_HEALTH_INTERVAL  健康检查重试间隔秒数       默认 10
set -euo pipefail

SERVICE="chipdeep"
IMAGE_TAG="chipdeep:latest"
DEPLOY_ROOT="${DEPLOY_ROOT:-/opt/chipdeep}"
LOCK_FILE="${DEPLOY_LOCK_FILE:-/var/lock/chipdeep-deploy.lock}"
LOCK_WAIT="${DEPLOY_LOCK_WAIT:-60}"
STATE_DIR="${DEPLOY_STATE_DIR:-/var/lib/chipdeep}"
HEALTH_TRIES="${DEPLOY_HEALTH_TRIES:-3}"
SETTLE_SECONDS="${DEPLOY_SETTLE_SECONDS:-10}"
HEALTH_INTERVAL="${DEPLOY_HEALTH_INTERVAL:-10}"
STATE_SHA_FILE="${STATE_DIR}/deployed_sha"

usage() {
  cat <<'EOF'
用法：bash scripts/deploy.sh [--dry-run | --help]
  （无参数）   完整部署：拉取 main → 构建镜像 → 重建容器 → 健康检查（失败自动回滚）
  --dry-run    只打印将执行的 git/docker/health_check 计划，不做任何副作用
  --help       打印本帮助

退出码：0 成功/no-op  1 部署失败已回滚  2 参数错误  3 锁超时  4 回滚失败（需人工）
EOF
}

# 容器内轻量健康检查（与 docker-compose.yml healthcheck 同一入口）。
health_check() {
  docker compose exec -T "$SERVICE" python -m chipdeep.ops.health_check --post-deploy
}

# 最多尝试 HEALTH_TRIES 次；两次之间等待 HEALTH_INTERVAL 秒。
wait_healthy() {
  local i=1
  while [ "$i" -le "$HEALTH_TRIES" ]; do
    if health_check; then
      return 0
    fi
    if [ "$i" -lt "$HEALTH_TRIES" ]; then
      echo "[deploy] health check attempt ${i}/${HEALTH_TRIES} failed, retry in ${HEALTH_INTERVAL}s" >&2
      sleep "$HEALTH_INTERVAL"
    fi
    i=$((i + 1))
  done
  return 1
}

# 记录已部署 SHA，供下次幂等判断；状态目录不可写只告警，不影响本次部署结果。
write_state() {
  local sha="$1"
  if ! mkdir -p "$STATE_DIR" 2>/dev/null; then
    echo "[deploy] WARN: cannot create state dir ${STATE_DIR}; idempotency check disabled next run" >&2
    return 0
  fi
  if ! printf '%s\n' "$sha" > "$STATE_SHA_FILE" 2>/dev/null; then
    echo "[deploy] WARN: cannot write ${STATE_SHA_FILE}; idempotency check disabled next run" >&2
  fi
  return 0
}

# 正常退出时显式关闭锁 fd；进程退出也会自动释放 flock，这里只是让释放点更明确。
release_lock() {
  exec 9>&- 2>/dev/null || true
}

# 回滚到显式旧镜像引用（prev_ref 是 chipdeep:prev-<UTC> tag 或 sha256: 镜像 ID）。
# 任一步失败都返回非 0（4），绝不吞错；回滚后必须再次健康检查通过才算成功。
rollback() {
  local prev_ref="${1:-}"
  local prev_sha="${2:-}"

  if [ -z "$prev_ref" ]; then
    echo "[deploy] ROLLBACK FAILED: no explicit previous image reference (no tag/digest recorded)" >&2
    return 4
  fi

  echo "[deploy] rollback -> ${prev_ref}" >&2
  if ! docker tag "$prev_ref" "$IMAGE_TAG"; then
    echo "[deploy] ROLLBACK FAILED: docker tag ${prev_ref} ${IMAGE_TAG}" >&2
    return 4
  fi
  # 必须 --force-recreate：compose 配置未变时 up -d 不会替换容器，回滚会“成功”但仍在跑坏镜像。
  if ! docker compose up -d --force-recreate "$SERVICE"; then
    echo "[deploy] ROLLBACK FAILED: docker compose up -d --force-recreate ${SERVICE}" >&2
    return 4
  fi

  sleep "$SETTLE_SECONDS"
  if ! wait_healthy; then
    echo "[deploy] ROLLBACK FAILED: health check still failing after rollback" >&2
    return 4
  fi

  if [ -n "$prev_sha" ]; then
    write_state "$prev_sha"
  fi
  echo "[deploy] ROLLBACK OK: restored ${prev_ref}" >&2
  return 0
}

# --- 参数解析：必须位于任何副作用（cd / flock / git / docker）之前 ---
DRY_RUN=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    --help|-h) usage; exit 0 ;;
    *)
      echo "[deploy] unknown argument: ${arg}" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [ "$DRY_RUN" -eq 1 ]; then
  cat <<EOF
[deploy] DRY-RUN plan (print only; no git/docker/flock/health_check command will run)
  1) acquire mutex: flock -w ${LOCK_WAIT} ${LOCK_FILE} -> exit 3 on timeout
  2) record previous image: docker inspect --format='{{.Image}}' ${SERVICE}
     -> docker tag <prev-image-id> chipdeep:prev-<UTC> (explicit rollback reference)
  3) update code: git fetch --depth 1 origin main && git reset --hard origin/main
     (repo: ${DEPLOY_ROOT})
  4) idempotency: if target SHA == ${STATE_SHA_FILE} and container is running and healthy
     -> no-op, exit 0
  5) build image: docker compose build ${SERVICE}
  6) recreate container: docker compose up -d --force-recreate ${SERVICE}
  7) post-deploy health check: docker compose exec -T ${SERVICE} python -m chipdeep.ops.health_check --post-deploy
     (up to ${HEALTH_TRIES} attempts, ${HEALTH_INTERVAL}s apart)
  8) on failure rollback: docker tag chipdeep:prev-<UTC> ${IMAGE_TAG}
     && docker compose up -d --force-recreate ${SERVICE} -> health check again
  9) exit codes: 0 success/no-op, 1 deploy failed & rolled back, 2 bad args,
     exit 3 lock timeout, exit 4 rollback failed (human needed)
EOF
  exit 0
fi

if ! command -v flock >/dev/null 2>&1; then
  echo "[deploy] flock not found (util-linux); cannot guarantee deploy mutual exclusion" >&2
  exit 3
fi

cd "$DEPLOY_ROOT" || {
  echo "[deploy] repo not found at ${DEPLOY_ROOT}"
  exit 1
}

# 有上限的阻塞等锁：CD 的 workflow concurrency 只串行 workflow，手动 ssh 执行仍可能并发。
if ! : >>"$LOCK_FILE" 2>/dev/null; then
  echo "[deploy] cannot open lock file ${LOCK_FILE} (override with DEPLOY_LOCK_FILE)" >&2
  exit 3
fi
exec 9>>"$LOCK_FILE"
if ! flock -w "$LOCK_WAIT" 9; then
  echo "[deploy] another deploy is running (lock ${LOCK_FILE}, waited ${LOCK_WAIT}s), aborting" >&2
  exit 3
fi
trap release_lock EXIT
echo "[deploy] lock acquired: ${LOCK_FILE}"

# 部署状态目录只影响幂等判断，创建失败不阻断部署。
mkdir -p "$STATE_DIR" 2>/dev/null || true

echo "[deploy] pull latest main..."
if ! git fetch --depth 1 origin main; then
  echo "[deploy] git fetch failed; running container left untouched" >&2
  exit 1
fi
if ! git reset --hard origin/main; then
  echo "[deploy] git reset failed; running container left untouched" >&2
  exit 1
fi
TARGET_SHA="$(git rev-parse HEAD)"
echo "[deploy] target sha: ${TARGET_SHA}"

PREV_SHA=""
if [ -r "$STATE_SHA_FILE" ]; then
  PREV_SHA="$(tr -d '[:space:]' < "$STATE_SHA_FILE")"
fi

# 幂等：同一 commit 且容器在跑且健康 → no-op，不重建容器。
if [ -n "$PREV_SHA" ] && [ "$PREV_SHA" = "$TARGET_SHA" ]; then
  RUNNING_ID="$(docker compose ps --status running --quiet "$SERVICE" 2>/dev/null || true)"
  if [ -n "$RUNNING_ID" ]; then
    echo "[deploy] already at ${TARGET_SHA}; verifying health before no-op..."
    if wait_healthy; then
      echo "[deploy] no-op: already at ${TARGET_SHA} and healthy"
      exit 0
    fi
    echo "[deploy] container running but unhealthy; continue full deploy" >&2
  else
    echo "[deploy] container not running; continue full deploy" >&2
  fi
fi

# 记录旧镜像并打上显式 tag，作为可验证回滚的引用（禁止只依赖浮动的 latest）。
PREV_IMAGE_ID="$(docker inspect --format='{{.Image}}' "$SERVICE" 2>/dev/null || true)"
PREV_REF=""
if [ -n "$PREV_IMAGE_ID" ]; then
  PREV_REF="chipdeep:prev-$(date -u +%Y%m%dT%H%M%SZ)"
  if docker tag "$PREV_IMAGE_ID" "$PREV_REF"; then
    echo "[deploy] previous image ${PREV_IMAGE_ID} tagged as ${PREV_REF}"
  else
    echo "[deploy] WARN: cannot tag previous image; rollback will use image id ${PREV_IMAGE_ID}" >&2
    PREV_REF="$PREV_IMAGE_ID"
  fi
else
  echo "[deploy] no running previous image (first deploy); rollback target unavailable"
fi

echo "[deploy] build image..."
if ! docker compose build "$SERVICE"; then
  echo "[deploy] BUILD FAILED (container not replaced, previous version still running)" >&2
  exit 1
fi

echo "[deploy] recreate container..."
if ! docker compose up -d --force-recreate "$SERVICE"; then
  echo "[deploy] UP FAILED, rolling back..." >&2
  if rollback "$PREV_REF" "$PREV_SHA"; then
    exit 1
  fi
  exit 4
fi

echo "[deploy] waiting ${SETTLE_SECONDS}s before post-deploy health check..."
sleep "$SETTLE_SECONDS"

if wait_healthy; then
  VER="$(docker compose exec -T "$SERVICE" python -c "import chipdeep;print(chipdeep.__version__)" 2>/dev/null | tr -d '\r' || true)"
  write_state "$TARGET_SHA"
  echo "[deploy] SUCCESS version=${VER:-unknown} sha=${TARGET_SHA}"
  exit 0
fi

echo "[deploy] HEALTH CHECK FAILED, rolling back..." >&2
if rollback "$PREV_REF" "$PREV_SHA"; then
  exit 1
fi
exit 4

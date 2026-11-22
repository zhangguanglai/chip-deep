#!/usr/bin/env bash
# chip-deep VM 一键引导 —— 在新 Linux VM 上以 root 运行（Ubuntu/Debian 系）。
#
# 职责：装 Docker → 挂数据盘 → 生成 SSH deploy key → 拉代码 → 写 .env → 首次构建镜像。
# 不会启动容器（等数据迁移完成后再 docker compose up -d）。
#
# 用法（把密钥作为环境变量传入，勿写进脚本）：
#   TUSHARE_TOKEN=xxx FEISHU_WEBHOOK=yyy FEISHU_SECRET=zzz \
#     DATA_DISK=/dev/vdb bash bootstrap_vm.sh
#
# 前置：若仓库为私有，运行后会打印 SSH deploy key 公钥，请加到 GitHub 仓库
#       Settings → Deploy keys（只读），再重跑本脚本即可完成 clone。
set -euo pipefail

: "${TUSHARE_TOKEN:?需设置 TUSHARE_TOKEN}"
: "${FEISHU_WEBHOOK:?需设置 FEISHU_WEBHOOK}"
DATA_DISK="${DATA_DISK:-}"
APP_HOME=/opt/chipdeep
REPO_URL="${REPO_URL:-git@github.com:zhangguanglai/chip-deep.git}"
DEPLOY_KEY=/root/.ssh/chipdeep_deploy

echo "==> [1/5] 安装 Docker"
if ! command -v docker >/dev/null 2>&1; then
  apt-get update
  apt-get install -y ca-certificates curl gnupg lsb-release openssh-client git
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://mirrors.aliyun.com/docker-ce/linux/ubuntu/gpg | gpg --batch --no-tty --dearmor -o /etc/apt/keyrings/docker.gpg
  chmod a+r /etc/apt/keyrings/docker.gpg
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://mirrors.aliyun.com/docker-ce/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" > /etc/apt/sources.list.d/docker.list
  apt-get update
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
fi
docker --version
docker compose version

echo "==> [2/5] 挂载数据盘到 /data（仅当提供 DATA_DISK 且为块设备）"
mkdir -p /data
if [ -n "$DATA_DISK" ] && [ -b "$DATA_DISK" ]; then
  if ! mount | grep -q ' /data '; then
    if ! blkid "$DATA_DISK" >/dev/null 2>&1; then
      echo "!!! 将格式化 $DATA_DISK（当前无文件系统）。如需保留数据请 Ctrl+C，否则回车继续："
      read -r _
      mkfs.ext4 -F "$DATA_DISK"
    fi
    UUID=$(blkid -s UUID -o value "$DATA_DISK")
    echo "UUID=$UUID /data ext4 defaults,nofail 0 2" >> /etc/fstab
    mount /data
  fi
  echo "    /data 已挂载：$(df -h /data | tail -1)"
fi

echo "==> [3/5] 准备 SSH deploy key"
mkdir -p /root/.ssh && chmod 700 /root/.ssh
if [ ! -f "$DEPLOY_KEY" ]; then
  ssh-keygen -t ed25519 -C "chipdeep-vm" -f "$DEPLOY_KEY" -N ""
fi
cat > /root/.ssh/config <<'EOF'
Host github.com
  HostName github.com
  User git
  IdentityFile /root/.ssh/chipdeep_deploy
  StrictHostKeyChecking accept-new
EOF
chmod 600 /root/.ssh/config "$DEPLOY_KEY"
echo "    公钥（如尚未加到 GitHub 仓库 Deploy keys，请先添加再重跑本脚本）："
cat "$DEPLOY_KEY.pub"

echo "==> [4/5] 拉取代码到 $APP_HOME"
mkdir -p /opt
if [ -d "$APP_HOME/.git" ]; then
  cd "$APP_HOME" && git fetch --depth 1 origin main && git reset --hard origin/main
else
  if ! git clone --depth 1 "$REPO_URL" "$APP_HOME"; then
    echo "!!! clone 失败：请确认上面的公钥已加到 GitHub 仓库 Deploy keys，然后重跑本脚本。"
    exit 1
  fi
fi
cd "$APP_HOME" && git remote set-url origin "$REPO_URL"

echo "==> [5/5] 生成 .env 并首次构建镜像"
ENG="$APP_HOME"
mkdir -p /data/chipdeep/data /data/chipdeep/logs /data/chipdeep/backups
cat > "$ENG/.env" <<EOF
TUSHARE_TOKEN=$TUSHARE_TOKEN
FEISHU_WEBHOOK=$FEISHU_WEBHOOK
FEISHU_SECRET=${FEISHU_SECRET:-}
TZ=Asia/Shanghai
DATA_DIR_HOST=/data/chipdeep/data
LOG_DIR_HOST=/data/chipdeep/logs
BACKUP_DIR_HOST=/data/chipdeep/backups
BACKUP_KEEP=14
EOF
chmod 0600 "$ENG/.env"
cd "$ENG"
# 国内 VM 构建：pip 走阿里云镜像，避免 pypi.org 缓慢/超时（CI 境外构建不传此参数，走默认官方源）
docker compose build \
  --build-arg PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ \
  --build-arg PIP_TRUSTED_HOST=mirrors.aliyun.com \
  chipdeep

echo ""
echo "============================================================"
echo " bootstrap 完成 ✅"
echo "  代码: $APP_HOME   数据: /data/chipdeep"
echo "  下一步（在本地执行迁移，见 scripts/migrate_data.sh）："
echo "    1) 本地迁移数据：VM_USER=root VM_HOST=<VM公网IP> bash scripts/migrate_data.sh"
echo "    2) VM 启动容器：cd $ENG && docker compose up -d"
echo "    3) 验证飞书：    docker compose exec -T chipdeep python -m chipdeep.ops.alerts --test"
echo "    4) 验证健康：    docker compose exec -T chipdeep python -m chipdeep.ops.health_check"
echo "============================================================"

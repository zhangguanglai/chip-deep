#!/usr/bin/env bash
# 把本地 1.6GB 数据迁移到云 VM。在【本地】机器运行（Linux/macOS/Git Bash/WSL）。
#
# 前置：VM 已运行 bootstrap_vm.sh（/data/chipdeep/data 已存在），且本地能 SSH 到 VM。
# 用法：
#   VM_USER=root VM_HOST=<公网IP> bash scripts/migrate_data.sh
#   # 自定义本地数据目录：
#   LOCAL_DATA=/path/to/data VM_USER=root VM_HOST=1.2.3.4 bash migrate_data.sh
#
# Windows 提示：PowerShell 没有 bash，可用 Git Bash 或 WSL 运行本脚本；
#   或手动执行：先 python checkpoint，再 scp 三个 .db 到 VM。
set -euo pipefail

: "${VM_USER:?需设置 VM_USER（如 root）}"
: "${VM_HOST:?需设置 VM_HOST（VM 公网 IP）}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
LOCAL_DATA="${LOCAL_DATA:-$(cd "$SCRIPT_DIR/.." && pwd)/data}"
REMOTE_DIR="/data/chipdeep/data"

echo "==> [1/3] 本地 WAL checkpoint（确保 .db 一致）"
PY=python3; command -v python3 >/dev/null 2>&1 || PY=python
"$PY" - "$LOCAL_DATA" <<'PY'
import sqlite3, os, sys
d = sys.argv[1]
for db in ("raw_data.db", "tech.db", "medical.db"):
    p = os.path.join(d, db)
    if os.path.exists(p):
        c = sqlite3.connect(p)
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        c.close()
        print("  checkpoint OK:", db, "%.1f MB" % (os.path.getsize(p)/1024/1024))
    else:
        print("  跳过（不存在）:", db)
PY

echo "==> [2/3] 传输到 $VM_USER@$VM_HOST:$REMOTE_DIR"
ssh -o StrictHostKeyChecking=accept-new "$VM_USER@$VM_HOST" "mkdir -p $REMOTE_DIR"

FILES=()
for db in raw_data.db tech.db medical.db; do
  [ -f "$LOCAL_DATA/$db" ] && FILES+=("$LOCAL_DATA/$db")
done

if command -v rsync >/dev/null 2>&1; then
  echo "    使用 rsync（支持断点续传）"
  rsync -avz --progress "${FILES[@]}" "$VM_USER@$VM_HOST:$REMOTE_DIR/"
else
  echo "    rsync 未找到，使用 scp（不支持断点续传，1.6GB 请勿中断）"
  scp "${FILES[@]}" "$VM_USER@$VM_HOST:$REMOTE_DIR/"
fi

echo "==> [3/3] 远程校验"
ssh "$VM_USER@$VM_HOST" "ls -lh $REMOTE_DIR && $PY -c \"
import sqlite3
c=sqlite3.connect('$REMOTE_DIR/raw_data.db')
print('raw_daily rows:', c.execute('select count(*) from raw_daily').fetchone()[0])
print('raw max trade_date:', c.execute('select max(trade_date) from raw_daily').fetchone()[0])
for p in ('$REMOTE_DIR/tech.db','$REMOTE_DIR/medical.db'):
    c2=sqlite3.connect(p); print(p.split('/')[-1], 'pred rows:', c2.execute('select count(*) from predictions').fetchone()[0])
\""

echo ""
echo "迁移完成 ✅  请在 VM 执行：  cd /opt/chipdeep && docker compose up -d"

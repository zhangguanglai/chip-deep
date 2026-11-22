"""chip-deep 数据库备份 / 恢复 —— 仅标准库，可选 S3 兼容对象存储上传。

环境变量：
  BACKUP_DIR          备份根目录（默认 <项目根>/backups）
  BACKUP_KEEP         保留份数（默认 14）
  BACKUP_UPLOAD_CMD   可选：备份后执行的上传命令（如 rclone copy ...），
                      命令中 {dir} 会被替换为本轮备份目录
  OSS_ENDPOINT / OSS_BUCKET / OSS_AK / OSS_SK
                      可选：S3 兼容存储（阿里云 OSS / 腾讯云 COS），需 boto3

用法::

    python -m chipdeep.ops.backup --run                  # 执行备份
    python -m chipdeep.ops.backup --list                 # 列出备份
    python -m chipdeep.ops.backup --restore 20261120 --pool all   # 恢复
    python -m chipdeep.ops.backup --restore 20261120 --pool tech

注意：恢复前必须确保没有扫描在写库（停掉 cron / 容器）。
"""
from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime

# 路径一律从 chipdeep.paths 取（唯一路径权威）；本包不得自行用 __file__ 推导。
from chipdeep.paths import DATA_DIR, RAW_DB, ROOT as _ROOT, pool_db  # noqa: E402


def backup_dir() -> str:
    return os.environ.get("BACKUP_DIR", os.path.join(_ROOT, "backups"))


def _keep() -> int:
    try:
        return int(os.environ.get("BACKUP_KEEP", "14"))
    except ValueError:
        return 14


def _db_files() -> list:
    files = [RAW_DB]
    for p in ("tech", "medical"):
        files.append(pool_db(p))
    return [f for f in files if os.path.exists(f)]


def _checkpoint(db_path: str) -> None:
    """WAL checkpoint 确保复制出的文件一致。"""
    try:
        con = sqlite3.connect(db_path)
        try:
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        pass


def _prune(keep: int) -> list:
    root = backup_dir()
    if not os.path.isdir(root):
        return []
    entries = sorted(
        [d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d))],
        reverse=True)
    removed = []
    for old in entries[keep:]:
        p = os.path.join(root, old)
        try:
            shutil.rmtree(p)
            removed.append(old)
        except OSError:
            pass
    return removed


def _upload(backup_subdir: str) -> tuple[bool, str]:
    cmd = os.environ.get("BACKUP_UPLOAD_CMD", "")
    if cmd:
        try:
            full = cmd.format(dir=backup_subdir)
            r = subprocess.run(full, shell=True, capture_output=True, text=True, timeout=600)
            return r.returncode == 0, (r.stdout + r.stderr)[:200]
        except Exception as e:  # noqa: BLE001
            return False, "上传命令失败: %s" % e
    # 可选 boto3 S3 兼容上传
    endpoint = os.environ.get("OSS_ENDPOINT")
    bucket = os.environ.get("OSS_BUCKET")
    ak = os.environ.get("OSS_AK")
    sk = os.environ.get("OSS_SK")
    if endpoint and bucket and ak and sk:
        try:
            import boto3  # type: ignore
            from botocore.client import Config  # type: ignore
            s3 = boto3.client("s3", endpoint_url=endpoint, aws_access_key_id=ak,
                              aws_secret_access_key=sk, config=Config(signature_version="s3v4"))
            stamp = os.path.basename(backup_subdir)
            for name in os.listdir(backup_subdir):
                fp = os.path.join(backup_subdir, name)
                if os.path.isfile(fp):
                    s3.upload_file(fp, bucket, "chipdeep/%s/%s" % (stamp, name))
            return True, "已上传到 oss://%s/chipdeep/%s" % (bucket, stamp)
        except Exception as e:  # noqa: BLE001
            return False, "OSS 上传失败: %s" % e
    return True, "未配置上传，仅本地备份"


def run_backup() -> int:
    from chipdeep.ops import alerts
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = os.path.join(backup_dir(), stamp)
    os.makedirs(target, exist_ok=True)
    copied = []
    for f in _db_files():
        _checkpoint(f)
        dst = os.path.join(target, os.path.basename(f))
        shutil.copy2(f, dst)
        copied.append(os.path.basename(f))
    removed = _prune(_keep())
    up_ok, up_msg = _upload(target)
    print("备份完成: %s  文件=%s  清理旧备份=%d" % (target, ",".join(copied), len(removed)))
    print("上传: %s — %s" % ("成功" if up_ok else "失败", up_msg))
    if not up_ok:
        alerts.send_alert("备份上传失败", "critical", up_msg + "\n目录: " + target)
        return 1
    return 0


def list_backups() -> int:
    root = backup_dir()
    if not os.path.isdir(root):
        print("（无备份目录：%s）" % root)
        return 0
    entries = sorted(os.listdir(root), reverse=True)
    print("备份目录: %s  共 %d 份" % (root, len(entries)))
    for e in entries[:30]:
        p = os.path.join(root, e)
        size = sum(os.path.getsize(os.path.join(p, f)) for f in os.listdir(p)
                   if os.path.isfile(os.path.join(p, f))) if os.path.isdir(p) else 0
        print("  %s  %.1f MB" % (e, size / 1024 / 1024))
    return 0


def restore(stamp_prefix: str, pool: str) -> int:
    root = backup_dir()
    if not os.path.isdir(root):
        print("无备份目录"); return 1
    matches = sorted([d for d in os.listdir(root) if d.startswith(stamp_prefix)], reverse=True)
    if not matches:
        print("未找到匹配 %s 的备份" % stamp_prefix); return 1
    src = os.path.join(root, matches[0])
    targets = []
    if pool in ("all", "raw"):
        targets.append((os.path.join(src, "raw_data.db"), RAW_DB))
    if pool in ("all", "tech"):
        targets.append((os.path.join(src, "tech.db"), pool_db("tech")))
    if pool in ("all", "medical"):
        targets.append((os.path.join(src, "medical.db"), pool_db("medical")))
    for s, d in targets:
        if not os.path.exists(s):
            print("备份中缺少 %s，跳过" % os.path.basename(s)); continue
        shutil.copy2(s, d)
        print("已恢复: %s -> %s" % (s, d))
    print("恢复完成。请重新启动容器/扫描。")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="chip-deep 备份工具")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--run", action="store_true")
    g.add_argument("--list", action="store_true")
    g.add_argument("--restore", metavar="STAMP", help="备份前缀，如 20261120")
    ap.add_argument("--pool", default="all", choices=["all", "raw", "tech", "medical"])
    args = ap.parse_args(argv)
    if args.run:
        return run_backup()
    if args.list:
        return list_backups()
    return restore(args.restore, args.pool)


if __name__ == "__main__":
    sys.exit(main())

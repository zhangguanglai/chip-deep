"""chip-deep 健康检查 —— 数据时效 / DB 完整性 / 扫描完成度 / 磁盘。

用法::

    python -m chipdeep.ops.health_check                # 完整检查，退出码 0=健康 1=异常
    python -m chipdeep.ops.health_check --json         # 输出 JSON（便于上报）
    python -m chipdeep.ops.health_check --post-deploy  # 部署后轻量检查（不要求当日已扫描）
    python -m chipdeep.ops.health_check --date 20261120

退出码：0 = 全部 ok；1 = 存在 warn 或 crit。
所有检查只读，不修改任何业务数据。
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sqlite3
import sys
from datetime import datetime

# 路径一律从 chipdeep.paths 取（唯一路径权威）；本包不得自行用 __file__ 推导。
from chipdeep.paths import DATA_DIR, RAW_DB, pool_db  # noqa: E402

_log = logging.getLogger(__name__)


# 池规模兜底（导入 chipdeep.config 失败时使用）；真实值以 chipdeep/config/*.py 为准。
_POOL_SIZE_FALLBACK = {"tech": 171, "medical": 215}
MIN_COVER_RATIO = 0.5          # 与 run_daily.MIN_COVER_RATIO 对齐
DISK_WARN_PCT = 85.0
DISK_CRIT_PCT = 95.0


def _today_str() -> str:
    return datetime.now().strftime("%Y%m%d")


def _pool_sizes() -> dict:
    """优先从 chipdeep.config 读取真实池规模，失败则用兜底常量。"""
    sizes = dict(_POOL_SIZE_FALLBACK)
    try:
        from chipdeep.config import tech, medical  # type: ignore
        sizes["tech"] = len(tech.CODES)
        sizes["medical"] = len(medical.CODES)
    except Exception:  # noqa: BLE001 - 无 toml 依赖时用兜底常量
        _log.debug("chipdeep.config 不可用，使用兜底池规模")
    return sizes


def _latest_open_day(con_raw) -> str | None:
    """raw_cal 中 <= 今天的最近交易日；raw_cal 为空则退化为 raw_daily 最大日。"""
    today = _today_str()
    try:
        row = con_raw.execute(
            "SELECT MAX(cal_date) FROM raw_cal WHERE is_open=1 AND cal_date<=?",
            (today,)).fetchone()
        if row and row[0]:
            return row[0]
    except sqlite3.Error:
        pass
    try:
        row = con_raw.execute("SELECT MAX(trade_date) FROM raw_daily").fetchone()
        return row[0] if row else None
    except sqlite3.Error:
        return None


def _integrity_ok(db_path) -> tuple[bool, str]:
    if not os.path.exists(db_path):
        return False, "文件不存在"
    try:
        con = sqlite3.connect(db_path)
        try:
            # quick_check 比 integrity_check 快数倍（raw_data.db 1.6GB），
            # 足以发现页/索引损坏，适合日常监控；深度校验可手动 PRAGMA integrity_check。
            row = con.execute("PRAGMA quick_check").fetchone()
            return (row is not None and row[0] == "ok"), (row[0] if row else "无返回")
        finally:
            con.close()
    except sqlite3.Error as e:
        return False, "打开失败: %s" % e


def _pred_day_count(db_path, day) -> int:
    if not os.path.exists(db_path):
        return 0
    try:
        con = sqlite3.connect(db_path)
        try:
            row = con.execute(
                "SELECT COUNT(DISTINCT ts_code) FROM predictions WHERE T_day=?",
                (day,)).fetchone()
            return row[0] if row else 0
        finally:
            con.close()
    except sqlite3.Error:
        return 0


def _raw_max_day(con_raw) -> str | None:
    try:
        row = con_raw.execute("SELECT MAX(trade_date) FROM raw_daily").fetchone()
        return row[0] if row else None
    except sqlite3.Error:
        return None


def check(post_deploy: bool = False, target_date: str | None = None) -> dict:
    """执行全部检查，返回 {checks:[...], summary, healthy}。"""
    checks = []

    # ── 1. 磁盘 ──
    try:
        du = shutil.disk_usage(DATA_DIR)
        pct = du.used / du.total * 100 if du.total else 0.0
        if pct >= DISK_CRIT_PCT:
            status, detail = "crit", "磁盘 %.1f%% (剩余 %dMB)" % (pct, du.free // 1024 // 1024)
        elif pct >= DISK_WARN_PCT:
            status, detail = "warn", "磁盘 %.1f%% (剩余 %dMB)" % (pct, du.free // 1024 // 1024)
        else:
            status, detail = "ok", "磁盘 %.1f%% (剩余 %dMB)" % (pct, du.free // 1024 // 1024)
        checks.append({"name": "disk", "status": status, "detail": detail})
    except Exception as e:  # noqa: BLE001
        checks.append({"name": "disk", "status": "warn", "detail": "无法读取: %s" % e})

    # ── 2. raw_data.db 完整性 + 数据时效 ──
    raw_ok, raw_msg = _integrity_ok(RAW_DB)
    checks.append({"name": "raw_integrity", "status": "ok" if raw_ok else "crit",
                   "detail": "raw_data.db %s" % raw_msg})

    target = target_date
    latest_open = None
    if raw_ok:
        try:
            con = sqlite3.connect(RAW_DB)
            try:
                latest_open = _latest_open_day(con)
                raw_max = _raw_max_day(con)
                if latest_open and raw_max:
                    if raw_max < latest_open:
                        checks.append({"name": "raw_freshness", "status": "crit",
                                       "detail": "raw_daily 最新 %s，落后于交易日 %s" % (raw_max, latest_open)})
                    else:
                        checks.append({"name": "raw_freshness", "status": "ok",
                                       "detail": "raw_daily 最新 %s（最近交易日 %s）" % (raw_max, latest_open)})
                else:
                    checks.append({"name": "raw_freshness", "status": "warn",
                                   "detail": "raw 库无数据（raw_max=%s, latest_open=%s）" % (raw_max, latest_open)})
                if target is None:
                    target = latest_open or raw_max
            finally:
                con.close()
        except sqlite3.Error as e:
            checks.append({"name": "raw_freshness", "status": "crit", "detail": "查询失败: %s" % e})
    else:
        checks.append({"name": "raw_freshness", "status": "crit", "detail": "raw 库不可用，跳过"})

    # ── 3. 两池 predictions 完整性 + 扫描完成度 ──
    sizes = _pool_sizes()
    for pool in ("tech", "medical"):
        db = pool_db(pool)
        ok, msg = _integrity_ok(db)
        checks.append({"name": "%s_integrity" % pool, "status": "ok" if ok else "crit",
                       "detail": "%s.db %s" % (pool, msg)})
        if not ok:
            continue
        if post_deploy:
            # 部署后只确认库可打开，不要求当日已扫描
            checks.append({"name": "%s_scan" % pool, "status": "ok",
                           "detail": "post-deploy 跳过当日扫描检查"})
            continue
        if not target:
            checks.append({"name": "%s_scan" % pool, "status": "warn",
                           "detail": "无目标日可比对（raw 库可能为空）"})
            continue
        cnt = _pred_day_count(db, target)
        floor = max(1, int(MIN_COVER_RATIO * sizes.get(pool, 0)))
        if cnt == 0:
            status = "crit"
        elif cnt < floor:
            status = "warn"
        else:
            status = "ok"
        checks.append({"name": "%s_scan" % pool, "status": status,
                       "detail": "%s predictions %s: %d 只（下限 %d）" % (pool, target, cnt, floor)})

    # ── 4. 包可导入（冒烟）──
    try:
        import chipdeep  # noqa: F401
        ver = getattr(chipdeep, "__version__", "?")
        checks.append({"name": "import", "status": "ok", "detail": "chipdeep %s 可导入" % ver})
    except Exception as e:  # noqa: BLE001
        checks.append({"name": "import", "status": "crit", "detail": "导入失败: %s" % e})

    healthy = all(c["status"] == "ok" for c in checks)
    return {"checks": checks, "healthy": healthy,
            "target_date": target, "generated_at": datetime.now().isoformat(timespec="seconds")}


def _format_human(result: dict) -> str:
    lines = ["chip-deep 健康检查  %s" % result["generated_at"]]
    lines.append("目标日: %s" % (result["target_date"] or "-"))
    lines.append("-" * 56)
    for c in result["checks"]:
        tag = {"ok": "✅", "warn": "⚠️", "crit": "❌"}.get(c["status"], "?")
        lines.append("%s %-16s %s" % (tag, c["name"], c["detail"]))
    lines.append("-" * 56)
    lines.append("结论: %s" % ("健康" if result["healthy"] else "异常"))
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="chip-deep 健康检查")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--post-deploy", action="store_true", help="部署后轻量检查")
    ap.add_argument("--date", default=None, help="指定目标日 YYYYMMDD（默认最近交易日）")
    args = ap.parse_args(argv)
    result = check(post_deploy=args.post_deploy, target_date=args.date)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(_format_human(result))
    return 0 if result["healthy"] else 1


if __name__ == "__main__":
    sys.exit(main())

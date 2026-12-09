"""chip-deep 健康检查 —— 数据时效 / DB 完整性 / 扫描完成度 / 磁盘 / 备份。

用法::

    python -m chipdeep.ops.health_check                # 完整检查，退出码 0=健康 1=异常
    python -m chipdeep.ops.health_check --json         # 输出 JSON（便于上报）
    python -m chipdeep.ops.health_check --post-deploy  # 部署后轻量检查（不要求当日已扫描）
    python -m chipdeep.ops.health_check --date 20261120

退出码：0 = 全部 ok；1 = 存在 warn 或 crit。
所有检查只读，不修改任何业务数据。

TASK-0008 新增四类"数据时效哨兵"（默认完整检查下生效，`--post-deploy` 下**不执行**）：
`calendar_freshness` / `signal_freshness` / `label_coverage` / `backup_age`。
它们只看"墙钟 vs 数据最新日期/备份年龄"的相对差距，因此整条管道停摆、最后一天
数据仍完整时也能报 crit，而不是像既有 `raw_freshness` 那样只比对库内两个日期。
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta

# 路径一律从 chipdeep.paths 取（唯一路径权威）；本包不得自行用 __file__ 推导。
from chipdeep.paths import DATA_DIR, RAW_DB, pool_db  # noqa: E402
# 标签口径（唯一实现）：交易日序列与"可打标行"分母都复用 storage.labels，
# 避免健康检查与 tools/verify_data_quality 出现两套漂移的判定。
from chipdeep.storage.labels import load_calendar  # noqa: E402

_log = logging.getLogger(__name__)


# 池规模兜底（导入 chipdeep.config 失败时使用）；真实值以 chipdeep/config/*.py 为准。
_POOL_SIZE_FALLBACK = {"tech": 171, "medical": 215}
MIN_COVER_RATIO = 0.5          # 与 run_daily.MIN_COVER_RATIO 对齐
DISK_WARN_PCT = 85.0
DISK_CRIT_PCT = 95.0

# ── 数据时效哨兵阈值（TASK-0008 / GitHub Issue #8）──
# 全部集中在此，逐条注释；判定只用"墙钟 - 数据最新日期"这类相对差距，
# 因此管道整体停摆（数据不再增长）也能暴露，而不是只看库内日期间是否自洽。
# 日历：raw_cal 最新交易日晚于墙钟期望日（周末回退到最近周五）的天数。
#       >7 天 crit（整整一周以上没同步日历），3-7 天 warn（可能只是周一尚未同步）。
CAL_WARN_DAYS = 3
CAL_CRIT_DAYS = 7
# 信号：两池 predictions 最新 T_day 落后 raw 层最近交易日的**交易日数**。
#       >1 个交易日 crit（T+1 应已落库；只有 0/1 个交易日属正常时差）。
SIGNAL_MAX_LAG_DAYS = 1
# 标签：可打标行（T+10 已到期）中已填 correct10 的比例（%）。
#       <95% warn（开始漏标），<80% crit（大面积缺失，历史结论不可复算）。
LABEL_WARN_PCT = 95.0
LABEL_CRIT_PCT = 80.0
# 备份：最新备份目录（YYYYMMDD_HHMMSS）的年龄。
#       >48h warn（漏过一次 02:00 备份），>7d crit（保留策略内已无可用备份）；缺失/无目录 warn。
BACKUP_WARN_HOURS = 48
BACKUP_CRIT_HOURS = 24 * 7

_STATUS_RANK = {"ok": 0, "warn": 1, "crit": 2}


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


def _worst(statuses) -> str:
    """多个子项状态取最严重者（ok < warn < crit）。"""
    return max(statuses, key=lambda s: _STATUS_RANK.get(s, 2)) if statuses else "ok"


def _expected_wall_day(today: str) -> str:
    """墙钟期望日：今天；周六/周日回退到最近的周五。

    A 股周末不开盘，日历最新日停留在周五属正常，不应因此报 warn/crit；
    只有周中仍停在数天前，才说明日历（整条数据管道）没有继续同步。
    """
    day = datetime.strptime(today, "%Y%m%d")
    while day.weekday() >= 5:  # 5=周六 6=周日
        day -= timedelta(days=1)
    return day.strftime("%Y%m%d")


def _calendar_latest(con_raw) -> str | None:
    """raw_cal 中最新一个交易日（不设 <= 今天，前瞻日历同样算已同步）。"""
    try:
        row = con_raw.execute(
            "SELECT MAX(cal_date) FROM raw_cal WHERE is_open=1").fetchone()
        return row[0] if row else None
    except sqlite3.Error:
        return None


def _calendar_freshness_check(con_raw, today: str) -> dict:
    """日历时效应：raw_cal 最新交易日 vs 墙钟期望日（自然日差距）。"""
    latest = _calendar_latest(con_raw)
    if not latest:
        return {"name": "calendar_freshness", "status": "warn",
                "detail": "raw_cal 无交易日记录，无法判定日历是否停更"}
    expected = _expected_wall_day(today)
    try:
        lag = (datetime.strptime(expected, "%Y%m%d")
               - datetime.strptime(latest, "%Y%m%d")).days
    except ValueError:
        return {"name": "calendar_freshness", "status": "warn",
                "detail": "日历日期格式异常: latest=%s today=%s" % (latest, today)}
    lag = max(0, lag)
    if lag > CAL_CRIT_DAYS:
        status = "crit"
    elif lag >= CAL_WARN_DAYS:
        status = "warn"
    else:
        status = "ok"
    return {"name": "calendar_freshness", "status": status,
            "detail": "raw_cal 最新 %s，墙钟期望 %s，落后 %d 天（上限 %d）"
                      % (latest, expected, lag, CAL_CRIT_DAYS)}


def _pred_latest_day(db_path) -> tuple[bool, str | None]:
    """返回 (库是否可用, predictions 最新 T_day)；库缺失/查询失败均视为不可用。"""
    if not os.path.exists(db_path):
        return False, None
    try:
        con = sqlite3.connect(db_path)
        try:
            row = con.execute("SELECT MAX(T_day) FROM predictions").fetchone()
            return True, (row[0] if row else None)
        finally:
            con.close()
    except sqlite3.Error:
        return False, None


def _trading_day_lag(days, latest: str, ref: str) -> int:
    """latest 之后、ref（含）之前还有多少个交易日；latest 不在日历里也能算。"""
    import bisect
    start = bisect.bisect_right(days, latest)
    end = bisect.bisect_right(days, ref)
    return max(0, end - start)


def _signal_freshness_check(con_raw, today: str) -> dict:
    """两池信号时效：predictions 最新 T_day vs raw 层最近交易日（按交易日计）。"""
    ref = _latest_open_day(con_raw)
    if not ref:
        return {"name": "signal_freshness", "status": "warn",
                "detail": "raw 层无最近交易日可比对（raw_cal 与 raw_daily 均无数据）"}
    try:
        days, _index = load_calendar(con_raw)
    except sqlite3.Error as e:
        return {"name": "signal_freshness", "status": "warn",
                "detail": "读取 raw_cal 失败: %s" % e}
    if not days:
        return {"name": "signal_freshness", "status": "warn",
                "detail": "raw_cal 无交易日序列，无法计算信号滞后"}
    parts, statuses = [], []
    for pool in ("tech", "medical"):
        db = pool_db(pool)
        usable, latest = _pred_latest_day(db)
        if not usable:
            status, text = "crit", "%s.db 不存在或不可读" % pool
        elif not latest:
            status, text = "crit", "%s predictions 无任何数据" % pool
        else:
            lag = _trading_day_lag(days, latest, ref)
            if lag > SIGNAL_MAX_LAG_DAYS:
                status = "crit"
            else:
                status = "ok"
            text = "%s 最新 %s，落后 %d 个交易日" % (pool, latest, lag)
        statuses.append(status)
        parts.append(text)
    return {"name": "signal_freshness", "status": _worst(statuses),
            "detail": "；".join(parts) + "（基准 %s）" % ref}


def _label_coverage_check(con_raw) -> dict:
    """两池标签覆盖率：以**可打标行**（T+10 已到期）为分母，排除 data_flag 污染行。"""
    try:
        days, index = load_calendar(con_raw)
    except sqlite3.Error as e:
        return {"name": "label_coverage", "status": "warn",
                "detail": "读取 raw_cal 失败: %s" % e}
    if not days:
        return {"name": "label_coverage", "status": "warn",
                "detail": "raw_cal 无交易日序列，无法判定可打标窗口"}
    parts, statuses = [], []
    for pool in ("tech", "medical"):
        db = pool_db(pool)
        if not os.path.exists(db):
            statuses.append("crit")
            parts.append("%s.db 不存在" % pool)
            continue
        try:
            con = sqlite3.connect(db)
            try:
                cols = [r[1] for r in con.execute("PRAGMA table_info(predictions)")]
                cond = " WHERE data_flag IS NULL" if "data_flag" in cols else ""
                rows = con.execute(
                    "SELECT T_day, correct10 FROM predictions" + cond).fetchall()
            finally:
                con.close()
        except sqlite3.Error as e:
            statuses.append("crit")
            parts.append("%s 标签查询失败: %s" % (pool, e))
            continue
        able = filled = 0
        for t_day, c10 in rows:
            i = index.get(t_day)
            if i is not None and i + 10 < len(days):
                able += 1
                if c10 is not None:
                    filled += 1
        if able == 0:
            statuses.append("warn")
            parts.append("%s 无可打标行（T+10 窗口不足）" % pool)
            continue
        rate = 100.0 * filled / able
        if rate < LABEL_CRIT_PCT:
            status = "crit"
        elif rate < LABEL_WARN_PCT:
            status = "warn"
        else:
            status = "ok"
        statuses.append(status)
        parts.append("%s T+10 覆盖 %d/%d=%.1f%%（下限 %.0f%%）"
                     % (pool, filled, able, rate, LABEL_WARN_PCT))
    return {"name": "label_coverage", "status": _worst(statuses),
            "detail": "；".join(parts)}


def _backup_age_check(now: datetime | None = None) -> dict:
    """备份年龄：最新 YYYYMMDD_HHMMSS 备份目录距今的小时数。"""
    from chipdeep.ops.backup import backup_dir  # 延迟导入，避免模块级依赖备份实现
    root = backup_dir()
    if not os.path.isdir(root):
        return {"name": "backup_age", "status": "warn",
                "detail": "备份目录不存在: %s" % root}
    stamps = []
    try:
        names = os.listdir(root)
    except OSError as e:
        return {"name": "backup_age", "status": "warn", "detail": "备份目录不可读: %s" % e}
    for name in names:
        if not os.path.isdir(os.path.join(root, name)):
            continue
        try:
            stamps.append(datetime.strptime(name, "%Y%m%d_%H%M%S"))
        except ValueError:
            continue  # 非本工具生成的目录（如手工备份），忽略
    if not stamps:
        return {"name": "backup_age", "status": "warn",
                "detail": "备份目录无 YYYYMMDD_HHMMSS 备份: %s" % root}
    newest = max(stamps)
    age_h = ((now or datetime.now()) - newest).total_seconds() / 3600.0
    age_h = max(0.0, age_h)  # 时钟回拨不误报
    if age_h > BACKUP_CRIT_HOURS:
        status = "crit"
    elif age_h > BACKUP_WARN_HOURS:
        status = "warn"
    else:
        status = "ok"
    return {"name": "backup_age", "status": status,
            "detail": "最新备份 %s，距今 %.1fh（warn>%dh, crit>%dh）"
                      % (newest.strftime("%Y%m%d_%H%M%S"), age_h,
                         BACKUP_WARN_HOURS, BACKUP_CRIT_HOURS)}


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

    # ── 5. 数据时效哨兵（TASK-0008）──
    # 红线：`--post-deploy` 下**完全不追加**这些检查。既有 `--post-deploy` 语义是
    # "部署后只确认库可打开、不要求当日已扫描"；若把墙钟时效检查塞进去，数据停更会让
    # scripts/deploy.sh 回滚、docker-compose healthcheck 变 unhealthy，等于改变现有行为。
    if not post_deploy:
        today = _today_str()
        if raw_ok:
            try:
                con = sqlite3.connect(RAW_DB)
                try:
                    checks.append(_calendar_freshness_check(con, today))
                    checks.append(_signal_freshness_check(con, today))
                    checks.append(_label_coverage_check(con))
                finally:
                    con.close()
            except sqlite3.Error as e:
                for name in ("calendar_freshness", "signal_freshness", "label_coverage"):
                    checks.append({"name": name, "status": "crit",
                                   "detail": "查询失败: %s" % e})
        else:
            for name in ("calendar_freshness", "signal_freshness", "label_coverage"):
                checks.append({"name": name, "status": "crit",
                               "detail": "raw 库不可用，无法判定"})
        checks.append(_backup_age_check())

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

"""每日扫描编排 —— 扫描两池 → 健康检查 → 飞书告警 → 写日志。

被容器内 cron 调用（见 scripts/setup_cron.sh 与 Dockerfile）。
独立于 run_daily 的子进程运行，避免其 sys.exit 影响编排与告警。

用法::

    python -m chipdeep.ops.daily            # 扫描今天 + 健康检查 + 告警
    python -m chipdeep.ops.daily --date 20261120
    python -m chipdeep.ops.daily --no-alert # 只跑不告警（调试）
"""
from __future__ import annotations

import argparse
import datetime
import logging
import os
import re
import subprocess
import sys

# 项目根（仓库根，run_daily.py 所在）从唯一路径权威取，不用 __file__ 推导。
from chipdeep.paths import ROOT as APP_DIR  # noqa: E402

_log = logging.getLogger(__name__)


def _parse_scan(output: str) -> tuple[int, int, int, str]:
    """从 run_daily 输出解析 (written, errors, skipped, 星级分布行)。"""
    m = re.search(r"Saved:\s*(\d+)\s+signals", output)
    written = int(m.group(1)) if m else 0
    m = re.search(r"(\d+)\s*只标的最终失败", output)
    errors = int(m.group(1)) if m else 0
    m = re.search(r"0★跳过\s*(\d+)", output)
    skipped = int(m.group(1)) if m else 0
    stars = "\n".join(
        line.strip() for line in output.splitlines()
        if re.match(r"\s*\d+\*:\s*\d+", line))
    return written, errors, skipped, stars


def _target_date() -> str:
    """与 auto_detect_today 对齐：raw_cal 中 <= 今天的最近交易日。
    节假日返回上一交易日，避免健康检查用日历今天比对产生误报。"""
    today = datetime.datetime.now().strftime("%Y%m%d")
    try:
        import sqlite3
        from chipdeep.paths import RAW_DB
        con = sqlite3.connect(RAW_DB)
        try:
            row = con.execute(
                "SELECT MAX(cal_date) FROM raw_cal WHERE is_open=1 AND cal_date<=?",
                (today,)).fetchone()
        finally:
            con.close()
        if row and row[0]:
            return row[0]
    except Exception:  # noqa: BLE001 - raw 库不可用时退化为今天
        _log.debug("raw 库不可用，目标日退化为今天 %s", today)
    return today


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="chip-deep 每日编排")
    ap.add_argument("--date", default=None, help="YYYYMMDD（默认最近交易日）")
    ap.add_argument("--no-alert", action="store_true")
    args = ap.parse_args(argv)

    today_str = datetime.datetime.now().strftime("%Y%m%d")
    date = args.date or _target_date()
    log_dir = os.environ.get("LOG_DIR", os.path.join(APP_DIR, "logs"))
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, "daily_%s.log" % date)

    # ── 1. 扫描（非交易日跳过重复扫描，仅做健康检查）──
    is_trade_day = (date == today_str) or bool(args.date)
    if is_trade_day:
        cmd = [sys.executable, "-m", "chipdeep.apps.run_daily",
               "--pool", "all", "--report", "--refresh-labels", "--date", date]
        p = subprocess.run(cmd, capture_output=True, text=True, cwd=APP_DIR)
        output = (p.stdout or "") + (p.stderr or "")
        scan_exit = p.returncode
        written, errors, skipped, stars = _parse_scan(output)
    else:
        output = "[skip] 非交易日（今天 %s，最近交易日 %s），跳过扫描，仅健康检查。\n" % (today_str, date)
        scan_exit = 0
        written = errors = skipped = 0
        stars = ""

    # ── 2. 健康检查 ──
    from chipdeep.ops import health_check, alerts
    hc = health_check.check(target_date=date)
    hc_exit = 0 if hc["healthy"] else 1
    hc_text = health_check._format_human(hc)  # noqa: SLF001 - 同包复用

    # ── 3. 写日志 ──
    with open(log_path, "a", encoding="utf-8") as f:
        f.write("\n===== %s  daily run  date=%s  scan_exit=%s  hc_exit=%s =====\n"
                % (datetime.datetime.now().isoformat(timespec="seconds"), date, scan_exit, hc_exit))
        f.write(output)
        f.write("\n")
        f.write(hc_text)
        f.write("\n")

    # 清理 30 天前日志
    try:
        cutoff = (datetime.datetime.now() - datetime.timedelta(days=30)).strftime("%Y%m%d")
        for name in os.listdir(log_dir):
            m = re.match(r"daily_(\d{8})\.log", name)
            if m and m.group(1) < cutoff:
                os.remove(os.path.join(log_dir, name))
    except OSError:
        pass

    # ── 4. 告警 ──
    if not args.no_alert:
        extra = ("星级分布:\n" + stars) if stars else ""
        alerts.send_scan_result("all", date, written, errors, skipped, extra)
        if not hc["healthy"]:
            bad = [c for c in hc["checks"] if c["status"] != "ok"]
            alerts.send_alert("健康检查异常", "critical",
                              "\n".join("%s: %s" % (c["name"], c["detail"]) for c in bad))

    overall = 0 if (scan_exit == 0 and hc_exit == 0) else 1
    print("daily done: date=%s scan_exit=%s hc_exit=%s overall=%s"
          % (date, scan_exit, hc_exit, overall))
    return overall


if __name__ == "__main__":
    sys.exit(main())

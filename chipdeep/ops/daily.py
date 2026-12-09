"""每日扫描编排 —— 扫描两池 → 健康检查 → 飞书告警 → 写日志。

被容器内 cron 调用（见 scripts/setup_cron.sh 与 Dockerfile）。
独立于 run_daily 的子进程运行，避免其 sys.exit 影响编排与告警。

用法::

    python -m chipdeep.ops.daily            # 扫描今天 + 健康检查 + 告警
    python -m chipdeep.ops.daily --date 20261120
    python -m chipdeep.ops.daily --no-alert # 只跑不告警（调试）

TASK-0009：扫描结果优先读 `run_daily --summary-json` 的机器可读 manifest；
文件缺失/损坏时**回退**旧的 stdout 正则解析并打一条 warning。
summary 中的计数直接用于告警，`send_scan_result` / `send_alert` 返回 False 时
写 error 日志（不再静默丢弃告警发送结果）。
"""
from __future__ import annotations

import argparse
import datetime
import json
import logging
import os
import re
import subprocess
import sys

# 项目根（仓库根，run_daily.py 所在）从唯一路径权威取，不用 __file__ 推导。
from chipdeep.paths import ROOT as APP_DIR  # noqa: E402
from chipdeep.storage.log_setup import setup as _setup_logging  # noqa: E402

_log = logging.getLogger(__name__)

# run summary 默认落在 LOG_DIR 下，与每日日志同生命周期（30 天清理）。
SUMMARY_FILENAME = "run_summary_%s.json"


def _parse_stars(output: str) -> str:
    """从 run_daily 输出提取星级分布行（多行文本）。"""
    return "\n".join(
        line.strip() for line in output.splitlines()
        if re.match(r"\s*\d+\*:\s*\d+", line))


def _parse_scan(output: str) -> tuple[int, int, int, str]:
    """从 run_daily 输出解析 (written, errors, skipped, 星级分布行)。"""
    m = re.search(r"Saved:\s*(\d+)\s+signals", output)
    written = int(m.group(1)) if m else 0
    m = re.search(r"(\d+)\s*只标的最终失败", output)
    errors = int(m.group(1)) if m else 0
    m = re.search(r"0★跳过\s*(\d+)", output)
    skipped = int(m.group(1)) if m else 0
    return written, errors, skipped, _parse_stars(output)


def _summary_path(log_dir: str, date: str) -> str:
    """单池/all 的 run summary 文件路径（可用 CHIPDEEP_SUMMARY_JSON 覆盖）。"""
    return (os.environ.get("CHIPDEEP_SUMMARY_JSON")
            or os.path.join(log_dir, SUMMARY_FILENAME % date))


def _is_summary(data) -> bool:
    """summary 形状校验：单池对象，或 {pool: summary}。"""
    if not isinstance(data, dict) or not data:
        return False
    if isinstance(data.get("counts"), dict):
        return True
    return all(isinstance(v, dict) and isinstance(v.get("counts"), dict)
               for v in data.values())


def _load_summary(path: str):
    """读 run summary JSON；缺失/损坏/形状不符 → 一条 warning + None（回退旧正则）。"""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as exc:
        _log.warning("run summary JSON 不可用（%s: %s），回退旧正则解析", path, exc)
        return None
    if not _is_summary(data):
        _log.warning("run summary JSON 结构不符合预期（%s），回退旧正则解析", path)
        return None
    return data


def _summary_counts(summary: dict) -> tuple[int, int, int]:
    """单池 summary 或 {pool: summary} → (written, errors, skipped)。"""
    if isinstance(summary.get("counts"), dict):
        c = summary["counts"]
        return (int(c.get("written", 0)), int(c.get("errors", 0)),
                int(c.get("skipped_zero_star", 0)))
    written = errors = skipped = 0
    for item in summary.values():
        if not isinstance(item, dict):
            continue
        c = item.get("counts") or {}
        written += int(c.get("written", 0))
        errors += int(c.get("errors", 0))
        skipped += int(c.get("skipped_zero_star", 0))
    return written, errors, skipped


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
    _setup_logging()
    ap = argparse.ArgumentParser(description="chip-deep 每日编排")
    ap.add_argument("--date", default=None, help="YYYYMMDD（默认最近交易日）")
    ap.add_argument("--no-alert", action="store_true")
    args = ap.parse_args(argv)

    today_str = datetime.datetime.now().strftime("%Y%m%d")
    date = args.date or _target_date()
    log_dir = os.environ.get("LOG_DIR", os.path.join(APP_DIR, "logs"))
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, "daily_%s.log" % date)
    summary_path = _summary_path(log_dir, date)

    # ── 1. 扫描（非交易日跳过重复扫描，仅做健康检查）──
    is_trade_day = (date == today_str) or bool(args.date)
    if is_trade_day:
        # 先删除上一次的 summary，避免扫描失败时误读陈旧结果。
        try:
            os.remove(summary_path)
        except OSError:
            pass
        cmd = [sys.executable, "-m", "chipdeep.apps.run_daily",
               "--pool", "all", "--report", "--refresh-labels", "--date", date,
               "--summary-json", summary_path]
        p = subprocess.run(cmd, capture_output=True, text=True, cwd=APP_DIR)
        output = (p.stdout or "") + (p.stderr or "")
        scan_exit = p.returncode
        summary = _load_summary(summary_path)
        if summary is not None:
            written, errors, skipped = _summary_counts(summary)
            stars = _parse_stars(output)      # 星级分布仅用于告警附加信息
        else:
            # 回退路径：summary 缺失时保持旧行为（正则解析 stdout）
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
        if not alerts.send_scan_result("all", date, written, errors, skipped, extra):
            _log.error("send_scan_result 返回 False：扫描结果告警未送达（date=%s）", date)
        if not hc["healthy"]:
            bad = [c for c in hc["checks"] if c["status"] != "ok"]
            if not alerts.send_alert("健康检查异常", "critical",
                                     "\n".join("%s: %s" % (c["name"], c["detail"]) for c in bad)):
                _log.error("send_alert 返回 False：健康检查告警未送达（date=%s）", date)

    overall = 0 if (scan_exit == 0 and hc_exit == 0) else 1
    print("daily done: date=%s scan_exit=%s hc_exit=%s overall=%s"
          % (date, scan_exit, hc_exit, overall))
    return overall


if __name__ == "__main__":
    sys.exit(main())

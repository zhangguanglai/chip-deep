"""Unified daily scan entry — v3.0.0

用法::

    python run_daily.py                      # 科技池（默认）
    python run_daily.py --pool medical
    python run_daily.py --pool all --report
    python run_daily.py --refresh-labels     # 扫描后补齐 T+5/T+10 标签
    python run_daily.py --rebuild-day        # 整日重建（连标签一起删，慎用）
    python run_daily.py --summary-json logs/run_summary.json

v3.0.0 修复
-----------
1. **写入原子化**：原实现"先 `delete_day` 并 commit，再每 50 条 commit"，
   Ctrl+C 即留下已提交的半日数据且标签被清空（P1-16 / P0-1）。
   现改为"先全部算完 → 单事务写入"（`db_writer.sync_day`）。
2. **退出码**：原有 `__main__` 无 `sys.exit`，171/171 全失败也返回 0（P0-4）。
   现为 0=成功 / 2=有失败或当日 0 信号。
3. **`--report` 真正生效**：原实现只 import 了 `generate` 却从未调用，
   并且打印的文件名与实际不一致（P0-4）。
4. **stdout 编码**：删除 `io.TextIOWrapper` 二次包装（P0-4），统一用
   `log_setup.ensure_stdout_utf8()`。
5. **覆盖率下限按池规模**：原为硬编码 `< 100`（科技池 171 / 医疗池 215 共用，P1-5）。

TASK-0009 新增
--------------
* `--summary-json PATH` 输出机器可读 run summary（单池一个 JSON 对象；
  `--pool all` 为 `{pool: summary}`），替代下游对中文 stdout 的正则解析。
  summary 显式区分「0★无信号 / 分析失败 / 数据缺失 / regime 降级」。
* 人类可读 stdout **完全保持兼容**，仅额外追加一行 `SUMMARY_JSON: <path>`。
* `engine.core` 的惰性导入（仅函数内 import），使本模块可在无第三方运行时
  依赖（numpy/toml 等）的环境下被导入与做纯逻辑测试；运行路径行为不变。
"""
import argparse
import datetime
import json
import os
import sys
import time

from chipdeep.paths import RAW_DB              # noqa: F401  (保留历史导入，供外部引用)
from chipdeep.storage import db as _db
from chipdeep.storage.db_writer import sync_day
from chipdeep.storage.log_setup import ensure_stdout_utf8, get_logger
from chipdeep.version import VERSION

log = get_logger(__name__)

MIN_COVER_RATIO = 0.5     # 目标日覆盖率下限（相对池规模）
RETRIES = 2               # 瞬时故障重试次数
SUMMARY_SCHEMA_VERSION = 1


def load_pool(name):
    if name == "tech":
        from chipdeep.config import tech as cfg
    elif name == "medical":
        from chipdeep.config import medical as cfg
    else:
        raise ValueError("Unknown pool: %s" % name)
    return cfg


def get_regime(pool_name, target_date):
    """返回 regime 描述 ``{"value", "degraded", "reason"}``。

    数值语义与历史实现**完全一致**（原先 ``mm[0] if mm else 0``）：这里只是把
    "5 日池动量不可用 → 退化为 0" 这条降级路径显式暴露给 run summary，
    不改变任何计算输入（regime 仍以 ``["value"]`` 参与 star 计算）。
    """
    if pool_name == "medical":
        from chipdeep.pools.medical_momentum import medical_momentum
        mm = medical_momentum(target_date=target_date)
    else:
        from chipdeep.primitives.market_momentum import _market_momentum
        mm = _market_momentum(target_date=target_date)
    if mm is None:
        return {"value": 0, "degraded": True,
                "reason": "5日池动量不可用（raw 数据不足或读取失败），regime 退化为 0"}
    return {"value": mm[0], "degraded": False, "reason": ""}


def _analyze_with_retry(code, target_date, reg, cfg, pool_name, retries=RETRIES):
    """分析单只标的，失败时重试 —— 应对 Tushare 频率波动等**瞬时故障**。

    返回 ``(result, error)``：error 为 None 表示成功；否则是结构化错误
    ``{"type", "message", "stage"}``（供 run summary 逐条归因，不再只留字符串）。
    """
    from chipdeep.engine.core import analyze_one

    last = None
    for attempt in range(retries):
        try:
            r = analyze_one(code, 30, d_today_str=target_date, _market_regime=reg,
                            _cgs_strong=cfg.CGS_STRONG, _pool_id=pool_name)
            if not r.get('error'):
                return r, None
            last = {
                "type": str(r.get('error_type') or 'AnalyzeError'),
                "message": str(r['error'])[:90],
                "stage": str(r.get('stage') or 'analyze_one'),
            }
        except Exception as e:                     # noqa: BLE001 - 逐标的容错，失败进 errors
            last = {"type": type(e).__name__, "message": str(e)[:70],
                    "stage": "run_daily._analyze_with_retry"}
        if attempt < retries - 1:
            time.sleep(0.6)          # 给速率限制留恢复窗口
    return None, last


def ensure_raw_data(pool_name, target_date, cfg):
    """目标日原始数据覆盖不足时补下载。阈值按池规模（不再硬编码 100）。

    返回 ``{"need_daily", "need_perf", "floor", "downloaded", "data_missing"}``，
    其中 ``data_missing`` 表示补下载**触发前**的覆盖不足（供 summary 区分"数据缺失"）。
    """
    con = _db.raw()
    need_daily = con.execute(
        'SELECT COUNT(DISTINCT ts_code) FROM raw_daily WHERE trade_date=?', (target_date,)).fetchone()[0]
    need_perf = con.execute(
        'SELECT COUNT(DISTINCT ts_code) FROM raw_perf WHERE trade_date=?', (target_date,)).fetchone()[0]
    floor = max(1, int(MIN_COVER_RATIO * len(cfg.CODES)))
    data_missing = need_daily < floor or need_perf < floor
    downloaded = False
    if data_missing:
        print('Downloading %s data (%d daily, %d perf, floor %d)...'
              % (target_date, need_daily, need_perf, floor), flush=True)
        from chipdeep.tools.download_today import download_daily
        download_daily(pool_name, target_date)
        downloaded = True
    return {"need_daily": need_daily, "need_perf": need_perf, "floor": floor,
            "downloaded": downloaded, "data_missing": data_missing}


def _summary_status(counts, regime, raw):
    """把 summary 的事实归并为单一主状态（显式区分四类非正常路径）。

    优先级：分析失败 > 数据缺失 > regime 降级 > 全池 0★无信号 > ok。
    """
    if counts.get("errors", 0) > 0:
        return "errors"
    if raw.get("data_missing"):
        return "data_missing"
    if regime.get("degraded"):
        return "regime_degraded"
    if counts.get("written", 0) == 0:
        return "zero_signal"
    return "ok"


def build_summary(pool_name, target_date, counts, errors, regime, raw):
    """构造 AC-1 的机器可读 run summary（纯函数，无 IO、无副作用）。"""
    counts = dict(counts)
    summary = {
        "schema_version": SUMMARY_SCHEMA_VERSION,
        "pool": pool_name,
        "target_date": target_date,
        "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "engine_version": VERSION,
        "counts": counts,
        "errors": list(errors),
        "regime": dict(regime),
        "raw": dict(raw),
        "status": _summary_status(counts, regime, raw),
    }
    return summary


def _write_summary_json(path, payload):
    """写 run summary JSON 并打印 ``SUMMARY_JSON: <path>``。

    写出失败**不改变**既有退出码语义（0/2 只由扫描结果决定），只记 error 日志。
    """
    try:
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
            f.write("\n")
    except (OSError, TypeError, ValueError) as e:
        log.error("run summary 写入失败 %s: %s: %s", path, type(e).__name__, e)
        return False
    print("SUMMARY_JSON: %s" % path)
    return True


def scan_pool(pool_name, target_date=None, do_report=False, refresh_labels=False,
              rebuild_day=False):
    """扫描一个池。返回 AC-1 的 run summary dict（含 counts/errors/regime/raw）。"""
    cfg = load_pool(pool_name)
    if target_date is None:
        from chipdeep.engine.core import auto_detect_today
        target_date = auto_detect_today()

    raw = ensure_raw_data(pool_name, target_date, cfg)

    regime = get_regime(pool_name, target_date)
    reg = regime["value"]
    print("%s pool: %d stocks, %s, %s %+.2f%%" % (
        cfg.NAME, len(cfg.CODES), target_date, 'Bear' if reg < 0 else 'Bull', reg))

    # ── 阶段 1：全部先算完（此阶段不写库） ──────────────────────
    t0 = time.time()
    results, errors, skipped = [], [], 0
    for code in cfg.CODES:
        r, err = _analyze_with_retry(code, target_date, reg, cfg, pool_name)
        if err:
            errors.append({"code": code, "type": err["type"],
                           "message": err["message"], "stage": err["stage"]})
            continue
        if r.get('stars', 0) <= 0:
            skipped += 1          # 0★ 不落库（与原行为一致），但计数不再丢失
            continue
        results.append(r)

    # ── 阶段 2：单事务写入 ────────────────────────────────────
    con = _db.predictions(pool_name)
    written, deleted = sync_day(con, target_date, results, reg, pool_name,
                                rebuild=rebuild_day)
    elapsed = int(time.time() - t0)

    results.sort(key=lambda x: (-x.get('stars', 0), -(x.get('cgs', 0) or 0)))
    print("Saved: %d signals in %ds | 0★跳过 %d | 清理陈旧行 %d%s"
          % (written, elapsed, skipped, deleted, " | 整日重建" if rebuild_day else ""))

    if errors:
        log.warning("%d/%d 只分析失败（此前会被静默丢弃）:", len(errors), len(cfg.CODES))
        for e in errors[:5]:
            log.warning("  %s: %s: %s", e["code"], e["type"], e["message"])
        if len(errors) > 5:
            log.warning("  ... 其余 %d 条", len(errors) - 5)

    for s in (5, 4, 3, 2, 1):
        cnt = sum(1 for r in results if r.get('stars') == s)
        if cnt:
            print("  %d*: %d" % (s, cnt))

    if refresh_labels:
        from chipdeep.storage import labels
        rep = labels.refresh(con, _db.raw(), pool_name)
        print("  " + rep.summary())

    if do_report and written > 0:
        from chipdeep.apps.gen_batch_report import generate
        path = generate(target_date, pool_name)
        print("Report: %s" % path)

    counts = {"total": len(cfg.CODES), "written": written,
              "skipped_zero_star": skipped, "errors": len(errors)}
    return build_summary(pool_name, target_date, counts, errors, regime, raw)


def main(argv=None):
    ensure_stdout_utf8()
    ap = argparse.ArgumentParser(description="chip-deep 每日扫描")
    ap.add_argument("--pool", default="tech", choices=["tech", "medical", "all"],
                    help="tech|medical|all（非法值由 argparse 直接拒绝，退出码 2）")
    ap.add_argument("--date", default=None, help="YYYYMMDD")
    ap.add_argument("--report", action="store_true", help="生成批量报告")
    ap.add_argument("--refresh-labels", action="store_true", help="扫描后补齐 T+5/T+10 标签")
    ap.add_argument("--rebuild-day", action="store_true",
                    help="整日重建（先删除当日含标签的全部记录，慎用）")
    ap.add_argument("--summary-json", default=None, metavar="PATH",
                    help="把机器可读 run summary 写入该 JSON 路径"
                         "（单池=一个对象；--pool all={pool: summary}）")
    args = ap.parse_args(argv)

    pools = ["tech", "medical"] if args.pool == "all" else [args.pool]
    summaries, total_ok, all_errors = {}, 0, []
    for p in pools:
        summary = scan_pool(p, args.date, args.report,
                            args.refresh_labels, args.rebuild_day)
        summaries[p] = summary
        total_ok += summary["counts"]["written"]
        all_errors.extend((p, e) for e in summary["errors"])

    if all_errors:
        log.error("%d 只标的最终失败（详见上文）", len(all_errors))

    if args.summary_json:
        payload = summaries if args.pool == "all" else summaries[args.pool]
        _write_summary_json(args.summary_json, payload)

    # 退出码：0=成功；2=存在失败或全池 0 信号（旧版恒为 0，cron 无法感知）
    if all_errors or total_ok == 0:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

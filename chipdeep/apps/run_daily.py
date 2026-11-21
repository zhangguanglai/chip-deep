"""Unified daily scan entry — v3.0.0

用法::

    python run_daily.py                      # 科技池（默认）
    python run_daily.py --pool medical
    python run_daily.py --pool all --report
    python run_daily.py --refresh-labels     # 扫描后补齐 T+5/T+10 标签
    python run_daily.py --rebuild-day        # 整日重建（连标签一起删，慎用）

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
"""
import argparse
import sys
import time

from chipdeep.engine.core import analyze_one, auto_detect_today
from chipdeep.paths import RAW_DB
from chipdeep.primitives.market_momentum import _market_momentum
from chipdeep.storage import db as _db
from chipdeep.storage.db_writer import sync_day
from chipdeep.storage.log_setup import ensure_stdout_utf8, get_logger

log = get_logger(__name__)

MIN_COVER_RATIO = 0.5     # 目标日覆盖率下限（相对池规模）
RETRIES = 2               # 瞬时故障重试次数


def load_pool(name):
    if name == "tech":
        from chipdeep.config import tech as cfg
    elif name == "medical":
        from chipdeep.config import medical as cfg
    else:
        raise ValueError("Unknown pool: %s" % name)
    return cfg


def get_regime(pool_name, target_date):
    if pool_name == "medical":
        from chipdeep.pools.medical_momentum import medical_momentum
        mm = medical_momentum(target_date=target_date)
        return mm[0] if mm else 0
    mm = _market_momentum(target_date=target_date)
    return mm[0] if mm else 0


def _analyze_with_retry(code, target_date, reg, cfg, pool_name, retries=RETRIES):
    """分析单只标的，失败时重试 —— 应对 Tushare 频率波动等**瞬时故障**。

    返回 (result, error_message)：error_message 非空表示最终失败。
    """
    last = None
    for attempt in range(retries):
        try:
            r = analyze_one(code, 30, d_today_str=target_date, _market_regime=reg,
                            _cgs_strong=cfg.CGS_STRONG, _pool_id=pool_name)
            if not r.get('error'):
                return r, None
            last = str(r['error'])[:90]
        except Exception as e:                     # noqa: BLE001 - 逐标的容错，失败进 errors
            last = '%s: %s' % (type(e).__name__, str(e)[:70])
        if attempt < retries - 1:
            time.sleep(0.6)          # 给速率限制留恢复窗口
    return None, last


def ensure_raw_data(pool_name, target_date, cfg):
    """目标日原始数据覆盖不足时补下载。阈值按池规模（不再硬编码 100）。"""
    con = _db.raw()
    need_daily = con.execute(
        'SELECT COUNT(DISTINCT ts_code) FROM raw_daily WHERE trade_date=?', (target_date,)).fetchone()[0]
    need_perf = con.execute(
        'SELECT COUNT(DISTINCT ts_code) FROM raw_perf WHERE trade_date=?', (target_date,)).fetchone()[0]
    floor = max(1, int(MIN_COVER_RATIO * len(cfg.CODES)))
    if need_daily < floor or need_perf < floor:
        print('Downloading %s data (%d daily, %d perf, floor %d)...'
              % (target_date, need_daily, need_perf, floor), flush=True)
        from chipdeep.tools.download_today import download_daily
        download_daily(pool_name, target_date)
    return need_daily, need_perf


def scan_pool(pool_name, target_date=None, do_report=False, refresh_labels=False,
              rebuild_day=False):
    """扫描一个池。返回 (ok, skipped, errors)。"""
    cfg = load_pool(pool_name)
    if target_date is None:
        target_date = auto_detect_today()

    ensure_raw_data(pool_name, target_date, cfg)

    reg = get_regime(pool_name, target_date)
    print("%s pool: %d stocks, %s, %s %+.2f%%" % (
        cfg.NAME, len(cfg.CODES), target_date, 'Bear' if reg < 0 else 'Bull', reg))

    # ── 阶段 1：全部先算完（此阶段不写库） ──────────────────────
    t0 = time.time()
    results, errors, skipped = [], [], 0
    for code in cfg.CODES:
        r, err = _analyze_with_retry(code, target_date, reg, cfg, pool_name)
        if err:
            errors.append((code, err))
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
        for c, e in errors[:5]:
            log.warning("  %s: %s", c, e)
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

    return written, skipped, errors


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
    args = ap.parse_args(argv)

    pools = ["tech", "medical"] if args.pool == "all" else [args.pool]
    total_ok, all_errors = 0, []
    for p in pools:
        ok, _skipped, errs = scan_pool(p, args.date, args.report,
                                       args.refresh_labels, args.rebuild_day)
        total_ok += ok
        all_errors.extend((p, c, e) for c, e in errs)

    if all_errors:
        log.error("%d 只标的最终失败（详见上文）", len(all_errors))
    # 退出码：0=成功；2=存在失败或全池 0 信号（旧版恒为 0，cron 无法感知）
    if all_errors or total_ok == 0:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

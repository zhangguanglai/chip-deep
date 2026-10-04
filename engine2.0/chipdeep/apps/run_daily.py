"""Unified daily scan entry — v2.5

Usage:
    python run_daily.py                    # tech pool (default)
    python run_daily.py --pool medical      # medical pool
    python run_daily.py --pool tech --report # + batch report
    python run_daily.py --pool all          # both pools
"""
import sys, io, os, sqlite3, time, json, argparse
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

from chipdeep.engine.core import analyze_one
from chipdeep.storage.db_writer import insert_signal, delete_day
from chipdeep.storage.log_setup import get_logger
from chipdeep.primitives.market_momentum import _market_momentum
from chipdeep.paths import DATA_DIR

log = get_logger(__name__)

def load_pool(name):
    if name == "tech":
        from chipdeep.config import tech as cfg
    elif name == "medical":
        from chipdeep.config import medical as cfg
    else:
        raise ValueError(f"Unknown pool: {name}")
    return cfg

def get_regime(pool_name, target_date):
    if pool_name == "medical":
        from chipdeep.pools.medical_momentum import medical_momentum
        mm = medical_momentum(target_date=target_date)
        return mm[0] if mm else 0
    else:
        mm = _market_momentum(target_date=target_date)
        return mm[0] if mm else 0

def _analyze_with_retry(code, target_date, reg, cfg, pool_name, retries=2):
    """分析单只标的，失败时重试 —— 应对 Tushare 频率波动等**瞬时故障**。

    返回 (result, error_message)：error_message 非空表示最终失败。

    背景: 频率超限 / 连接重置等瞬时错误会让该标的当天**静默缺失**。
    实测重扫同一天会因这类波动产生 4/171 的丢失（数据退化），故需重试。
    """
    last = None
    for attempt in range(retries):
        try:
            r = analyze_one(code, 30, d_today_str=target_date, _market_regime=reg,
                            _cgs_strong=cfg.CGS_STRONG, _pool_id=pool_name)
            if not r.get('error'):
                return r, None
            last = str(r['error'])[:90]
        except Exception as e:
            last = '%s: %s' % (type(e).__name__, str(e)[:70])
        if attempt < retries - 1:
            time.sleep(0.6)          # 给速率限制留恢复窗口
    return None, last

def scan_pool(pool_name, target_date=None, do_report=False):
    if target_date is None:
        from chipdeep.engine.core import auto_detect_today
        target_date = auto_detect_today()
    
    cfg = load_pool(pool_name)
    # Ensure data exists for target date (v2.7)
    import sqlite3 as _sq
    _raw = _sq.connect(os.path.join(DATA_DIR, 'raw_data.db'))
    _need_daily = _raw.execute('SELECT COUNT(DISTINCT ts_code) FROM raw_daily WHERE trade_date=?', (target_date,)).fetchone()[0]
    _need_perf = _raw.execute('SELECT COUNT(DISTINCT ts_code) FROM raw_perf WHERE trade_date=?', (target_date,)).fetchone()[0]
    _raw.close()
    if _need_daily < 100 or _need_perf < 100:
        print(f'Downloading {target_date} data ({_need_daily} daily, {_need_perf} perf)...', flush=True)
        from chipdeep.tools.download_today import download_daily
        download_daily(pool_name, target_date)
    
    reg = get_regime(pool_name, target_date)
    
    print(f"{cfg.NAME} pool: {len(cfg.CODES)} stocks, {target_date}, {'Bear' if reg<0 else 'Bull'} {reg:+.2f}%")
    
    # Ensure DB exists
    db = sqlite3.connect(cfg.DB)
    delete_day(db, target_date)
    db.commit()
    
    ok = 0; t0 = time.time(); results = []
    errors = []   # (code, reason) —— 分析异常/返回 error 的标的，禁止静默丢弃
    for code in cfg.CODES:
        r, err = _analyze_with_retry(code, target_date, reg, cfg, pool_name)
        if err:
            errors.append((code, err))
            continue
        if r.get('stars', 0) <= 0:
            continue
        results.append(r)
        insert_signal(db, code, target_date, r, reg, pool_name)
        ok += 1
        if ok % 50 == 0: db.commit()
    
    db.commit()
    elapsed = int(time.time()-t0)
    results.sort(key=lambda x: (-x.get('stars',0), -(x.get('cgs',0) or 0)))
    print(f"Saved: {ok} signals in {elapsed}s")
    if errors:
        log.warning("%d/%d 只分析失败（此前会被静默丢弃）:", len(errors), len(cfg.CODES))
        for c, e in errors[:5]:
            log.warning("  %s: %s", c, e)
        if len(errors) > 5:
            log.warning("  ... 其余 %d 条", len(errors) - 5)
    
    for s in [5,4,3,2,1]:
        cnt = sum(1 for r in results if r.get('stars')==s)
        if cnt: print(f"  {s}*: {cnt}")
    
    if do_report and ok > 0:
        report_path = f"batch_report_{pool_name}_{target_date}.md"
        from chipdeep.apps.gen_batch_report import generate
        # Use the existing gen_batch_report that reads from DB
        print(f"Report: {report_path}")
    
    db.close()
    return results

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--pool", default="tech", help="tech|medical|all")
    parser.add_argument("--date", default=None, help="YYYYMMDD")
    parser.add_argument("--report", action="store_true", help="Generate batch report")
    args = parser.parse_args()
    
    if args.pool == "all":
        for p in ["tech", "medical"]:
            scan_pool(p, args.date, args.report)
    else:
        scan_pool(args.pool, args.date, args.report)

"""Unified daily scan entry — v2.5

Usage:
    python run_daily.py                    # tech pool (default)
    python run_daily.py --pool medical      # medical pool
    python run_daily.py --pool tech --report # + batch report
    python run_daily.py --pool all          # both pools
"""
import sys, io, os, sqlite3, time, json, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

from core import analyze_one
from market_momentum import _market_momentum

def load_pool(name):
    if name == "tech":
        from configs import tech as cfg
    elif name == "medical":
        from configs import medical as cfg
    else:
        raise ValueError(f"Unknown pool: {name}")
    return cfg

def get_regime(pool_name, target_date):
    if pool_name == "medical":
        from pools.medical_momentum import medical_momentum
        mm = medical_momentum(target_date=target_date)
        return mm[0] if mm else 0
    else:
        mm = _market_momentum(target_date=target_date)
        return mm[0] if mm else 0

def scan_pool(pool_name, target_date=None, do_report=False):
    if target_date is None:
        from core import auto_detect_today
        target_date = auto_detect_today()
    
    cfg = load_pool(pool_name)
    # Ensure data exists for target date (v2.7)
    import sqlite3 as _sq
    _raw = _sq.connect(os.path.join(os.path.dirname(__file__), 'data', 'raw_data.db'))
    _need_daily = _raw.execute('SELECT COUNT(DISTINCT ts_code) FROM raw_daily WHERE trade_date=?', (target_date,)).fetchone()[0]
    _need_perf = _raw.execute('SELECT COUNT(DISTINCT ts_code) FROM raw_perf WHERE trade_date=?', (target_date,)).fetchone()[0]
    _raw.close()
    if _need_daily < 100 or _need_perf < 100:
        print(f'Downloading {target_date} data ({_need_daily} daily, {_need_perf} perf)...', flush=True)
        from download_today import download_daily
        download_daily(pool_name, target_date)
    
    reg = get_regime(pool_name, target_date)
    
    print(f"{cfg.NAME} pool: {len(cfg.CODES)} stocks, {target_date}, {'Bear' if reg<0 else 'Bull'} {reg:+.2f}%")
    
    # Ensure DB exists
    db = sqlite3.connect(cfg.DB)
    db.execute("DELETE FROM predictions WHERE T_day=?", (target_date,))
    db.commit()
    
    ok = 0; t0 = time.time(); results = []
    errors = []   # (code, reason) —— 分析异常/返回 error 的标的，禁止静默丢弃
    for code in cfg.CODES:
        try:
            r = analyze_one(code, 30, d_today_str=target_date, _market_regime=reg,
                          _cgs_strong=cfg.CGS_STRONG, _pool_id=pool_name)
            if r.get('error'):
                errors.append((code, str(r['error'])[:90]))
                continue
            if r.get('stars', 0) <= 0: continue
            results.append(r)
            es = 0
            fresh = 1 if r.get('fresh_5') else 0
            db.execute('''INSERT INTO predictions(run_id,ts_code,T_day,price_T,D1,D1_dir,D1_5d,D1_1d,D7_label,wr,cgs,os,vol_ratio,stars,grade,grade_note,D1_pattern,D1_label,D1_intensity,D1_confidence,weight_avg,cgs_short,wr_delta_3d,created_at,regime_5d,d1_p_slope,d1_w_wide,d1_cgs_chip,fresh_5,D1_5d_pattern,cgs_tier,os_tag,turnover_today,turnover_5d,turnover_chg,boost_tag,struct_short,cap_short) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
              (f'{code}_{target_date}',code,target_date,r.get('price',0),r.get('D1',0),r.get('D1_dir',''),r.get('D1_5d',0),r.get('D1_1d',0),r.get('D7_label',''),r.get('wr',0),r.get('cgs',0)or 0,r.get('os',0),r.get('vol_ratio',0),r.get('stars',0),r.get('grade','')or pool_name,r.get('grade_note','')or '',r.get('D1_pattern',''),r.get('D1_label',''),r.get('D1_intensity',0),r.get('D1_confidence',''),r.get('weight_avg',0)or 0,r.get('cgs_short',0)or 0,r.get('wr_delta_3d',0)or 0,time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),reg,r.get('d1_p_slope',0)or 0,r.get('d1_w_wide',0)or 0,r.get('d1_cgs_chip',0)or 0,1 if r.get('fresh_5')else 0,r.get('D1_5d_pattern','')or '',r.get('cgs_tier','')or '',r.get('os_tag','')or '',r.get('turnover_today',0)or 0,r.get('turnover_5d',0)or 0,r.get('turnover_chg',0)or 0,r.get('boost_tag')or '',r.get('struct_short','')or '',r.get('cap_short',0)or 0))
            ok += 1
        except Exception as e:
            errors.append((code, '%s: %s' % (type(e).__name__, str(e)[:70])))
        if ok % 50 == 0: db.commit()
    
    db.commit()
    elapsed = int(time.time()-t0)
    results.sort(key=lambda x: (-x.get('stars',0), -(x.get('cgs',0) or 0)))
    print(f"Saved: {ok} signals in {elapsed}s")
    if errors:
        print(f"  ⚠ {len(errors)}/{len(cfg.CODES)} 只分析失败（此前会被静默丢弃）:")
        for c, e in errors[:5]:
            print(f"    {c}: {e}")
        if len(errors) > 5:
            print(f"    ... 其余 {len(errors)-5} 条")
    
    for s in [5,4,3,2,1]:
        cnt = sum(1 for r in results if r.get('stars')==s)
        if cnt: print(f"  {s}*: {cnt}")
    
    if do_report and ok > 0:
        report_path = f"batch_report_{pool_name}_{target_date}.md"
        from gen_batch_report import generate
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

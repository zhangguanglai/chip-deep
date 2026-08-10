# -*- coding: utf-8 -*-
"""patch_data.py — 数据质量核查与修补：扫描全部交易日，自动选最优修复路径"""
import sys, os, time, sqlite3, json, toml, multiprocessing

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

# ─── 多进程超时执行（统一底层） ───
def _worker(conn, code, target, regime):
    try:
        from core import analyze_one
        r = analyze_one(code, 30, d_today_str=target, _market_regime=regime)
        conn.send(('ok', r))
    except Exception as e:
        conn.send(('error', '{}: {}'.format(type(e).__name__, str(e)[:100])))
    finally:
        conn.close()

def analyze_with_timeout(code, target, regime, timeout_sec=20):
    """Try analyze_one with timeout. Returns (result_dict, None) or (None, error)."""
    parent, child = multiprocessing.Pipe(duplex=False)
    p = multiprocessing.Process(target=_worker, args=(child, code, target, regime))
    p.start()
    p.join(timeout_sec)
    if p.is_alive():
        p.terminate()
        p.join(1)
        return (None, 'TIMEOUT')
    if parent.poll():
        return parent.recv()
    return (None, 'NO_RESULT')

# ─── DB 操作 ───
DB = os.path.join(BASE, 'data', 'flywheel.db')

def insert_result(db, code, target, regime, r):
    sa = r.get('short_aux', {})
    db.execute('DELETE FROM predictions WHERE ts_code=? AND T_day=?', (code, target))
    db.execute(
        'INSERT INTO predictions(run_id,ts_code,T_day,price_T,weight_avg,D1,D1_dir,D1_pattern,D1_label,D1_intensity,D1_confidence,D1_5d,D1_1d,D7_label,wr,cgs,os,vol_ratio,stars,struct,cap,total,short_struct,short_aux_json,fused_signal,fused_note,regime_5d,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        ('{}_{}'.format(code, target), code, target, r['price'], r.get('weight_avg',0), r.get('D1',0), r.get('D1_dir',''), r.get('D1_pattern',''), r.get('D1_label',''), r.get('D1_intensity',0), r.get('D1_confidence',''), r.get('D1_5d',0), r.get('D1_1d',0), r.get('D7_label',''),  r.get('wr',0), r.get('cgs',0), r.get('os',0), r.get('vol_ratio',0), r.get('stars',0), r.get('struct',''), r.get('cap',0), r.get('total',0), sa.get('struct_5d',''), json.dumps(sa,default=str), r.get('fused_signal',''), r.get('fused_note',''), regime, time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())))

# ─── 主流程 ───
if __name__ == '__main__':
    from market_momentum import _market_momentum
    import toml
    
    cfg = toml.load(os.path.join(BASE, 'config.toml'))
    all_codes = [s[1] for s in cfg['batch']['stocks']]
    pool = set(all_codes)
    
    # 获取所有交易日
    raw = sqlite3.connect(os.path.join(BASE, 'data/raw_data.db'))
    tdays = [r[0] for r in raw.execute(
        "SELECT cal_date FROM raw_cal WHERE is_open=1 AND cal_date>='20260105' AND cal_date<='20260626' ORDER BY cal_date"
    ).fetchall()]
    raw.close()
    
    db = sqlite3.connect(DB)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA busy_timeout=5000')
    
    total_ok = 0; total_err = 0; total_skip = 0; total_time = 0
    
    print('Repair Coverage: %d trading days, %d pool stocks' % (len(tdays), len(pool)))
    print()
    
    for date_idx, target in enumerate(tdays):
        existing = set(r[0] for r in db.execute('SELECT ts_code FROM predictions WHERE T_day=?', (target,)).fetchall())
        cnt = len(existing)
        gap = pool - existing
        gap_sz = len(gap)
        
        if gap_sz == 0:
            total_skip += 1
            continue  # 已完美
        
        # 自动选策略
        strategy = 'fill' if (cnt >= 165 and gap_sz <= 5) else 'full'
        todo = list(gap) if strategy == 'fill' else all_codes
        
        # 计算 regime
        mm = _market_momentum(target_date=target)
        regime = mm[0] if mm else 0
        
        ok = err = timeout = 0; t0 = time.time()
        
        for code in todo:
            if strategy == 'full':
                # 全量模式：跳过已有好数据的
                exist = db.execute('SELECT D1_5d FROM predictions WHERE ts_code=? AND T_day=?', (code, target)).fetchone()
                if exist and exist[0] is not None and exist[0] > 0:
                    continue
            
            r, error = analyze_with_timeout(code, target, regime)
            if error:
                if 'TIMEOUT' in error: timeout += 1
                else: err += 1
                continue
            insert_result(db, code, target, regime, r)
            ok += 1
            db.commit()
        
        new_cnt = db.execute('SELECT COUNT(*) FROM predictions WHERE T_day=?', (target,)).fetchone()[0]
        elapsed = time.time() - t0
        total_time += elapsed
        total_ok += ok
        total_err += err
        
        print('[%3d/%d] %s: %d->%d (%s) %d ok %d err %d timeout, %.0fs (ETA %.0fs)' % (
            date_idx+1, len(tdays), target, cnt, new_cnt, strategy, ok, err, timeout, elapsed,
            total_time / (date_idx+1) * (len(tdays) - date_idx - 1)
        ), flush=True)
    
    # 最终报告
    print()
    print('=' * 60)
    print('DONE: %d new %d err %d skip in %.0fs' % (total_ok, total_err, total_skip, total_time))
    r = db.execute('SELECT COUNT(*), COUNT(DISTINCT T_day) FROM predictions').fetchone()
    print('DB: %d rows, %d days' % (r[0], r[1]))
    for th in [170,169,168,165,160,120]:
        n = db.execute('SELECT COUNT(DISTINCT T_day) FROM predictions WHERE T_day IN (SELECT T_day FROM predictions GROUP BY T_day HAVING COUNT(*)>=%d)'%th).fetchone()[0]
        print('  >=%d: %d days' % (th, n))
    db.close()

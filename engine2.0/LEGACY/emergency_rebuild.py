# -*- coding: utf-8 -*-
"""emergency_rebuild.py — per-stock multiprocessing timeout (truly killable)"""
import sys, os, time, sqlite3, json, toml, multiprocessing

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

def _analyze_worker(conn, code, target, regime):
    """Runs in child process. Returns result via Pipe."""
    try:
        from core import analyze_one
        r = analyze_one(code, 30, d_today_str=target, _market_regime=regime)
        conn.send(('ok', r))
    except Exception as e:
        conn.send(('error', '{}: {}'.format(type(e).__name__, str(e)[:100])))
    finally:
        conn.close()

def analyze_one_mp(code, target, regime, timeout_sec=30):
    """Run analyze_one in a subprocess with timeout. Returns (result, error)."""
    parent_conn, child_conn = multiprocessing.Pipe(duplex=False)
    p = multiprocessing.Process(target=_analyze_worker, args=(child_conn, code, target, regime))
    p.start()
    p.join(timeout_sec)
    
    if p.is_alive():
        p.terminate()
        p.join(1)
        return (None, 'TIMEOUT {}s'.format(timeout_sec))
    
    if parent_conn.poll():
        status, payload = parent_conn.recv()
        if status == 'ok':
            return (payload, None)
        else:
            return (None, payload)
    return (None, 'NO_RESULT')

if __name__ == '__main__':
    target = sys.argv[1]
    DB = os.path.join(BASE, 'data', 'flywheel.db')
    
    from market_momentum import _market_momentum
    mm = _market_momentum(target_date=target)
    regime = mm[0] if mm else 0
    
    cfg = toml.load(os.path.join(BASE, 'config.toml'))
    all_codes = [s[1] for s in cfg['batch']['stocks']]
    
    db = sqlite3.connect(DB)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA busy_timeout=5000')
    
    ok = err = timeout = skip = 0
    t0 = time.time()
    
    for code in all_codes:
        # Skip if already has good data
        existing = db.execute('SELECT D1_5d FROM predictions WHERE ts_code=? AND T_day=?', (code, target)).fetchone()
        if existing and existing[0] is not None and existing[0] > 0:
            skip += 1
            continue
        
        r, error = analyze_one_mp(code, target, regime, timeout_sec=20)
        
        if error:
            if 'TIMEOUT' in error:
                timeout += 1
                if timeout <= 3:
                    print('  TIMEOUT: %s' % code, flush=True)
            else:
                err += 1
            continue
        
        try:
            sa = r.get('short_aux', {})
            db.execute('DELETE FROM predictions WHERE ts_code=? AND T_day=?', (code, target))
            db.execute(
                'INSERT INTO predictions(run_id,ts_code,T_day,price_T,weight_avg,D1,D1_dir,D1_pattern,D1_label,D1_intensity,D1_confidence,D1_5d,D1_1d,D7_label,wr,cgs,os,vol_ratio,stars,struct,cap,total,short_struct,short_aux_json,fused_signal,fused_note,regime_5d,cgs_short,wr_delta_3d,early_signal,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                ('{}_{}'.format(code, target), code, target, r['price'], r.get('weight_avg',0), r.get('D1',0), r.get('D1_dir',''), r.get('D1_pattern',''), r.get('D1_label',''), r.get('D1_intensity',0), r.get('D1_confidence',''), r.get('D1_5d',0), r.get('D1_1d',0), r.get('D7_label',''),  r.get('wr',0), r.get('cgs',0), r.get('os',0), r.get('vol_ratio',0), r.get('stars',0), r.get('struct',''), r.get('cap',0), r.get('total',0), sa.get('struct_5d',''), json.dumps(sa,default=str), r.get('fused_signal',''), r.get('fused_note',''), regime, r.get('cgs_short',0), r.get('wr_delta_3d',0), 1 if r.get('early_signal') else 0, time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())))
            ok += 1
        except Exception as e:
            err += 1
        db.commit()
        time.sleep(0.05)
    
    d1ok = db.execute('SELECT SUM(CASE WHEN D1_5d>0 THEN 1 ELSE 0 END) FROM predictions WHERE T_day=?', (target,)).fetchone()[0]
    total = db.execute('SELECT COUNT(*) FROM predictions WHERE T_day=?', (target,)).fetchone()[0]
    db.close()
    elapsed = time.time() - t0
    print('%s: %d total (%d new) %d err %d timeout %d skip, D1_5d>0=%d, %.0fs' % (target, total, ok, err, timeout, skip, d1ok or 0, elapsed), flush=True)

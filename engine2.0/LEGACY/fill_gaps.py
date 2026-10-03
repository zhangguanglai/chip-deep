"""fill_gaps.py v1.0.0 — WAL mode, every-row commit, local regime"""
import sys, os, time, sqlite3, json, toml
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core import analyze_one
from market_momentum import _market_momentum

cfg = toml.load('config.toml')
stocks = cfg['batch']['stocks']
target_date = sys.argv[1] if len(sys.argv) > 1 else '20260624'
regime_tuple = _market_momentum(target_date=target_date)
regime = regime_tuple[0] if regime_tuple else 0
print(f'regime={regime} target={target_date} stocks={len(stocks)}')

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'flywheel.db')
db = sqlite3.connect(DB)
db.execute('PRAGMA journal_mode=WAL')
db.execute('PRAGMA busy_timeout=5000')
ok = sk = err = 0
err_types = {}

t0 = time.time()
for i, (name, code, sec) in enumerate(stocks):
    if db.execute('SELECT 1 FROM predictions WHERE ts_code=? AND T_day=?', (code, target_date)).fetchone():
        sk += 1; continue
    try:
        r = analyze_one(code, 30, d_today_str=target_date, _market_regime=regime)
        if r.get('error'):
            err += 1
            k = r['error'][:60]
            err_types[k] = err_types.get(k, 0) + 1
            continue
        sa = r.get('short_aux', {})
        db.execute('INSERT INTO predictions(run_id,ts_code,T_day,price_T,weight_avg,D1,D1_dir,D1_pattern,D1_label,D1_intensity,D1_confidence,D1_5d,D1_1d,D7_label,wr,cgs,os,vol_ratio,stars,struct,cap,total,short_struct,short_aux_json,fused_signal,fused_note,regime_5d,cgs_short,wr_delta_3d,early_signal,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (f'{code}_{target_date}', code, target_date, r['price'], r.get('weight_avg',0), r.get('D1',0), r.get('D1_dir',''), r.get('D1_pattern',''), r.get('D1_label',''), r.get('D1_intensity',0), r.get('D1_confidence',''), r.get('D1_5d',0), r.get('D1_1d',0), r.get('D7_label',''),  r.get('wr',0), r.get('cgs',0), r.get('os',0), r.get('vol_ratio',0), r.get('stars',0), r.get('struct',''), r.get('cap',0), r.get('total',0), sa.get('struct_5d',''), json.dumps(sa,default=str), r.get('fused_signal',''), r.get('fused_note',''), regime, r.get('cgs_short',0), r.get('wr_delta_3d',0), 1 if r.get('early_signal') else 0, time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())))
        ok += 1
    except Exception as e:
        err += 1
        k = f'{type(e).__name__}: {str(e)[:60]}'
        err_types[k] = err_types.get(k, 0) + 1
    db.commit()  # commit every row (WAL makes this cheap)
    if (i+1) % 40 == 0:
        print(f'[{i+1}/{len(stocks)}] ok={ok} sk={sk} err={err}')
    time.sleep(0.3)
db.close()
elapsed = time.time()-t0
print(f'Done: {ok} new {sk} skip {err} err in {elapsed:.0f}s')
print('Error types:')
for k, v in sorted(err_types.items(), key=lambda x: -x[1])[:8]:
    print(f'  {v}x {k}')

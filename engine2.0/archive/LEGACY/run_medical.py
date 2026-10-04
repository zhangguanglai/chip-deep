"""Medical pool daily scan"""
import sys, os, time, sqlite3, json, datetime
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import analyze_one
from pools.config_medical import MEDICAL_CODES, CGS_STRONG, DB_PATH, REGIME_BASE
from pools.medical_momentum import medical_momentum

def run_daily(target_date=None):
    if target_date is None:
        target_date = datetime.date.today().strftime('%Y%m%d')
    regime = medical_momentum(target_date=target_date)
    reg_val = regime[0] if regime else 0
    is_bear = reg_val < REGIME_BASE
    tag = 'bear' if is_bear else 'bull'
    print(f'Medical pool scan: {target_date}')
    print(f'Pool regime: {tag} {reg_val:+.2f}%')
    print(f'Stocks: {len(MEDICAL_CODES)}')
    db = sqlite3.connect(DB_PATH)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('''CREATE TABLE IF NOT EXISTS predictions (
        run_id TEXT, ts_code TEXT, T_day TEXT, price_T REAL,
        D1 REAL, D1_dir TEXT, D1_pattern TEXT, D1_label TEXT,
        D1_intensity INTEGER, D1_confidence TEXT, D1_5d REAL, D1_1d REAL,
        D7_label TEXT, synergy TEXT, wr INTEGER, cgs REAL, os REAL,
        vol_ratio REAL, stars INTEGER, struct TEXT, cap INTEGER,
        total REAL, short_struct TEXT, short_aux_json TEXT,
        fused_signal TEXT, fused_note TEXT, regime_5d REAL,
        grade TEXT, grade_note TEXT, created_at TEXT,
        PRIMARY KEY (ts_code, T_day))''')
    ok = sk = err = 0; t0 = time.time()
    for i, code in enumerate(MEDICAL_CODES):
        if db.execute('SELECT 1 FROM predictions WHERE ts_code=? AND T_day=?', (code, target_date)).fetchone():
            sk += 1; continue
        try:
            r = analyze_one(code, 30, d_today_str=target_date, _market_regime=reg_val, _cgs_strong=CGS_STRONG, _pool_id="medical")
            if r.get('error'): err += 1; continue
            sa = r.get('short_aux', {})
            db.execute('INSERT INTO predictions(run_id,ts_code,T_day,price_T,D1,D1_dir,D1_pattern,D1_label,D1_intensity,D1_confidence,D1_5d,D1_1d,D7_label,synergy,wr,cgs,os,vol_ratio,stars,struct,cap,total,short_struct,short_aux_json,fused_signal,fused_note,regime_5d,grade,grade_note,early_signal,cgs_short,wr_delta_3d,turnover_today,turnover_5d,turnover_chg,weight_avg,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (f'{code}_{target_date}', code, target_date, r['price'], r.get('D1',0), r.get('D1_dir',''), r.get('D1_pattern',''), r.get('D1_label',''), r.get('D1_intensity',0), r.get('D1_confidence',''), r.get('D1_5d',0), r.get('D1_1d',0), r.get('D7_label',''), r.get('synergy',''), r.get('wr',0), r.get('cgs',0), r.get('os',0), r.get('vol_ratio',0), r.get('stars',0), r.get('struct',''), r.get('cap',0), r.get('total',0), sa.get('struct_5d',''), json.dumps(sa,default=str), r.get('fused_signal',''), r.get('fused_note',''), reg_val, r.get('grade',''), r.get('grade_note',''), 1 if r.get('early_signal') else 0, r.get('cgs_short',0) or 0, r.get('wr_delta_3d',0) or 0, r.get('turnover_today',0) or 0, r.get('turnover_5d',0) or 0, r.get('turnover_chg',0) or 0, r.get('weight_avg',0) or 0, time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())))
            ok += 1
        except: err += 1
        db.commit()
        time.sleep(0.1)
        if (i+1) % 20 == 0: print(f'  [{i+1}/{len(MEDICAL_CODES)}] ok={ok} err={err}')
    db.close()
    print(f'Done: {ok} new {sk} skip {err} err in {time.time()-t0:.0f}s')
    db2 = sqlite3.connect(DB_PATH)
    st = db2.execute('SELECT stars,COUNT(*)FROM predictions WHERE T_day=? GROUP BY stars ORDER BY stars DESC', (target_date,)).fetchall()
    if st:
        print(f'Stars:')
        for r in st:
            s = chr(9733)*r[0] if r[0] else '-'
            print(f'  {s}: {r[1]}')
    cov = db2.execute('SELECT COUNT(*)FROM predictions WHERE T_day=?', (target_date,)).fetchone()[0]
    print(f'Coverage: {cov}/{len(MEDICAL_CODES)}')
    db2.close()

if __name__ == '__main__':
    target = sys.argv[1] if len(sys.argv) > 1 else None
    run_daily(target)

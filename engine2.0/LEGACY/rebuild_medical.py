#!/usr/bin/env python
"""医疗池全量重建脚本 — 后台运行，预计耗时 8-10 小时"""
import sys, os, io, time, sqlite3, traceback
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

from core import analyze_one
from pools.medical_momentum import medical_momentum
from pools.config_medical import MEDICAL_CODES, DB_PATH

DB = DB_PATH or 'data/medical.db'
START_TIME = time.time()

# 获取所有交易日
cal_db = sqlite3.connect('data/raw_data.db')
tdays = [r[0] for r in cal_db.execute(
    "SELECT cal_date FROM raw_cal WHERE is_open=1 AND cal_date<='20260703' ORDER BY cal_date"
).fetchall()]
cal_db.close()

print(f'医疗池全量重建: {len(MEDICAL_CODES)} stocks × {len(tdays)} days = {len(MEDICAL_CODES)*len(tdays)} tasks')
print(f'预计耗时: ~{len(MEDICAL_CODES)*len(tdays)*7/3600:.1f} 小时')
print()

db = sqlite3.connect(DB)
total = len(MEDICAL_CODES) * len(tdays)
done = updated = skipped = errors = 0

for td in tdays:
    mm = medical_momentum(target_date=td)
    reg = mm[0] if mm else 0
    
    for code in MEDICAL_CODES:
        done += 1
        try:
            exists = db.execute('SELECT COUNT(*) FROM predictions WHERE ts_code=? AND T_day=?',
                              (code, td)).fetchone()[0]
            if not exists:
                skipped += 1
                continue
            
            r = analyze_one(code, 30, d_today_str=td, _market_regime=reg)
            if r.get('error'):
                errors += 1
                continue
            
            es = 1 if r.get('early_signal') else 0
            db.execute('''UPDATE predictions SET 
                stars=?, early_signal=?, cgs_short=?, wr_delta_3d=?, 
                turnover_5d=?, weight_avg=?, regime_5d=?, 
                D1_pattern=?, D1_intensity=?
                WHERE ts_code=? AND T_day=?''',
                (r.get('stars',0), es, r.get('cgs_short',0), r.get('wr_delta_3d',0),
                 r.get('turnover_5d',0) or 0, r.get('weight_avg',0) or 0, reg,
                 r.get('D1_pattern',''), r.get('D1_intensity',0), code, td))
            updated += 1
        except Exception as e:
            errors += 1
        
        # Progress every 100 updates
        if updated % 100 == 0 and updated > 0:
            elapsed = time.time() - START_TIME
            eta = elapsed / updated * (total - done) if updated > 0 else 0
            db.commit()
            print(f'  [{td}] {updated}/{done} updates ({done/total*100:.0f}%) '
                  f'skip={skipped} err={errors} ETA={eta/3600:.1f}h')

    db.commit()

elapsed = time.time() - START_TIME
print(f'\nDone in {elapsed/3600:.1f}h: {updated} updated, {skipped} skipped, {errors} errors')

# Final stats
v5 = db.execute('SELECT COUNT(*) FROM predictions WHERE correct5 IS NOT NULL').fetchone()[0]
es = db.execute('SELECT COUNT(*) FROM predictions WHERE early_signal=1').fetchone()[0]
s5 = db.execute('SELECT COUNT(*) FROM predictions WHERE stars=5').fetchone()[0]
s4 = db.execute('SELECT COUNT(*) FROM predictions WHERE stars=4').fetchone()[0]
print(f'Final: {v5} verified, {es} early signals, {s5} 5-star, {s4} 4-star')

db.close()

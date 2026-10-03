"""Backfill D1_5d_pattern for medical.db"""
import sys, io, sqlite3, time
sys.path.insert(0, '.')
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
from core import analyze_one
from pools.medical_momentum import medical_momentum
from pools.config_medical import MEDICAL_CODES

med = sqlite3.connect('data/medical.db')
null_days = [r[0] for r in med.execute('SELECT DISTINCT T_day FROM predictions WHERE D1_5d_pattern IS NULL ORDER BY T_day LIMIT 20').fetchall()]
if not null_days:
    print('ALL DONE!')
    med.close()
    exit()

print(f'{len(null_days)}d ({null_days[0]}~{null_days[-1]})')
for td in null_days:
    mm = medical_momentum(target_date=td)
    if mm is None: continue
    reg = mm[0]
    for code in MEDICAL_CODES:
        try:
            r = analyze_one(code, 30, d_today_str=td, _market_regime=reg, _cgs_strong=5, _pool_id='medical')
            med.execute('UPDATE predictions SET D1_5d_pattern=?, D1_5d=? WHERE ts_code=? AND T_day=?',
                       (r.get('D1_5d_pattern','?'), r.get('D1_5d_intensity',0), code, td))
        except: pass
    med.commit()
    print(td)

n = med.execute('SELECT COUNT(*) FROM predictions WHERE D1_5d_pattern IS NOT NULL').fetchone()[0]
rem = med.execute('SELECT COUNT(DISTINCT T_day) FROM predictions WHERE D1_5d_pattern IS NULL').fetchone()[0]
print(f'DONE: {n} records / {rem}d left')
med.close()

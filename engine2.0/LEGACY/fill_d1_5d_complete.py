"""Complete D1_5d backfill — all remaining days"""
import sys, io, sqlite3
sys.path.insert(0, '.')
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
from core import analyze_one
from pools.medical_momentum import medical_momentum
from pools.config_medical import MEDICAL_CODES

med = sqlite3.connect('data/medical.db')

while True:
    days = [r[0] for r in med.execute("SELECT DISTINCT T_day FROM predictions WHERE D1_5d_pattern IS NULL OR D1_5d_pattern='' ORDER BY T_day LIMIT 3").fetchall()]
    if not days:
        break
    for td in days:
        mm = medical_momentum(target_date=td)
        if mm is None:
            print(f'{td}: SKIP (no regime)')
            continue
        reg = mm[0]
        for code in MEDICAL_CODES:
            r = analyze_one(code, 30, d_today_str=td, _market_regime=reg, _cgs_strong=5, _pool_id='medical')
            med.execute("UPDATE predictions SET D1_5d_pattern=?, D1_5d=? WHERE ts_code=? AND T_day=?",
                       (r.get('D1_5d_pattern', ''), r.get('D1_5d_intensity', 0), code, td))
        med.commit()
        print(td, end=' ', flush=True)

n = med.execute("SELECT COUNT(*) FROM predictions WHERE D1_5d_pattern IS NOT NULL AND D1_5d_pattern!=''").fetchone()[0]
total = med.execute('SELECT COUNT(*) FROM predictions').fetchone()[0]
print(f'\nFINAL: {n}/{total} ({n/total*100:.0f}%)')
med.close()

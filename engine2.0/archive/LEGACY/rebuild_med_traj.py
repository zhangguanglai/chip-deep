"""Rebuild medical pool - trajectory data backfill"""
import sys, io, sqlite3, time, json
sys.path.insert(0, '.')
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
from core import analyze_one
from pools.medical_momentum import medical_momentum
from pools.config_medical import MEDICAL_CODES

raw = sqlite3.connect('data/raw_data.db')
med = sqlite3.connect('data/medical.db')

all_days = [r[0] for r in raw.execute(
    "SELECT cal_date FROM raw_cal WHERE is_open=1 AND cal_date<='20260706' AND cal_date>='20260302' ORDER BY cal_date"
).fetchall()]
done = set(r[0] for r in med.execute('SELECT DISTINCT T_day FROM predictions').fetchall())
batch = [d for d in all_days if d not in done]
raw.close()

print(f'Rebuilding {len(batch)} days ({batch[0]}~{batch[-1]})', flush=True)
ok = 0; t0 = time.time()

for td in batch[:15]:  # 15 per batch
    mm = medical_momentum(target_date=td)
    if mm is None:
        print(f'{td}: SKIP (no regime)', flush=True)
        continue
    reg = mm[0]
    
    for code in MEDICAL_CODES:
        r = analyze_one(code, 30, d_today_str=td, _market_regime=reg, _cgs_strong=5, _pool_id='medical')
        if r.get('error'):
            continue
        s = r.get('stars', -1)
        if s < 0:
            continue
        
        med.execute("INSERT OR REPLACE INTO predictions VALUES(" + ",".join(["?"]*52) + ")", (
            f"{code}_{td}", code, td,
            r.get('price', 0), r.get('D1', 0), r.get('D1_dir', ''),
            r.get('D1_5d', 0), r.get('D1_1d', 0), r.get('D7_label', ''),
            r.get('wr', 0), r.get('cgs', 0) or 0,
            r.get('os', 0), r.get('vol_ratio', 0), s,
            r.get('struct', ''), r.get('cap', 0) or 0, r.get('total', 0) or 0,
            '', json.dumps({}, default=str), r.get('fused_signal', ''), r.get('fused_note', ''),
            None, None, None, None, None, None, None, None, None,
            time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), reg,
            r.get('grade', '') or 'medical', r.get('grade_note', '') or '',
            r.get('D1_pattern', ''), r.get('D1_label', ''), r.get('D1_intensity', 0),
            r.get('D1_confidence', ''), r.get('weight_avg', 0) or 0,
            r.get('cgs_short', 0) or 0, r.get('wr_delta_3d', 0) or 0,
            0, r.get('turnover_today', 0) or 0, r.get('turnover_5d', 0) or 0,
            r.get('turnover_chg', 0) or 0, r.get('boost_tag'),
            r.get('d1_p_slope', 0) or 0, r.get('d1_w_wide', 0) or 0,
            r.get('d1_cgs_chip', 0) or 0, None, 0
        ))
        ok += 1
    
    med.commit()
    elapsed = int(time.time() - t0)
    print(f'{td}: {ok} records | {elapsed}s', flush=True)

r = med.execute('SELECT COUNT(*), COUNT(DISTINCT T_day) FROM predictions').fetchone()
rem = [d for d in all_days if d not in set(r[0] for r in med.execute('SELECT DISTINCT T_day FROM predictions').fetchall())]
print(f'\nState: {r[0]} rec / {r[1]}d / {len(rem)} left', flush=True)
med.close()

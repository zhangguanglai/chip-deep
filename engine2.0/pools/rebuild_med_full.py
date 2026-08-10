"""Medical pool full rebuild — runs independently"""
import sys, io, os, sqlite3, time, json, re
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

from core import analyze_one
from pools.medical_momentum import medical_momentum
from pools.config_medical import MEDICAL_CODES, DB_PATH, CGS_STRONG

raw = sqlite3.connect('data/raw_data.db')
all_days = [r[0] for r in raw.execute(
    "SELECT cal_date FROM raw_cal WHERE is_open=1 AND cal_date<='20260706' ORDER BY cal_date"
).fetchall()]
raw.close()

db = sqlite3.connect(DB_PATH)
db.execute('PRAGMA journal_mode=WAL')
total_ok = 0
t_start = time.time()
processed = set(r[0] for r in db.execute('SELECT DISTINCT T_day FROM predictions').fetchall())

print(f'Medical rebuild: {len(MEDICAL_CODES)} stocks x {len(all_days)} days')
print(f'Already done: {len(processed)} days')
print()

for td in all_days:
    if td in processed:
        continue
    
    mm = medical_momentum(target_date=td)
    reg = mm[0] if mm else 0
    day_ok = 0
    day_t0 = time.time()
    
    for code in MEDICAL_CODES:
        try:
            r = analyze_one(code, 30, d_today_str=td, _market_regime=reg,
                          _cgs_strong=CGS_STRONG, _pool_id='medical')
            if r.get('error') or r.get('stars', 0) <= 0:
                continue
            
            es = 1 if r.get('early_signal') else 0
            db.execute('''INSERT OR REPLACE INTO predictions VALUES
                (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (f'{code}_{td}', code, td,
                 r.get('price', 0), r.get('weight_avg', 0) or 0,
                 r.get('D1', 0), r.get('D1_dir', ''), r.get('D1_pattern', ''),
                 r.get('D1_label', ''), r.get('D1_intensity', 0), r.get('D1_confidence', ''),
                 r.get('D1_5d', 0), r.get('D1_1d', 0), r.get('D7_label', ''),
                 r.get('wr', 0), r.get('cgs', 0) or 0,
                 r.get('os', 0), r.get('vol_ratio', 0), r.get('stars', 0),
                 r.get('struct', ''), r.get('cap', 0) or 0, r.get('total', 0) or 0,
                 '', json.dumps({}, default=str),
                 r.get('fused_signal', ''), r.get('fused_note', ''), reg,
                 r.get('cgs_short', 0) or 0, r.get('wr_delta_3d', 0) or 0, es,
                 r.get('turnover_today', 0) or 0, r.get('turnover_5d', 0) or 0,
                 r.get('turnover_chg', 0) or 0,
                 r.get('boost_tag'),
                 None, None, None, None,
                 time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())))
            day_ok += 1
        except:
            pass
    
    db.commit()
    total_ok += day_ok
    elapsed = int(time.time() - t_start)
    rate = total_ok / (elapsed / 60) if elapsed > 0 else 0
    print(f'{td}: {day_ok} sig | reg={reg:+.2f}% | total={total_ok} | {elapsed}s ({rate:.0f}/min)')

# Final stats
r = db.execute('SELECT COUNT(*), COUNT(DISTINCT ts_code), COUNT(DISTINCT T_day) FROM predictions').fetchone()
total_s = int(time.time() - t_start)
print(f'\n=== DONE: {r[0]} rec / {r[1]} stk / {r[2]} days in {total_s}s ({total_s/60:.0f}min) ===')

for s in [5, 4, 3, 2, 1]:
    n = db.execute('SELECT COUNT(*) FROM predictions WHERE stars=?', (s,)).fetchone()[0]
    if n:
        print(f'  {s}*: {n}')

es_cnt = db.execute('SELECT COUNT(*) FROM predictions WHERE early_signal=1').fetchone()[0]
print(f'  Early signals: {es_cnt}')

# T+5 verification
print('\nVerifying T+5...')
v_ok = 0
records = db.execute("SELECT ts_code, T_day, price_T FROM predictions WHERE correct5 IS NULL AND T_day < '20260702'").fetchall()
raw2 = sqlite3.connect('data/raw_data.db')
for code, tday, price_t in records:
    cal = raw2.execute(
        "SELECT cal_date FROM raw_cal WHERE is_open=1 AND cal_date > ? ORDER BY cal_date LIMIT 5",
        (tday,)
    ).fetchall()
    if len(cal) < 5:
        continue
    t5 = cal[-1][0]
    t5_close = raw2.execute(
        'SELECT close FROM raw_daily WHERE ts_code=? AND trade_date=?', (code, t5)
    ).fetchone()
    if not t5_close or not price_t:
        continue
    chg5 = round((t5_close[0] / price_t - 1) * 100, 2)
    correct = 1 if chg5 > 0 else 0
    db.execute('UPDATE predictions SET correct5=?, chg5=? WHERE ts_code=? AND T_day=?',
               (correct, chg5, code, tday))
    v_ok += 1
    if v_ok % 1000 == 0:
        db.commit()

db.commit()
raw2.close()

v_total = db.execute('SELECT COUNT(*) FROM predictions WHERE correct5 IS NOT NULL').fetchone()[0]
print(f'T+5 verified: {v_total}')

# Star accuracy
for s in [5, 4, 3, 2, 1]:
    r = db.execute('''SELECT COUNT(*), ROUND(AVG(CASE WHEN correct5=1 THEN 1.0 ELSE 0 END)*100,1),
        ROUND(AVG(chg5),2) FROM predictions WHERE stars=? AND correct5 IS NOT NULL''', (s,)).fetchone()
    if r[0] >= 5:
        print(f'  {s}* T+5: n={r[0]} acc={r[1]}% avg={r[2]:+.2f}%')

db.close()
print('\nRebuild complete.')

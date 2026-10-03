"""Backfill missing trading days into tech.db — simulates run_daily for all gaps.
Usage: python backfill_tech_gaps.py
"""
import sys, io, os, time, sqlite3, toml
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
from core import analyze_one
from market_momentum import _market_momentum

def backfill():
    tech = sqlite3.connect(os.path.join(os.path.dirname(__file__), 'data', 'tech.db'))
    raw = sqlite3.connect(os.path.join(os.path.dirname(__file__), 'data', 'raw_data.db'))
    cfg = toml.load(os.path.join(os.path.dirname(__file__), 'config.toml'))
    codes = [s[1] for s in cfg['batch']['stocks']]
    cols = [c[1] for c in tech.execute('PRAGMA table_info(predictions)').fetchall()]

    all_days = [r[0] for r in raw.execute("SELECT DISTINCT trade_date FROM raw_daily GROUP BY trade_date HAVING COUNT(DISTINCT ts_code)>=170 AND trade_date>='20260112' ORDER BY trade_date").fetchall()]
    db_days = set(r[0] for r in tech.execute('SELECT DISTINCT T_day FROM predictions').fetchall())
    missing = [d for d in all_days if d not in db_days]
    print(f'待回填: {len(missing)} 天 {missing}', flush=True)
    if not missing:
        print('无缺口，跳过')
        tech.close(); raw.close()
        return

    total_ok = 0
    for td in missing:
        reg = _market_momentum(target_date=td)
        reg_v = reg[0] if reg else 0
        day_ok = 0
        for code in codes:
            try:
                r = analyze_one(code, 30, d_today_str=td, _market_regime=reg_v)
                if r.get('error') or r.get('stars', 0) <= 0:
                    continue
                s = r.get('stars', 0)
                _m = {c: None for c in cols}
                for c in cols:
                    if c == 'run_id': _m[c] = f'{code}_{td}'
                    elif c == 'ts_code': _m[c] = code
                    elif c == 'T_day': _m[c] = td
                    elif c == 'price_T': _m[c] = r.get('price', 0)
                    elif c == 'D1': _m[c] = r.get('D1', 0)
                    elif c == 'D1_dir': _m[c] = r.get('D1_dir', '')
                    elif c == 'D1_5d': _m[c] = r.get('D1_5d', 0)
                    elif c == 'D1_1d': _m[c] = r.get('D1_1d', 0)
                    elif c == 'D7_label': _m[c] = r.get('D7_label', '')
                    elif c == 'synergy': _m[c] = r.get('synergy', '')
                    elif c == 'wr': _m[c] = r.get('wr', 0)
                    elif c == 'cgs': _m[c] = r.get('cgs', 0) or 0
                    elif c == 'os': _m[c] = r.get('os', 0)
                    elif c == 'vol_ratio': _m[c] = r.get('vol_ratio', 0)
                    elif c == 'stars': _m[c] = s
                    elif c == 'struct': _m[c] = r.get('struct', '')
                    elif c == 'cap': _m[c] = r.get('cap', 0) or 0
                    elif c == 'total': _m[c] = r.get('total', 0) or 0
                    elif c == 'grade': _m[c] = r.get('grade', '') or 'tech'
                    elif c == 'grade_note': _m[c] = r.get('grade_note', '') or ''
                    elif c == 'D1_pattern': _m[c] = r.get('D1_pattern', '')
                    elif c == 'D1_label': _m[c] = r.get('D1_label', '')
                    elif c == 'D1_intensity': _m[c] = r.get('D1_intensity', 0)
                    elif c == 'D1_confidence': _m[c] = r.get('D1_confidence', '')
                    elif c == 'weight_avg': _m[c] = r.get('weight_avg', 0) or 0
                    elif c == 'cgs_short': _m[c] = r.get('cgs_short', 0) or 0
                    elif c == 'wr_delta_3d': _m[c] = r.get('wr_delta_3d', 0) or 0
                    elif c == 'regime_5d': _m[c] = reg_v
                    elif c == 'created_at': _m[c] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
                    elif c == 'd1_p_slope': _m[c] = r.get('d1_p_slope', 0) or 0
                    elif c == 'd1_w_wide': _m[c] = r.get('d1_w_wide', 0) or 0
                    elif c == 'd1_cgs_chip': _m[c] = r.get('d1_cgs_chip', 0) or 0
                    elif c == 'fresh_5': _m[c] = 1 if r.get('fresh_5') else 0
                    elif c == 'D1_5d_pattern': _m[c] = r.get('D1_5d_pattern', '') or ''
                    elif c == 'cgs_tier': _m[c] = r.get('cgs_tier', '') or ''
                    elif c == 'os_tag': _m[c] = r.get('os_tag', '') or ''
                    elif c == 'boost_tag': _m[c] = r.get('boost_tag', '') or ''
                    elif c == 'turnover_today': _m[c] = r.get('turnover_today', 0) or 0
                    elif c == 'turnover_5d': _m[c] = r.get('turnover_5d', 0) or 0
                    elif c == 'turnover_chg': _m[c] = r.get('turnover_chg', 0) or 0
                    elif c == 'struct_short': _m[c] = r.get('struct_short', '') or ''
                    elif c == 'cap_short': _m[c] = r.get('cap_short', 0) or 0
                ph = ','.join(['?'] * len(cols))
                tech.execute(f'INSERT OR REPLACE INTO predictions({",".join(cols)}) VALUES({ph})', [_m[c] for c in cols])
                day_ok += 1
            except Exception:
                pass
        tech.commit()
        total_ok += day_ok
        print(f'  {td}: +{day_ok} 信号 | 累计{total_ok}', flush=True)

    r = tech.execute('SELECT COUNT(*), COUNT(DISTINCT T_day) FROM predictions').fetchone()
    print(f'完成: {r[0]} 条 / {r[1]} 天', flush=True)
    tech.close(); raw.close()

if __name__ == '__main__':
    backfill()

"""Medical pool momentum - independent regime_5d (v2.1 cached)"""
import sys, os, sqlite3, datetime
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from configs.medical import CODES as MEDICAL_CODES, REGIME_BASE

def medical_momentum(target_date=None):
    if target_date is None:
        target_date = datetime.date.today().strftime('%Y%m%d')
    
    raw_db = sqlite3.connect(os.path.join(os.path.dirname(__file__), '..', 'data', 'raw_data.db'))
    
    all_days = [r[0] for r in raw_db.execute(
        "SELECT cal_date FROM raw_cal WHERE is_open=1 AND cal_date<=? ORDER BY cal_date", (target_date,)
    ).fetchall()]
    if len(all_days) < 6:
        raw_db.close()
        return None
    
    start = all_days[-6]
    
    chg_vals = []
    for code in MEDICAL_CODES:
        rows = raw_db.execute(
            "SELECT close FROM raw_daily WHERE ts_code=? AND trade_date IN (?,?) ORDER BY trade_date",
            (code, start, target_date)
        ).fetchall()
        if len(rows) >= 2:
            p_old = rows[0][0]
            p_new = rows[-1][0]
            if p_old and p_old > 0 and p_new and p_new > 0:
                chg = (p_new / p_old - 1) * 100
                if abs(chg) < 50:
                    chg_vals.append(chg)
    
    raw_db.close()
    
    if len(chg_vals) < 5:
        return None
    
    avg = round(sum(chg_vals) / len(chg_vals), 2)
    up = sum(1 for v in chg_vals if v > 0)
    return (avg, up, len(chg_vals), avg > REGIME_BASE)

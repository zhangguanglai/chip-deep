"""Fix report.py _get_bt: query predictions table instead of verification_history"""
import sys

def fix(path):
    with open(path, 'r', encoding='utf-8') as f:
        c = f.read()

    old = '''def _get_bt(pool_id, stars_int, horizon=5):
    import sqlite3, os
    try:
        db_name = 'medical.db' if pool_id == 'medical' else 'tech.db'
        db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', db_name)
        fly = sqlite3.connect(db_path)
        label = 'T+10' if horizon > 5 else 'T+5'
        kw = '%' + pool_id + '_' + str(stars_int) + '*'
        if stars_int == 0:
            kw = '%' + pool_id + '_ALL'
        r = fly.execute(
            'SELECT verified, correct, acc, avg_chg, avg_correct_chg, avg_wrong_chg FROM verification_history '
            'WHERE run_at LIKE ? AND label=? ORDER BY run_at DESC LIMIT 1',
            (kw, label)
        ).fetchone()
        fly.close()
        if r:
            return {'n': r[0], 'acc': round(r[2], 1), 'avg': round(r[3], 2), 'ok': round(r[4], 2), 'bad': round(r[5], 2)}
    except:
        pass
    return {'n':0,'acc':0,'avg':0,'ok':0,'bad':0}'''

    new = '''def _get_bt(pool_id, stars_int, horizon=5):
    """Read backtest stats from predictions table (T+5 or T+10 window).
    Returns {n, acc, avg, ok, bad} for the given star level."""
    import sqlite3, os
    try:
        db_name = 'medical.db' if pool_id == 'medical' else 'tech.db'
        db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', db_name)
        fly = sqlite3.connect(db_path)
        if horizon > 5:
            corr, chg = 'correct10', 'chg10'
        else:
            corr, chg = 'correct5', 'chg5'
        r = fly.execute(
            f'SELECT COUNT(*), ROUND(AVG(CASE WHEN {corr}=1 THEN 1.0 ELSE 0 END)*100,1), '
            f'ROUND(AVG({chg}),2), ROUND(AVG(CASE WHEN {corr}=1 THEN {chg} END),2), '
            f'ROUND(AVG(CASE WHEN {corr}=0 THEN {chg} END),2) '
            f'FROM predictions WHERE stars={stars_int} AND {corr} IS NOT NULL'
        ).fetchone()
        fly.close()
        if r and r[0] >= 5:
            return {'n': r[0], 'acc': r[1], 'avg': r[2], 'ok': r[3], 'bad': r[4]}
    except:
        pass
    return {'n':0,'acc':0,'avg':0,'ok':0,'bad':0}'''

    if old not in c:
        print('WARN: _get_bt pattern not found, aborting')
        return False
    c = c.replace(old, new)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(c)
    print('report.py: _get_bt now queries predictions table directly')
    return True

if __name__ == '__main__':
    fix(sys.argv[1])

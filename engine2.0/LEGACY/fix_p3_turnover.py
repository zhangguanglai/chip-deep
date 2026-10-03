"""P3: core.py — add turnover_today & turnover_chg, return in dict"""
import sys

def fix(path):
    with open(path, 'r', encoding='utf-8') as f:
        c = f.read()

    # 1. Extend turnover block: compute today + chg (5d vs 20d)
    old = '''    _turnover_5d = 0
    if len(td) >= 5:
        try:
            _trdb = __import__('sqlite3').connect('data/raw_data.db')
            _qd = ','.join(['?']*5)
            _tr = [r[0] for r in _trdb.execute('SELECT turnover_rate FROM raw_turnover WHERE ts_code=? AND trade_date IN (' + _qd + ')', [ts_code] + td[-5:]).fetchall() if r[0] is not None]
            if len(_tr) >= 3: _turnover_5d = sum(_tr) / len(_tr)
            _trdb.close()
        except: pass'''
    new = '''    _turnover_5d = 0
    _turnover_today = 0
    _turnover_chg = 0.0
    if len(td) >= 5:
        try:
            _trdb = __import__('sqlite3').connect('data/raw_data.db')
            _qd = ','.join(['?']*5)
            _tr = [r[0] for r in _trdb.execute('SELECT turnover_rate FROM raw_turnover WHERE ts_code=? AND trade_date IN (' + _qd + ')', [ts_code] + td[-5:]).fetchall() if r[0] is not None]
            if len(_tr) >= 3: _turnover_5d = sum(_tr) / len(_tr)
            if _tr:
                _turnover_today = _tr[-1]  # latest day turnover
            # 5d avg vs 20d avg change
            _qd20 = ','.join(['?']*20)
            _tr20 = [r[0] for r in _trdb.execute('SELECT turnover_rate FROM raw_turnover WHERE ts_code=? AND trade_date IN (' + _qd20 + ')', [ts_code] + td[-20:]).fetchall() if r[0] is not None]
            if len(_tr20) >= 10 and len(_tr) >= 3:
                _avg20 = sum(_tr20) / len(_tr20)
                if _avg20 > 0:
                    _turnover_chg = round((_turnover_5d / _avg20 - 1) * 100, 1)
            _trdb.close()
        except: pass'''
    if old not in c:
        print('WARN: turnover block not found')
        return False
    c = c.replace(old, new)

    # 2. Return dict: add turnover_today & turnover_chg
    old_r = "'turnover_5d': round(_turnover_5d, 1) if '_turnover_5d' in dir() else 0"
    new_r = "'turnover_5d': round(_turnover_5d, 1) if '_turnover_5d' in dir() else 0, 'turnover_today': round(_turnover_today, 2) if '_turnover_today' in dir() else 0, 'turnover_chg': _turnover_chg if '_turnover_chg' in dir() else 0.0"
    if old_r not in c:
        print('WARN: return dict key not found')
        return False
    c = c.replace(old_r, new_r)

    with open(path, 'w', encoding='utf-8') as f:
        f.write(c)
    print('core.py: turnover_today/chg added')
    return True

if __name__ == '__main__':
    fix(sys.argv[1])

"""raw_data.py - Tushare local data warehouse v1.0.0 (WAL mode)"""
import sqlite3, os, time, tushare as ts, datetime

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data/raw_data.db')

def _get_db():
    db = sqlite3.connect(DB_PATH)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA busy_timeout=5000')
    db.execute('CREATE TABLE IF NOT EXISTS raw_daily (ts_code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL, PRIMARY KEY (ts_code, trade_date))')
    db.execute('CREATE TABLE IF NOT EXISTS raw_chips (ts_code TEXT, trade_date TEXT, price REAL, percent REAL, PRIMARY KEY (ts_code, trade_date, price))')
    db.execute('CREATE TABLE IF NOT EXISTS raw_perf (ts_code TEXT, trade_date TEXT, weight_avg REAL, winner_rate REAL, PRIMARY KEY (ts_code, trade_date))')
    db.execute('CREATE TABLE IF NOT EXISTS raw_basic (ts_code TEXT PRIMARY KEY, name TEXT, market TEXT, list_date TEXT, total_share REAL)')
    db.execute('CREATE TABLE IF NOT EXISTS raw_cal (cal_date TEXT PRIMARY KEY, is_open INTEGER)')
    db.commit()
    return db

class TushareLocalProvider:
    def __init__(self, token=None):
        self._pro = ts.pro_api(token or os.environ.get('TUSHARE_TOKEN', ''), timeout=15)
    
    def trade_cal(self, exchange='SSE', start_date=None, end_date=None):
        db = _get_db()
        rows = db.execute('SELECT cal_date, is_open FROM raw_cal WHERE cal_date BETWEEN ? AND ?', (start_date, end_date)).fetchall()
        if len(rows) >= 10:
            db.close()
            import pandas as pd
            return pd.DataFrame(rows, columns=['cal_date','is_open'])
        db.close()
        df = self._pro.trade_cal(exchange=exchange, start_date=start_date, end_date=end_date)
        if df is not None and len(df) > 0:
            db2 = _get_db()
            for _, r in df.iterrows():
                db2.execute('INSERT OR IGNORE INTO raw_cal VALUES(?,?)', (r['cal_date'], int(r['is_open'])))
            db2.commit(); db2.close()
        return df
    
    def stock_basic(self, ts_code=None, fields=None):
        db = _get_db()
        if ts_code:
            row = db.execute('SELECT * FROM raw_basic WHERE ts_code=?', (ts_code,)).fetchone()
            if row:
                db.close()
                import pandas as pd
                return pd.DataFrame([row], columns=['ts_code','name','market','list_date','total_share'])
        db.close()
        df = self._pro.stock_basic(ts_code=ts_code, fields='ts_code,name,market,list_date,total_share')
        if df is not None and len(df) > 0:
            db2 = _get_db()
            for _, r in df.iterrows():
                db2.execute('INSERT OR REPLACE INTO raw_basic VALUES(?,?,?,?,?)', (r['ts_code'], r['name'], r.get('market',''), r.get('list_date',''), r.get('total_share',0)))
            db2.commit(); db2.close()
        return df
    
    def daily(self, ts_code=None, start_date=None, end_date=None, fields=None):
        db = _get_db()
        rows = db.execute('SELECT ts_code, trade_date, open, high, low, close, vol, amount FROM raw_daily WHERE ts_code=? AND trade_date BETWEEN ? AND ?', (ts_code, start_date, end_date)).fetchall()
        cached_end = rows[-1][1] if rows else None
        if len(rows) >= 3 and cached_end and str(cached_end) >= str(end_date):
            db.close()
            import pandas as pd
            return pd.DataFrame(rows, columns=['ts_code','trade_date','open','high','low','close','vol','amount'])
        db.close()
        df = self._pro.daily(ts_code=ts_code, start_date=start_date, end_date=end_date)
        if df is not None and len(df) > 0:
            db2 = _get_db()
            for _, r in df.iterrows():
                db2.execute('INSERT OR IGNORE INTO raw_daily VALUES(?,?,?,?,?,?,?,?)', (r['ts_code'], r['trade_date'], float(r['open']), float(r['high']), float(r['low']), float(r['close']), float(r['vol']), float(r.get('amount',0))))
            db2.commit(); db2.close()
        return df
    
    def cyq_chips(self, ts_code=None, trade_date=None):
        db = _get_db()
        rows = db.execute('SELECT price, percent FROM raw_chips WHERE ts_code=? AND trade_date=? ORDER BY price', (ts_code, trade_date)).fetchall()
        if len(rows) > 0:
            db.close()
            import pandas as pd
            return pd.DataFrame(rows, columns=['price','percent'])
        db.close()
        df = self._pro.cyq_chips(ts_code=ts_code, trade_date=trade_date)
        if df is not None and len(df) > 0:
            db2 = _get_db()
            for _, r in df.iterrows():
                db2.execute('INSERT OR IGNORE INTO raw_chips VALUES(?,?,?,?)', (ts_code, trade_date, float(r['price']), float(r['percent'])))
            db2.commit(); db2.close()
        return df
    
    def cyq_perf(self, ts_code=None, start_date=None, end_date=None):
        db = _get_db()
        rows = db.execute('SELECT ts_code, trade_date, weight_avg, winner_rate FROM raw_perf WHERE ts_code=? AND trade_date BETWEEN ? AND ?', (ts_code, start_date, end_date)).fetchall()
        cached_end = rows[-1][1] if rows else None
        if len(rows) >= 3 and cached_end and str(cached_end) >= str(end_date):
            db.close()
            import pandas as pd
            return pd.DataFrame(rows, columns=['ts_code','trade_date','weight_avg','winner_rate'])
        db.close()
        df = self._pro.cyq_perf(ts_code=ts_code, start_date=start_date, end_date=end_date)
        if df is not None and len(df) > 0:
            db2 = _get_db()
            for _, r in df.iterrows():
                db2.execute('INSERT OR IGNORE INTO raw_perf VALUES(?,?,?,?)', (r['ts_code'], r['trade_date'], float(r['weight_avg']), float(r['winner_rate'])))
            db2.commit(); db2.close()
        return df
    
    def download_pool(self, pool_codes, start_date, end_date):
        print(f'Downloading {len(pool_codes)} stocks {start_date}~{end_date}...')
        for i, code in enumerate(pool_codes):
            try:
                self.daily(ts_code=code, start_date=start_date, end_date=end_date)
                self.cyq_perf(ts_code=code, start_date=start_date, end_date=end_date)
            except Exception: pass
            if (i+1)%20==0: print(f'  daily+perf: {i+1}/{len(pool_codes)}')
            time.sleep(0.3)
        for i, code in enumerate(pool_codes):
            cal = self.trade_cal(start_date=start_date, end_date=end_date)
            tdays = sorted(cal[cal['is_open']==1]['cal_date'].tolist())
            for td in tdays:
                try:
                    db = _get_db()
                    n = db.execute('SELECT 1 FROM raw_chips WHERE ts_code=? AND trade_date=?', (code,td)).fetchone()
                    db.close()
                    if not n: self.cyq_chips(ts_code=code, trade_date=td); time.sleep(0.5)
                except Exception: pass
            if (i+1)%10==0: print(f'  chips: {i+1}/{len(pool_codes)}')

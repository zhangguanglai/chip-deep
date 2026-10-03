"""Daily data downloader — v2.7
Usage:
    python download_today.py              # tech pool (default)
    python download_today.py --pool medical
    python download_today.py --date 20260713
"""
import sys, io, os, sqlite3, time, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
import tushare as ts

def download_daily(pool_name="tech", target_date=None):
    from core import auto_detect_today
    if target_date is None:
        target_date = auto_detect_today()
    
    if pool_name == "tech":
        from configs.tech import CODES
    else:
        from configs.medical import CODES
    
    raw = sqlite3.connect(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'raw_data.db'))
    
    # Check existing
    existing = raw.execute('SELECT COUNT(DISTINCT ts_code) FROM raw_daily WHERE trade_date=?', (target_date,)).fetchone()[0]
    print(f'{target_date}: {existing}/{len(CODES)} stocks cached')
    
    if existing >= len(CODES) * 0.9:
        raw.close()
        print('Already sufficient, no download needed')
        return
    
    # Download daily
    pro = ts.pro_api(os.environ.get('TUSHARE_TOKEN', ''))
    ok = 0
    print(f'Downloading daily for {len(CODES)} stocks...')
    for code in CODES:
        try:
            df = pro.daily(ts_code=code, start_date=target_date, end_date=target_date,
                          fields='ts_code,trade_date,open,high,low,close,vol,amount')
            if df is not None and len(df) > 0:
                r = df.iloc[0]
                raw.execute('INSERT OR IGNORE INTO raw_daily VALUES(?,?,?,?,?,?,?,?)',
                           (r['ts_code'], r['trade_date'], float(r['open']), float(r['high']),
                            float(r['low']), float(r['close']), float(r['vol']), float(r['amount'])))
                ok += 1
        except Exception as e:
            if 'Frequency' in str(e):
                print('Rate limited, waiting 60s...')
                time.sleep(60)
        if ok % 30 == 0:
            raw.commit()
            print(f'  {ok}/{len(CODES)}', flush=True)
        time.sleep(0.2)
    
    raw.commit()
    final = raw.execute('SELECT COUNT(DISTINCT ts_code) FROM raw_daily WHERE trade_date=?', (target_date,)).fetchone()[0]
    print(f'Done: {final}/{len(CODES)} stocks')
    
    # Also download perf if needed
    perf = raw.execute('SELECT COUNT(DISTINCT ts_code) FROM raw_perf WHERE trade_date=?', (target_date,)).fetchone()[0]
    if perf < 100:
        print(f'Downloading perf ({perf} cached)...')
        ok2 = 0
        for code in CODES:
            try:
                df = pro.cyq_perf(ts_code=code, start_date=target_date, end_date=target_date)
                if df is not None and len(df) > 0:
                    r = df.iloc[0]
                    raw.execute('INSERT OR IGNORE INTO raw_perf VALUES(?,?,?,?)',
                               (r['ts_code'], r['trade_date'], float(r['weight_avg']), float(r['winner_rate'])))
                    ok2 += 1
            except Exception: pass
            time.sleep(0.15)
            if ok2 % 30 == 0: raw.commit()
        raw.commit()
        print(f'Perf: {raw.execute("SELECT COUNT(DISTINCT ts_code) FROM raw_perf WHERE trade_date=?", (target_date,)).fetchone()[0]} stocks')
    
    raw.close()

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--pool', default='tech')
    p.add_argument('--date', default=None)
    args = p.parse_args()
    download_daily(args.pool, args.date)

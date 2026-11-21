"""add_stock.py — 一键加股票入池 (v1.0.0)
Usage:
  python add_stock.py <ts_code> [name] [sector]
Examples:
  python add_stock.py 000725.SZ  # 自动查询名称+行业
  python add_stock.py 000725.SZ "京东方A" "元器件"
"""
import sys, os, toml, sqlite3, time
from chipdeep.paths import CONFIG_TOML, DATA_DIR, RAW_DB

CFG_PATH = CONFIG_TOML
RAW_DB = os.path.join(DATA_DIR, 'raw_data.db')
DAYS_HISTORY = 120

def fetch_stock_info(ts_code):
    """Query stock_basic for name and sector."""
    import tushare as ts
    pro = ts.pro_api(os.environ['TUSHARE_TOKEN'])
    df = pro.stock_basic(ts_code=ts_code, fields='ts_code,name,industry')
    if len(df) == 0:
        raise ValueError(f'{ts_code} not found in stock_basic')
    r = df.iloc[0]
    return r['name'], r.get('industry', '未知')

def add_to_config(ts_code, name, sector):
    """Append to config.toml batch.stocks if not already present."""
    cfg = toml.load(CFG_PATH)
    existing = {s[1] for s in cfg['batch']['stocks']}
    if ts_code in existing:
        print(f'  {ts_code} already in config.toml, skipping')
        return False
    cfg['batch']['stocks'].append([name, ts_code, sector])
    with open(CFG_PATH, 'w', encoding='utf-8') as f:
        toml.dump(cfg, f)
    print(f'  Added {name} ({ts_code}) [{sector}] to config.toml')
    return True

def update_raw_data(ts_code):
    """Fill chip/daily/perf history into raw_data.db."""
    from chipdeep.storage.raw_data import TushareLocalProvider
    p = TushareLocalProvider()
    
    print(f'  Downloading daily data ({DAYS_HISTORY}d)...', flush=True)
    t0 = time.time()
    import datetime
    from dateutil.relativedelta import relativedelta
    today = datetime.date.today().strftime('%Y%m%d')
    start = (datetime.date.today() - relativedelta(days=DAYS_HISTORY)).strftime('%Y%m%d')
    
    print(f'  Downloading daily data ({start}~{today})...', flush=True)
    t0 = time.time()
    p.daily(ts_code=ts_code, start_date=start, end_date=today)
    print(f'    done in {time.time()-t0:.0f}s')
    
    print(f'  Downloading perf data...', flush=True)
    t0 = time.time()
    p.cyq_perf(ts_code=ts_code, start_date=start, end_date=today)
    print(f'    done in {time.time()-t0:.0f}s')
    
    print(f'  Downloading chip data (iterating dates)...', flush=True)
    t0 = time.time()
    for d in range(DAYS_HISTORY):
        td = (datetime.date.today() - datetime.timedelta(days=d)).strftime('%Y%m%d')
        try: p.cyq_chips(ts_code=ts_code, trade_date=td)
        except Exception:  # noqa: BLE001 - 历史筹码预取为尽力而为，单日失败不阻断加标的
            pass
    print(f'    done in {time.time()-t0:.0f}s')
    
    return True

def verify(ts_code):
    """Run a quick analysis to confirm everything works."""
    from chipdeep.engine.core import analyze_one
    r = analyze_one(ts_code, 30)
    if r.get('error'):
        print(f'  ⚠️ Analysis returned: {r["error"]}')
    else:
        print(f'  ✅ Analysis OK: stars={r.get("stars")} {r.get("D1_pattern")} cgs={r.get("cgs"):+.1f}%')

def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    
    ts_code = sys.argv[1].upper()
    if '.' not in ts_code:
        print(f'ERROR: Provide full ts_code (e.g. 000725.SZ)')
        sys.exit(1)
    
    print(f'{"="*50}')
    print(f'  Adding {ts_code} to chip-deep pool')
    print(f'{"="*50}')
    
    # Step 1: Fetch info
    print('\n[1/4] Fetching stock info...')
    name = sys.argv[2] if len(sys.argv) > 2 else None
    sector = sys.argv[3] if len(sys.argv) > 3 else None
    if not name or not sector:
        fetched_name, fetched_sector = fetch_stock_info(ts_code)
        name = name or fetched_name
        sector = sector or fetched_sector
        print(f'  Name: {name}')
        print(f'  Sector: {sector}')
    
    # Step 2: Add to config
    print('\n[2/4] Adding to config.toml...')
    added = add_to_config(ts_code, name, sector)
    if not added:
        print('  (already in config, continuing)')
    
    # Step 3: Fill raw data
    print('\n[3/4] Filling raw_data.db...')
    update_raw_data(ts_code)
    
    # Step 4: Verify
    print('\n[4/4] Verifying...')
    verify(ts_code)
    
    print(f'\n{"="*50}')
    print(f'  ✅ {name} ({ts_code}) added to pool')
    print(f'  Next: run_flywheel_daily.py will include it automatically')
    print(f'{"="*50}')

if __name__ == '__main__':
    main()

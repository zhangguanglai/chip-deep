"""Medical pool chips data downloader — resume-able, batch-committed"""
import sys, io, os, sqlite3, time, re
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
from raw_data import TushareLocalProvider

CHECKPOINT = os.path.join(os.path.dirname(__file__), '_chips_checkpoint.txt')
LOG = os.path.join(os.path.dirname(__file__), '_chips_download.log')

def log(msg):
    print(msg, flush=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(msg + '\n')

# Load codes
with open(os.path.join(os.path.dirname(__file__), 'config_medical.py'), encoding='utf-8') as f:
    codes = re.findall(r'"(\d+\.(?:SZ|SH))"', f.read())
codes = list(dict.fromkeys(codes))

# Get trading days
raw = sqlite3.connect(os.path.join(os.path.dirname(__file__), '..', 'data', 'raw_data.db'))
all_days = [r[0] for r in raw.execute(
    "SELECT cal_date FROM raw_cal WHERE is_open=1 AND cal_date<='20260706' ORDER BY cal_date"
).fetchall()]

# Build task list: all (code, date) pairs NOT already in raw_chips
log(f'Building task list: {len(codes)} stocks x {len(all_days)} days...')
existing = set()
for td in all_days:
    for code in codes:
        if raw.execute('SELECT 1 FROM raw_chips WHERE ts_code=? AND trade_date=?', (code, td)).fetchone():
            existing.add((code, td))
raw.close()

all_tasks = [(c, d) for d in all_days for c in codes if (c, d) not in existing]
total = len(codes) * len(all_days)
log(f'Need {len(all_tasks)}/{total} chips downloads ({len(all_tasks)/total*100:.1f}% missing)')

# Load checkpoint (last completed index)
start_idx = 0
if os.path.exists(CHECKPOINT):
    with open(CHECKPOINT) as f:
        start_idx = int(f.read().strip())
    log(f'Resuming from task {start_idx}/{len(all_tasks)}')

if start_idx >= len(all_tasks):
    log('All tasks already completed!')
    sys.exit(0)

# Download in batches of 150 (stays under rate limit, commits every batch)
BATCH = 150
p = TushareLocalProvider()
ok = fail = 0
t_start = time.time()

for i in range(start_idx, len(all_tasks), BATCH):
    batch = all_tasks[i:i+BATCH]
    batch_ok = batch_fail = 0
    batch_t0 = time.time()
    
    for code, td in batch:
        try:
            df = p.cyq_chips(ts_code=code, trade_date=td)
            if df is not None and len(df) > 0:
                batch_ok += 1
            else:
                batch_fail += 1
        except Exception as e:
            batch_fail += 1
        time.sleep(0.15)  # ~6.6 calls/sec, under 200/min limit
    
    ok += batch_ok
    fail += batch_fail
    
    # Save checkpoint
    next_idx = i + len(batch)
    with open(CHECKPOINT, 'w') as f:
        f.write(str(next_idx))
    
    elapsed = int(time.time() - t_start)
    pct = next_idx / len(all_tasks) * 100
    rate = ok / (elapsed / 60) if elapsed > 0 else 0
    log(f'[{next_idx}/{len(all_tasks)} {pct:.1f}%] ok={batch_ok} fail={batch_fail} | total ok={ok} fail={fail} | {elapsed}s ({rate:.0f}/min)')
    
    # Small pause between batches to avoid rate limiting
    batch_elapsed = time.time() - batch_t0
    if batch_elapsed < 25:  # If batch finished too fast, might be hitting rate limit
        time.sleep(1)

total_elapsed = int(time.time() - t_start)
log(f'\nDONE: ok={ok} fail={fail} in {total_elapsed}s ({total_elapsed/60:.0f}min)')

# Remove checkpoint
if os.path.exists(CHECKPOINT):
    os.remove(CHECKPOINT)

"""Batch fill medical pool — 114 trading days, subprocess timeout per stock"""
import subprocess, sys, os, time, sqlite3, json

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HELPER = os.path.join(BASE, 'pools', '_fill_one_medical.py')
DB = os.path.join(BASE, 'data', 'medical.db')
LOG = os.path.join(BASE, 'data', 'medical_fill_log.txt')

# Create helper script
with open(HELPER, 'w') as f:
    f.write('''
import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import analyze_one
from pools.medical_momentum import medical_momentum
from pools.config_medical import CGS_STRONG

code = sys.argv[1]
td = sys.argv[2]
reg = medical_momentum(target_date=td)
reg_val = reg[0] if reg else 0
r = analyze_one(code, 30, d_today_str=td, _cgs_strong=CGS_STRONG)
if r.get('error'):
    print('ERR:' + str(r['error'])[:60], file=sys.stderr)
else:
    out = {'price':r.get('price',0),'D1':r.get('D1',0),'d1dir':r.get('D1_dir',''),
           'd1pat':r.get('D1_pattern',''),'d1label':r.get('D1_label',''),
           'd1int':r.get('D1_intensity',0),'d1conf':r.get('D1_confidence',''),
           'd15d':r.get('D1_5d',0),'d7l':r.get('D7_label',''),
           'wr':r.get('wr',0),'cgs':r.get('cgs',0),'os':r.get('os',0),
           'vol':r.get('vol_ratio',0),'stars':r.get('stars',0),
           'struct':r.get('struct',''),'cap':r.get('cap',0),'total':r.get('total',0),
           's5':(r.get('short_aux') or {}).get('struct_5d',''),
           'fs':r.get('fused_signal',''),'fn':r.get('fused_note','')}
    print('OK:' + json.dumps(out))
''')

# Get trading days
sys.path.insert(0, BASE)
from provider import get_provider
pro = get_provider()
cal = pro.trade_cal(exchange='SSE', start_date='20260101', end_date='20260626')
all_days = sorted(cal[cal['is_open']==1]['cal_date'].tolist())

from pools.config_medical import MEDICAL_CODES

with open(LOG, 'w') as log:
    total_ok = 0
    t0 = time.time()
    
    for target_date in all_days:
        db = sqlite3.connect(DB)
        db.execute('PRAGMA journal_mode=WAL')
        existing = set(r[0] for r in db.execute('SELECT ts_code FROM predictions WHERE T_day=?', (target_date,)).fetchall())
        missing = [c for c in MEDICAL_CODES if c not in existing]
        db.close()
        
        if not missing:
            continue
        
        msg = f'{target_date}: {len(missing)} missing'
        print(msg)
        log.write(msg + '\n')
        log.flush()
        
        ok = 0
        for code in missing:
            try:
                rp = subprocess.run([sys.executable, HELPER, code, target_date],
                                   capture_output=True, text=True, timeout=20)
                if rp.stdout.startswith('OK:'):
                    data = json.loads(rp.stdout[3:])
                    db2 = sqlite3.connect(DB)
                    db2.execute('PRAGMA journal_mode=WAL')
                    sa = {'struct_5d': data.pop('s5', '')}
                    db2.execute('INSERT INTO predictions(run_id,ts_code,T_day,price_T,D1,D1_dir,D1_pattern,D1_label,D1_intensity,D1_confidence,D1_5d,D1_1d,D7_label,wr,cgs,os,vol_ratio,stars,struct,cap,total,short_struct,short_aux_json,fused_signal,fused_note,regime_5d,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                        (f'{code}_{target_date}', code, target_date, data['price'], data['D1'], data['d1dir'], data['d1pat'], data['d1label'], data['d1int'], data['d1conf'], data['d15d'], 0, data['d7l'], data['syn'], data['wr'], data['cgs'], data['os'], data['vol'], data['stars'], data['struct'], data['cap'], data['total'], sa.get('struct_5d',''), json.dumps(sa), data['fs'], data['fn'], 0, '', '', time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())))
                    db2.commit()
                    db2.close()
                    ok += 1
                    total_ok += 1
            except subprocess.TimeoutExpired:
                pass
            except: pass
        
        msg2 = f'  ok={ok} elapsed={time.time()-t0:.0f}s'
        print(msg2)
        log.write(msg2 + '\n')
        log.flush()
    
    final = f'DONE: {total_ok} new rows in {time.time()-t0:.0f}s'
    print(final)
    log.write(final + '\n')

os.remove(HELPER)

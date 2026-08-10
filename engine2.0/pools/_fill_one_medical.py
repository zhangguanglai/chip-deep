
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

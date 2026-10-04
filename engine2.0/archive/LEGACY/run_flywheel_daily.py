"""run_flywheel_daily.py - Daily incremental flywheel (v1.0.0, WAL mode)"""
import sys, os, time, sqlite3, json, datetime, toml, tushare as ts
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core import analyze_one
from market_momentum import _market_momentum

pro = ts.pro_api(os.environ['TUSHARE_TOKEN'])
DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'flywheel.db')

def get_latest_td():
    today = datetime.date.today().strftime('%Y%m%d')
    cal = pro.trade_cal(exchange='SSE', start_date='20260601', end_date=today)
    tdays = sorted(cal[cal['is_open']==1]['cal_date'].tolist())
    for td in reversed(tdays[-5:]):
        try:
            if len(pro.cyq_chips(ts_code='600522.SH', trade_date=td)) > 0:
                return td
        except: continue
    return tdays[-1] if tdays else today

def run_daily(target_date=None):
    cfg = toml.load('config.toml')
    stocks = cfg['batch']['stocks']
    if target_date is None:
        target_date = get_latest_td()
    print(f'Daily: {target_date} | {len(stocks)} stocks')
    regime_tuple = _market_momentum(target_date=target_date)
    regime = regime_tuple[0] if regime_tuple else 0
    db = sqlite3.connect(DB)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA busy_timeout=5000')
    ok = sk = err = 0
    t0 = time.time()
    for i, (name, code, sec) in enumerate(stocks):
        if db.execute('SELECT 1 FROM predictions WHERE ts_code=? AND T_day=?', (code, target_date)).fetchone():
            sk += 1; continue
        try:
            r = analyze_one(code, 30, d_today_str=target_date, _market_regime=regime)
            if not r.get('error'):
                sa = r.get('short_aux', {})
                db.execute('INSERT INTO predictions(run_id,ts_code,T_day,price_T,weight_avg,D1,D1_dir,D1_pattern,D1_label,D1_intensity,D1_confidence,D1_5d,D1_1d,D7_label,synergy,wr,cgs,os,vol_ratio,stars,struct,cap,total,short_struct,short_aux_json,fused_signal,fused_note,regime_5d,cgs_short,wr_delta_3d,early_signal,turnover_today,turnover_5d,turnover_chg,boost_tag,grade,grade_note,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (f'{code}_{target_date}', code, target_date, r['price'], r.get('weight_avg',0), r.get('D1',0), r.get('D1_dir',''), r.get('D1_pattern',''), r.get('D1_label',''), r.get('D1_intensity',0), r.get('D1_confidence',''), r.get('D1_5d',0), r.get('D1_1d',0), r.get('D7_label',''), r.get('synergy',''), r.get('wr',0), r.get('cgs',0), r.get('os',0), r.get('vol_ratio',0), r.get('stars',0), r.get('struct',''), r.get('cap',0), r.get('total',0), sa.get('struct_5d',''), json.dumps(sa,default=str), r.get('fused_signal',''), r.get('fused_note',''), regime, r.get('cgs_short',0), r.get('wr_delta_3d',0), 1 if r.get('early_signal') else 0, time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())))
                ok += 1
        except: err += 1
        db.commit()
        if (i+1) % 30 == 0:
            print(f'[{i+1}/{len(stocks)}] {time.time()-t0:.0f}s')
        time.sleep(0.3)
    db.close()
    print(f'Daily: {ok} new {sk} skip {err} err in {time.time()-t0:.0f}s')
    # === Structured daily report ===
    try:
        db = sqlite3.connect(DB)
        db.execute('PRAGMA journal_mode=WAL')
        pat_labels = {'drive_up':'拉升突破','accumulate':'主力建仓','distribute':'高位派发','wash':'浮筹清洗','swap':'横盘换手','none':'无信号'}
        star_labels = {5:'逆势拉升·买入',4:'逆势布局·建仓',3:'顺势拉升·关注',2:'弱势信号·观察',1:'模式信号·参考',0:'无信号'}
        td = target_date
        
        # Market & coverage
        reg_tag = 'bull' if regime > 0 else 'bear'
        cov = db.execute('SELECT COUNT(DISTINCT ts_code) FROM predictions WHERE T_day=?', (td,)).fetchone()[0]
        print(f'')
        print(f'=== {td} 收盘扫描 | 市场: {reg_tag} {regime:+.2f}% | 覆盖: {cov}/170 ===')
        print(f'')
        
        # Star distribution
        st = db.execute('SELECT stars, COUNT(*) FROM predictions WHERE T_day=? GROUP BY stars ORDER BY stars DESC', (td,)).fetchall()
        total_st = sum(r[1] for r in st)
        print(f'星级分布:')
        max_n = max(r[1] for r in st)
        for r in st:
            bar_s = chr(9608) * int(20 * r[1] / max_n) if max_n else ''
            print(f'  {chr(9733)*r[0] if r[0] else "-":6s} {star_labels.get(r[0],""):12s} {r[1]:3d}只 ({100*r[1]//total_st}%) {bar_s}')
        print(f'')
        
        # Pattern distribution
        pat = db.execute('SELECT D1_pattern, COUNT(*) FROM predictions WHERE T_day=? AND D1_pattern IS NOT NULL GROUP BY D1_pattern ORDER BY COUNT(*) DESC', (td,)).fetchall()
        print(f'模式分布:')
        for r in pat:
            print(f'  {pat_labels.get(r[0],r[0]):10s} {r[1]:3d}只')
        print(f'')
        
        # Star-ranked detailed report (v2.0.0)
        try:
            from batch_report import print_star_ranked_report
            print_star_ranked_report(T_day=td, db_path=DB)
        except Exception as e:
            print(f'  [ranked report] {e}')
        
        db.close()
    except Exception as se:
        print(f'Summary: {str(se)[:80]}')
    # Auto-verify: fill pending T+5/T+10 verification
    try:
        from flywheel.verify import sumauto
        sumauto()
    except Exception as ve:
        print('Verify: %s' % str(ve)[:80])
    return ok, sk, err

def health_check():
    db = sqlite3.connect(DB)
    total = db.execute('SELECT COUNT(DISTINCT ts_code) FROM predictions').fetchone()[0]
    cal = pro.trade_cal(exchange='SSE', start_date='20260601', end_date=datetime.date.today().strftime('%Y%m%d'))
    tdays = sorted(cal[cal['is_open']==1]['cal_date'].tolist())
    recent = tdays[-15:]
    print(f'Health: {total} stocks | {recent[0]}~{recent[-1]} (15T)')
    for td in recent:
        n = db.execute('SELECT COUNT(DISTINCT ts_code) FROM predictions WHERE T_day=?', (td,)).fetchone()[0]
        pct = 100*n/total if total else 0
        bar = '#'*int(pct/10) + '.'*(10-int(pct/10))
        print(f'  {td}: {n}/{total} ({pct:.0f}%) [{bar}]')
    db.close()

if __name__ == '__main__':
    if '--health' in sys.argv:
        health_check()
    else:
        target = sys.argv[1] if len(sys.argv) > 1 else None
        run_daily(target)

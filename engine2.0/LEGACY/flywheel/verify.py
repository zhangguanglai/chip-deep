"""verify.py — 回测审计面板 (v2.7, read-only)"""
import sqlite3, os
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def summary(pool="tech"):
    db_path = os.path.join(BASE, 'data', f'{pool}.db')
    db_path = db_path.replace('flywheel', 'tech')
    fly = sqlite3.connect(db_path)
    print(f'=== {pool.upper()} POOL — T+5/T+10 ===')
    for corr, chg, lbl in [('correct10','chg10','T+10'),('correct5','chg5','T+5')]:
        r = fly.execute(f"SELECT COUNT(*),SUM(CASE WHEN {corr}=1 THEN 1 ELSE 0 END),ROUND(AVG({chg}),2),ROUND(AVG(CASE WHEN {corr}=1 THEN {chg} END),2),ROUND(AVG(CASE WHEN {corr}=0 THEN {chg} END),2) FROM predictions WHERE {corr} IS NOT NULL").fetchone()
        if r and r[0]>0:
            acc=r[1]/r[0]*100
            print(f'{lbl}: {r[0]} verified, acc={acc:.1f}%, avg={r[2]:+.2f}%, ok={r[3]:+.2f}%, bad={r[4]:+.2f}%')
    print(f'\nBy Star (T+10 primary):')
    for s in [5,4,3,2,1]:
        r10=fly.execute(f"SELECT COUNT(*),ROUND(AVG(CASE WHEN correct10=1 THEN 1.0 ELSE 0 END)*100,1),ROUND(AVG(chg10),2),ROUND(AVG(CASE WHEN correct10=1 THEN chg10 END),2),ROUND(AVG(CASE WHEN correct10=0 THEN chg10 END),2) FROM predictions WHERE stars={s} AND correct10 IS NOT NULL").fetchone()
        if r10[0]>=5 and r10[3] and r10[4]:
            ratio=round(abs(r10[3]/r10[4]),2)
            print(f'  {s}*: n={r10[0]:>5d} acc={r10[1]}% avg={r10[2]:+.2f}% ratio={ratio}')
        else:
            r5=fly.execute(f"SELECT COUNT(*),ROUND(AVG(CASE WHEN correct5=1 THEN 1.0 ELSE 0 END)*100,1),ROUND(AVG(chg5),2),ROUND(AVG(CASE WHEN correct5=1 THEN chg5 END),2),ROUND(AVG(CASE WHEN correct5=0 THEN chg5 END),2) FROM predictions WHERE stars={s} AND correct5 IS NOT NULL").fetchone()
            if r5[0]>=5:
                ratio=round(abs(r5[3]/r5[4]),2) if r5[4] and r5[4]!=0 else 0
                print(f'  {s}*: n={r5[0]:>5d} acc={r5[1]}% avg={r5[2]:+.2f}% ratio={ratio}')
    total=fly.execute('SELECT COUNT(*) FROM predictions').fetchone()[0]
    days=fly.execute('SELECT COUNT(DISTINCT T_day) FROM predictions').fetchone()[0]
    v5=fly.execute('SELECT COUNT(*) FROM predictions WHERE correct5 IS NOT NULL').fetchone()[0]
    v10=fly.execute('SELECT COUNT(*) FROM predictions WHERE correct10 IS NOT NULL').fetchone()[0]
    print(f'\nCoverage: {total}r/{days}d | T+5:{v5}({v5/max(total,1)*100:.0f}%) T+10:{v10}({v10/max(total,1)*100:.0f}%)')
    fly.close()

if __name__=='__main__':
    import sys
    summary(sys.argv[1] if len(sys.argv)>1 else 'tech')

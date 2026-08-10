"""Fix verify.py: T+10 primary in summary"""
import sys

def fix(path):
    with open(path, 'r', encoding='utf-8') as f:
        c = f.read()

    # 1. T+10 first in the loop
    c = c.replace("[('correct5','chg5','T+5'),('correct10','chg10','T+10')]",
                  "[('correct10','chg10','T+10'),('correct5','chg5','T+5')]")

    # 2. By-star table uses T+10 primary, T+5 fallback
    old = '''    print(f'\\nBy Star:')
    for s in [5,4,3,2,1]:
        r=fly.execute(f"SELECT COUNT(*),ROUND(AVG(CASE WHEN correct5=1 THEN 1.0 ELSE 0 END)*100,1),ROUND(AVG(chg5),2),ROUND(AVG(CASE WHEN correct5=1 THEN chg5 END),2),ROUND(AVG(CASE WHEN correct5=0 THEN chg5 END),2) FROM predictions WHERE stars={s} AND correct5 IS NOT NULL").fetchone()
        if r[0]>=5:
            ratio=round(abs(r[3]/r[4]),2) if r[4] and r[4]!=0 else 0
            print(f'  {s}*: n={r[0]:>5d} acc={r[1]}% avg={r[2]:+.2f}% ratio={ratio}')'''
    new = '''    print(f'\\nBy Star (T+10 primary):')
    for s in [5,4,3,2,1]:
        r10=fly.execute(f"SELECT COUNT(*),ROUND(AVG(CASE WHEN correct10=1 THEN 1.0 ELSE 0 END)*100,1),ROUND(AVG(chg10),2),ROUND(AVG(CASE WHEN correct10=1 THEN chg10 END),2),ROUND(AVG(CASE WHEN correct10=0 THEN chg10 END),2) FROM predictions WHERE stars={s} AND correct10 IS NOT NULL").fetchone()
        if r10[0]>=5 and r10[3] and r10[4]:
            ratio=round(abs(r10[3]/r10[4]),2)
            print(f'  {s}*: n={r10[0]:>5d} acc={r10[1]}% avg={r10[2]:+.2f}% ratio={ratio}')
        else:
            r5=fly.execute(f"SELECT COUNT(*),ROUND(AVG(CASE WHEN correct5=1 THEN 1.0 ELSE 0 END)*100,1),ROUND(AVG(chg5),2),ROUND(AVG(CASE WHEN correct5=1 THEN chg5 END),2),ROUND(AVG(CASE WHEN correct5=0 THEN chg5 END),2) FROM predictions WHERE stars={s} AND correct5 IS NOT NULL").fetchone()
            if r5[0]>=5:
                ratio=round(abs(r5[3]/r5[4]),2) if r5[4] and r5[4]!=0 else 0
                print(f'  {s}*: n={r5[0]:>5d} acc={r5[1]}% avg={r5[2]:+.2f}% ratio={ratio}')'''
    if old not in c:
        print('WARN: by-star block not found')
        return False
    c = c.replace(old, new)

    with open(path, 'w', encoding='utf-8') as f:
        f.write(c)
    print('verify.py: T+10 primary')
    return True

if __name__ == '__main__':
    fix(sys.argv[1])

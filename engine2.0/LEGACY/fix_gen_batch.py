"""Fix gen_batch_report.py: T+10 primary backtest window"""
import sys

def fix(path):
    with open(path, 'r', encoding='utf-8') as f:
        c = f.read()

    # 1. Replace bt_rows query block with T+10 primary
    import re
    # Find the bt_rows loop block
    start = c.find('    bt_rows = {}')
    end = c.find('    regime_val = results[0]')
    if start == -1 or end == -1:
        print('WARN: bt_rows block not found')
        return False

    new_block = '''    bt_rows = {}
    for s in [5,4,3,2,1]:
        # T+10 primary (v2.8: holding period extended to 10 days)
        r10 = db.execute(f"SELECT COUNT(*), ROUND(AVG(CASE WHEN correct10=1 THEN 1.0 ELSE 0 END)*100,1), ROUND(AVG(chg10),2), ROUND(AVG(CASE WHEN correct10=1 THEN chg10 END),2), ROUND(AVG(CASE WHEN correct10=0 THEN chg10 END),2) FROM predictions WHERE stars={s} AND correct10 IS NOT NULL").fetchone()
        if r10[0] >= 5 and r10[3] and r10[4]:
            ratio = round(r10[3]/abs(r10[4]), 2)
            kelly = round((r10[1]/100 - (1-r10[1]/100)/ratio) * 100, 1)
            bt_rows[s] = {'n': r10[0], 'acc': r10[1], 'ev': r10[2], 'ratio': ratio, 'kelly': kelly}
        else:
            r5 = db.execute(f"SELECT COUNT(*), ROUND(AVG(CASE WHEN correct5=1 THEN 1.0 ELSE 0 END)*100,1), ROUND(AVG(chg5),2), ROUND(AVG(CASE WHEN correct5=1 THEN chg5 END),2), ROUND(AVG(CASE WHEN correct5=0 THEN chg5 END),2) FROM predictions WHERE stars={s} AND correct5 IS NOT NULL").fetchone()
            if r5[0] >= 5 and r5[3] and r5[4]:
                ratio = round(r5[3]/abs(r5[4]), 2)
                kelly = round((r5[1]/100 - (1-r5[1]/100)/ratio) * 100, 1)
                bt_rows[s] = {'n': r5[0], 'acc': r5[1], 'ev': r5[2], 'ratio': ratio, 'kelly': kelly}

'''
    c = c[:start] + new_block + c[end:]

    # 2. Header labels T+5 → T+10
    c = c.replace('| 星级 | n | T+5 acc | EV/笔 | 盈亏比 | Kelly | 操作 |', '| 星级 | n | T+10 acc | EV/笔 | 盈亏比 | Kelly | 操作 |')
    c = c.replace('| # | 代码 | 名称 | 价格 | 模式 | cgs% | wr% | T+5 acc | EV/笔 | 盈亏比 | Kelly | 预警/洞察 |', '| # | 代码 | 名称 | 价格 | 模式 | cgs% | wr% | T+10 acc | EV/笔 | 盈亏比 | Kelly | 预警/洞察 |')

    with open(path, 'w', encoding='utf-8') as f:
        f.write(c)
    print('gen_batch_report.py: T+10 primary')
    return True

if __name__ == '__main__':
    fix(sys.argv[1])

"""P1: Signal density control in batch report (v2.8)
- Detect crowded days (>=15 signals of same top star)
- Mark 'high density' warning in report header
- Select top-N signals by cgs_short when crowded
"""
import sys

def fix(path):
    with open(path, 'r', encoding='utf-8') as f:
        c = f.read()

    # 1. After results loaded, add density detection + selection
    old = '''    if not results:
        print(f"No signals for {target_date}")
        db.close()
        return'''
    new = '''    if not results:
        print(f"No signals for {target_date}")
        db.close()
        return

    # === P1 v2.8: signal density control ===
    # Crowded day: same top star >= CROWD_N signals → mark + select top-N
    CROWD_N = 15   # threshold for 'crowded day'
    TOP_N = 8      # selected signals when crowded
    top_star = max(r.get('stars', 0) for r in results)
    n_top = sum(1 for r in results if r.get('stars') == top_star)
    crowded = n_top >= CROWD_N
    selected = results[:]
    if crowded:
        # Keep all signals above top_star (none), select top-N of top_star by cgs_short
        top_group = [r for r in results if r.get('stars') == top_star]
        others = [r for r in results if r.get('stars') < top_star]
        top_group.sort(key=lambda r: (r.get('cgs_short', 0) or 0), reverse=True)
        selected = top_group[:TOP_N] + others'''
    if old not in c:
        print('WARN: results block not found')
        return False
    c = c.replace(old, new)

    # 2. Report header: add density warning + selection note
    old_hdr = '''    L.append(f"**日期**: {target_date} | **市场**: {regime_str} | **标的池**: {len(pool_codes)}只")
    L.append(f"**有信号**: {len(results)}只 | **5★**: {n5}只 | **4★**: {n4}只 | **3★**: {n3}只 | **2★**: {n2}只 | **1★**: {n1}只")'''
    new_hdr = '''    L.append(f"**日期**: {target_date} | **市场**: {regime_str} | **标的池**: {len(pool_codes)}只")
    L.append(f"**有信号**: {len(results)}只 | **5★**: {n5}只 | **4★**: {n4}只 | **3★**: {n3}只 | **2★**: {n2}只 | **1★**: {n1}只")
    if crowded:
        L.append(f"")
        L.append(f"> 🛑 **高密度日**: {top_star}★信号达{n_top}只(≥{CROWD_N})，全池同涨信号泛滥。已精选**top-{TOP_N}**只按cgs_short排序，其余信号降噪隐藏。")'''
    if old_hdr not in c:
        print('WARN: header block not found')
        return False
    c = c.replace(old_hdr, new_hdr)

    # 3. Iterate over selected instead of results
    old_loop = '''    # By star
    for star in [5,4,3,2,1]:
        subset = [r for r in results if r.get('stars')==star]'''
    new_loop = '''    # By star (using selected when crowded)
    for star in [5,4,3,2,1]:
        subset = [r for r in selected if r.get('stars')==star]'''
    if old_loop not in c:
        print('WARN: loop block not found')
        return False
    c = c.replace(old_loop, new_loop)

    with open(path, 'w', encoding='utf-8') as f:
        f.write(c)
    print('gen_batch_report.py: P1 density control added')
    return True

if __name__ == '__main__':
    fix(sys.argv[1])

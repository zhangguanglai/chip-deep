"""chip-deep batch report generator v2.8 — reads backtest from DB, includes warnings"""
import logging
import sqlite3
import sys

from chipdeep.paths import pool_db
from chipdeep.storage import db as _db
from chipdeep.storage.log_setup import ensure_stdout_utf8

log = logging.getLogger(__name__)

ensure_stdout_utf8()      # 替代原 `sys.stdout = io.TextIOWrapper(...)`（P0-4）


def _star5_acc(db, crash, min_n=30):
    """5★ 在熔断日 / 平日 的 T+10 准确率（**实时读库**）。返回 (acc, n) 或 (None, n)。"""
    cond = "regime_5d < -2.0" if crash else "(regime_5d IS NULL OR regime_5d >= -2.0)"
    try:
        r = db.execute(
            "SELECT COUNT(*), ROUND(AVG(CASE WHEN correct10=1 THEN 1.0 ELSE 0 END)*100,1) "
            "FROM predictions WHERE stars=5 AND correct10 IS NOT NULL AND " + cond).fetchone()
    except Exception as exc:      # noqa: BLE001 - 报告为只读展示，缺列/缺数据时降级
        log.warning("熔断日统计读取失败: %s: %s", type(exc).__name__, exc)
        return None, 0
    if not r:
        return None, 0
    n, acc = r[0], r[1]
    return (acc, n) if n >= min_n and acc is not None else (None, n)


def generate(target_date, pool="tech"):
    db = sqlite3.connect(pool_db(pool))          # 唯一路径权威（原为 DATA_DIR 拼接）
    raw = _db.raw()
    names = {r[0]: r[1] for r in raw.execute('SELECT ts_code, name FROM raw_basic').fetchall()}

    # Get results
    results = []
    cols = [c[1] for c in db.execute('PRAGMA table_info(predictions)').fetchall()]  # 原在循环内重复查询
    for r in db.execute("SELECT * FROM predictions WHERE T_day=? AND stars>0 ORDER BY stars DESC, cgs DESC", (target_date,)).fetchall():
        d = dict(zip(cols, r))
        results.append(d)
    
    if not results:
        print(f"No signals for {target_date}")
        db.close()
        return None

    # === P1 v2.8: signal density control ===
    raw_total = len(results)   # total before selection
    CROWD_N = 15
    TOP_N = 8
    top_star = max(r.get('stars', 0) for r in results)
    n_top = sum(1 for r in results if r.get('stars') == top_star)
    crowded = n_top >= CROWD_N
    if crowded:
        top_group = [r for r in results if r.get('stars') == top_star]
        others = [r for r in results if r.get('stars') < top_star]
        top_group.sort(key=lambda r: (r.get('cgs_short', 0) or 0), reverse=True)
        results = top_group[:TOP_N] + others
    
    # Backtest from DB
    bt_rows = {}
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

    regime_val = results[0].get('regime_5d')
    if regime_val is None:                    # 原实现对 NULL 无保护（P1-20）
        regime_val = 0.0
    regime_str = "熊市" if regime_val < 0 else "牛市"
    
    # Header
    if pool == 'medical':
        from chipdeep.config.medical import CODES as _POOL_CODES
        pool_label, pool_db_name = "医疗池", "medical.db"
    else:
        from chipdeep.config.tech import CODES as _POOL_CODES
        pool_label, pool_db_name = "科技池", "tech.db"
    L = []
    L.append(f"# chip-deep {pool_label} 批量分析报告")
    L.append(f"")
    L.append(f"**日期**: {target_date} | **市场**: {regime_str} {regime_val:+.2f}% | **标的池**: {len(_POOL_CODES)}只")
    
    star_counts = {s: sum(1 for r in results if r.get('stars')==s) for s in [5,4,3,2,1]}
    L.append(f"**有信号**: {len(results)}只{(' / 原始'+str(raw_total)+'只') if crowded else ''} | " + " | ".join(f"**{s}★**: {star_counts.get(s,0)}只" for s in [5,4,3,2,1]))
    if crowded:
        L.append(f"")
        L.append(f"> 🛑 **高密度日**: {top_star}★信号达{n_top}只(≥{CROWD_N})，全池同涨信号泛滥。已精选**top-{TOP_N}**只按cgs_short排序，其余信号降噪隐藏。")
    _crash = results[0].get('regime_5d', 0) is not None and results[0].get('regime_5d', 0) < -2.0
    if _crash:
        # v3.0.0：原先硬编码 "(acc 55.8% vs 61.6%)" —— 改为实时读库；
        # 熔断日样本不足时只作定性说明，不编造数字（P1-17 同类问题）
        ca, cn = _star5_acc(db, crash=True)
        na, nn = _star5_acc(db, crash=False)
        L.append(f"")
        if ca is not None:
            L.append(f"> 🛑 **系统风险日**: 池均跌幅<−2%。5★ 在熔断日 acc {ca}%（n={cn}）"
                     f" vs 平日 {na}%（n={nn}），今日不产生5★，全部信号降级处理。")
        else:
            L.append(f"> 🛑 **系统风险日**: 池均跌幅<−2%，今日不产生5★，全部信号降级处理"
                     f"（熔断日 5★ 仅 {cn} 个样本，不足以给出准确率对比）。")
    L.append(f"")
    L.append(f"> EV/笔=平均收益率 | Kelly=理论仓位 | 🚩裂→减仓 💀偏→勿追 🔄急升→观察 ⚠️见顶→紧止损")
    L.append(f"")
    L.append(f"---")
    
    # Backtest table
    L.append(f"## 星级回测参考（全池, DB实时查询）")
    L.append(f"")
    L.append(f"| 星级 | n | T+10 acc | EV/笔 | 盈亏比 | Kelly | 操作 |")
    L.append(f"|:--:|--:|:--:|:--:|:--:|:--:|:--|")
    ops = {5:'✅ 正常仓', 4:'✅ 轻仓', 3:'⚠️ 观察', 2:'⚠️ 观察', 1:'❌ 不参与'}
    for s in [5,4,3,2,1]:
        b = bt_rows.get(s, {})
        if b:
            L.append(f"| {s}★ | {b['n']} | {b['acc']}% | {b['ev']:+.2f}% | {b['ratio']} | {round(b['kelly']) or 0:+d}% | {ops[s]} |")
    L.append(f"")

    # ── 护栏（v3.0.0）：这张表到底支不支持"按星级排序"？ ──────────────
    # 背景：标签样本恢复后实测 acc 曲线近乎平坦（tech 1★ 51.5% ↔ 5★ 52.9%）。
    # "操作"列是按星级的**固定约定**，并非由本表数字导出；若不提示，
    # 读者会误以为星级排序受到数据支持（这正是本项目反复踩的"自欺"）。
    _accs = [(s, bt_rows[s]['acc']) for s in [5, 4, 3, 2, 1]
             if s in bt_rows and bt_rows[s].get('acc') is not None]
    if len(_accs) >= 3:
        _spread = _accs[0][1] - _accs[-1][1]
        _mono = all(_accs[i][1] >= _accs[i + 1][1] for i in range(len(_accs) - 1))
        if not _mono:
            L.append(f"> ⚠️ **本表不支持星级排序**：acc 在 1–5★ 间非单调"
                     f"（5★ {_accs[0][1]}% vs 1★ {_accs[-1][1]}%，极差 {_spread:+.1f}pp）。"
                     f"'操作'列是按星级的固定约定，**不是**由本表数字导出。")
            L.append(f"")
        elif _spread < 5:
            L.append(f"> ⚠️ **星级区分度很弱**：acc 极差仅 {_spread:+.1f}pp"
                     f"（5★ {_accs[0][1]}% ↔ 1★ {_accs[-1][1]}%），样本内不足以支持按星级排序择股。")
            L.append(f"")
    L.append(f"---")
    
    # By star
    for star in [5,4,3,2,1]:
        subset = [r for r in results if r.get('stars')==star]
        if not subset:
            continue
        
        titles = {5: '强烈买入', 4: '强烈关注', 3: '关注', 2: '观察', 1: '参考'}
        L.append(f"## {star}★ {titles[star]} ({len(subset)}只)")
        L.append(f"")
        L.append(f"| # | 代码 | 名称 | 价格 | 模式 | cgs% | wr% | T+10 acc | EV/笔 | 盈亏比 | Kelly | 预警/洞察 |")
        L.append(f"|:--:|:--|:--|:--:|:--|:--:|:--:|:--:|:--:|:--:|:--:|:--|")
        
        for i, r in enumerate(subset):
            code = r.get('ts_code', '')
            nm = names.get(code, code)[:8]
            price = round(r.get('price_T', 0), 2)
            pat = r.get('D1_pattern', '')[:6]
            cgs = r.get('cgs', 0) or 0
            wr = r.get('wr', 0) or 0
            b = bt_rows.get(star, {})
            t5_acc = str(b.get('acc','-'))
            ev = format(b.get('ev', 0), '+.2f')
            ratio = str(b.get('ratio', '-'))
            kelly = "%+d" % (round(b.get('kelly', 0)) or 0)
            
            # Warnings
            warns = []
            if r.get('fresh_5'): warns.append('NEW')
            if r.get('_peak_fracture'): warns.append('🚩裂{:.0f}%→减仓'.format(abs(r.get('_peak_fracture_pct',0))))
            if r.get('wr_surge'): warns.append('🔄急升→观察')
            if r.get('cgs_peak'): warns.append('⚠️见顶→紧止损')
            cd = r.get('chip_divergence', 0) or 0
            if cd < -3: warns.append('💀偏{:.0f}%→勿追'.format(abs(cd)))
            if r.get('cgs_tier'): warns.append(r['cgs_tier'])
            
            insight = ', '.join(warns) if warns else (pat[:6] if pat else '-')
            
            L.append(f"| {i+1} | {code} | {nm} | {price} | {pat} | {cgs:+.1f}% | {wr:.0f}% | {t5_acc}% | {ev}% | {ratio} | {kelly}% | {insight} |")
        L.append(f"")
    
    L.append(f"---")
    L.append(f"*EV/笔 = 平均收益率 | Kelly = 理论仓位 | 数据源: {pool_db_name} 实时查询*")
    
    # Write
    path = f"batch_report_{target_date}.md"
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(L))
    db.close()                                 # 成功路径原先不关闭（P1-20）
    print(f"Saved: {path} ({len(results)} stocks)")
    return path

if __name__ == '__main__':
    if len(sys.argv) > 1:
        generate(sys.argv[1])
    else:
        from chipdeep.engine.core import auto_detect_today
        generate(auto_detect_today())

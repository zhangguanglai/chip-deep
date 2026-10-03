"""backtest_guard.py — chip-deep 回测防伪门禁 v1.1

背景
----
本项目此前的"组合累计收益"类结论全部建立在**单一调仓日历**上。实测同一策略、
同一信号，仅把调仓起点挪几天，累计收益可以从 -24.71% 变到 +70.08%（标准差 33.6）。
那些数字描述的是"开工日挑得好"，不是"策略好"。

本工具给任何策略/分档规则做**防伪检验**：

    1. 多开工日（--offsets，默认 20）：报出收益的 均值/中位/最差/最好/标准差
    2. 随机对照（--sims，默认 2000）：相同持仓数量、但从全池随机选股 -> 排第几百分位
    3. PASS/FAIL 判定

PASS 条件（须全部满足）
    ① 收益中位数  >= 基准（全池等权买入持有）中位数
    ② >=70% 的开工日 优于基准
    ③ 随机对照百分位中位数 >= 90%     （排除"仓位集中/少参与"造成的假象）
    ④ 最差开工日 不差于基准最差开工日  （不制造尾部灾难）

用法
    python backtest_guard.py --pool tech
    python backtest_guard.py --pool tech --strategy sig_4 --offsets 20 --sims 2000
    python backtest_guard.py --pool medical

退出码：0 = 至少一个策略 PASS；2 = 全部 FAIL
"""
import argparse
import os
import sqlite3
import statistics as st
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
RAW_DB = os.path.join(ROOT, 'data', 'raw_data.db')


class Market:
    """池价格、日历、信号；提供调仓收益。"""

    def __init__(self, pool, start=None, end=None):
        self.pool = pool
        if pool == 'tech':
            from configs.tech import CODES
            db = os.path.join(ROOT, 'data', 'tech.db')
            codes = list(CODES)
        else:
            from configs.medical import CODES as MEDICAL_CODES
            db = os.path.join(ROOT, 'data', 'medical.db')
            codes = list(MEDICAL_CODES)
        self.codes_all = codes
        self.n_pool = len(codes)
        codeset = set(codes)

        raw = sqlite3.connect(RAW_DB)
        self.px = {}
        ph = ",".join("?" * self.n_pool)
        for c, dt, cl in raw.execute(
                "SELECT ts_code,trade_date,close FROM raw_daily WHERE ts_code IN (%s)" % ph, codes):
            self.px.setdefault(c, {})[dt] = cl
        cal = [r[0] for r in raw.execute(
            "SELECT cal_date FROM raw_cal WHERE is_open=1 ORDER BY cal_date")]
        raw.close()

        d = sqlite3.connect(db)
        self.byday = {}
        for t, c, s, p, cg in d.execute("SELECT T_day,ts_code,stars,D1_pattern,cgs FROM predictions"):
            if c in codeset:
                self.byday.setdefault(t, []).append((s, p, cg, c))
        d.close()

        # 日历裁剪到「有信号」的区间 [min(T_day), max(T_day)]。
        # v1.2: 上界必须取 max(T_day) 而非 raw_cal 末尾 —— 否则会引入
        # "交易日存在但 predictions 无数据"的空持仓期（实测多出 7 天，污染回测）。
        if not self.byday:
            raise SystemExit("无信号数据")
        lo, hi = min(self.byday), max(self.byday)
        self.cal = [x for x in cal
                    if lo <= x <= hi
                    and (start is None or x >= start)
                    and (end is None or x <= end)]
        self.ret_cache = {}

    def retvec(self, d0, d1):
        """全池在该期的收益向量（剔除缺数据的股票）"""
        key = (d0, d1)
        if key not in self.ret_cache:
            v = []
            for c in self.codes_all:
                m = self.px.get(c, {})
                if d0 in m and d1 in m and m[d0] > 0:
                    v.append(m[d1] / m[d0] - 1)
            self.ret_cache[key] = np.asarray(v, dtype=float)
        return self.ret_cache[key]

    def ret(self, d0, d1, codes):
        r = [self.px[c][d1] / self.px[c][d0] - 1
             for c in codes
             if d0 in self.px.get(c, {}) and d1 in self.px.get(c, {}) and self.px[c][d0] > 0]
        return st.mean(r) if r else 0.0


def build_strategies():
    def pick(thr=None, topn=None, tierA=False, pred=None):
        def f(day, m):
            rows = m.byday.get(day, [])
            if pred:
                rows = [x for x in rows if pred(x)]
            elif tierA:
                rows = [x for x in rows
                        if (0 if x[1] == 'distribute'
                            else (1 if (x[1] in ('none', 'swap') or (x[1] == 'drive_up' and x[0] == 4)) else x[0])) >= thr]
            elif thr is not None:
                rows = [x for x in rows if x[0] >= thr]
            if topn:
                rows = sorted(rows, key=lambda x: (-x[0], -(x[2] or 0)))[:topn]
            return [x[3] for x in rows]
        return f
    return [
        ('all_pool', lambda day, m: m.codes_all,            '全池等权(基准)'),
        ('sig_all',  pick(thr=1),                           '全部信号 >=1*'),
        ('sig_3',    pick(thr=3),                           '>=3*'),
        ('sig_4',    pick(thr=4),                           '>=4*'),
        ('sig_5',    pick(thr=5),                           '==5*'),
        ('top5',     pick(topn=5),                          'top5(星级,cgs)'),
        ('top10',    pick(topn=10),                         'top10(星级,cgs)'),
        ('tierA_4',  pick(thr=4, tierA=True),               'P0方案A tier>=4'),
        # --- 因子级规则（此前被认为"有效"，同样送检）---
        ('accu_all', pick(pred=lambda x: x[1] == 'accumulate'),               '仅 accumulate'),
        ('accu_4',   pick(pred=lambda x: x[1] == 'accumulate' and x[0] >= 4),  'accumulate >=4*'),
        ('drive_5',  pick(pred=lambda x: x[1] == 'drive_up' and x[0] == 5),    'drive_up ==5*'),
        ('wash_2',   pick(pred=lambda x: x[1] == 'wash' and x[0] == 2),        'wash ==2*'),
        ('nodist',   pick(pred=lambda x: x[1] != 'distribute'),                '排除 distribute'),
        ('cgs1015',  pick(pred=lambda x: x[2] is not None and 10 <= x[2] < 15), 'cgs in [10,15)'),
        ('fresh5',   pick(pred=lambda x: x[0] == 5 and x[2] is not None and 10 <= x[2] < 15), '5* 且 cgs in [10,15)'),
    ]


def evaluate(m, name, fn, label, offsets, sims, hold, seed=20260101, days=None):
    rng = np.random.default_rng(seed)
    # days: 评估所用的日历子集（用于「跨周期分段验证」）；None 表示全样本
    cal = days if days is not None else m.cal

    def periods_for(off):
        return [(cal[i], cal[min(i + hold - 1, len(cal) - 1)])
                for i in range(off, len(cal) - hold + 1, hold)]

    tot, base, pcts = [], [], []
    for off in range(offsets):
        periods = periods_for(off)
        if not periods:
            continue
        nav = navb = 1.0
        navsim = np.ones(sims)
        for d0, d1 in periods:
            codes = fn(d0, m)
            nav *= (1 + m.ret(d0, d1, codes))
            navb *= (1 + m.ret(d0, d1, m.codes_all))
            if name != 'all_pool':
                rv = m.retvec(d0, d1)
                k = len(codes)
                if k and len(rv):
                    kk = min(k, len(rv))
                    if kk >= len(rv):
                        navsim *= (1 + rv.mean())
                    else:
                        idx = np.argpartition(rng.random((sims, len(rv))), kk - 1, axis=1)[:, :kk]
                        navsim *= (1 + rv[idx].mean(axis=1))
        tot.append((nav - 1) * 100)
        base.append((navb - 1) * 100)
        if name != 'all_pool':
            pcts.append(float((navsim < nav).mean() * 100))
    return dict(name=name, label=label, tot=tot, base=base, pct=pcts)


def judge(r, verbose=True):
    tot, base, pct = r['tot'], r['base'], r['pct']
    med, bmed = st.median(tot), st.median(base)
    win = sum(1 for a, b in zip(tot, base) if a > b) / len(base) * 100
    pmed = st.median(pct) if pct else None
    base_mode = (r['name'] == 'all_pool')
    c1 = med >= bmed
    c2 = win >= 70
    c3 = (pmed is not None) and pmed >= 90
    c4 = min(tot) >= min(base)
    ok = True if base_mode else (c1 and c2 and c3 and c4)
    r.update(med=med, bmed=bmed, win=win, pmed=pmed, c1=c1, c2=c2, c3=c3, c4=c4, ok=ok, base_mode=base_mode)
    if verbose:
        print("  %-18s 中位%+8.2f%% (基准%+8.2f%%) | 最差%+8.2f%% 最好%+8.2f%% sd%5.1f | 胜率%s | 随机对照%s" % (
            r['label'], med, bmed, min(tot), max(tot),
            st.stdev(tot) if len(tot) > 1 else 0,
            "  n/a" if base_mode else "%4.0f%%" % win,
            "   n/a" if pmed is None else "%5.1f%%" % pmed))
        if not base_mode:
            print("           ①中位%s ②胜率%s ③随机对照%s ④尾部%s" % (
                "P" if c1 else "F", "P" if c2 else "F", "P" if c3 else "F", "P" if c4 else "F"))
    return ok


def split_segments(cal, spec, hold):
    """按切分点把日历切成两段，返回 [(label, days), ...]；样本不足返回 None。

    spec 支持三种写法（v1.3）：
      'auto'     -> 交易日中点
      'NN%'      -> 按交易日比例（如 '25%' / '50%' / '75%'），便于自动生成多切分点
      'YYYYMMDD' -> 指定日期
    两段各需 >= hold*3 个交易日，否则视为样本不足。
    """
    min_days = hold * 3
    if spec.endswith('%'):
        idx = int(len(cal) * float(spec[:-1]) / 100.0)
    elif spec == 'auto':
        idx = len(cal) // 2
    else:
        s1 = [d for d in cal if d < spec]
        if len(s1) < min_days or len(cal) - len(s1) < min_days:
            return None
        return [('段1 <%s' % spec, s1), ('段2 >=%s' % spec, cal[len(s1):])]
    if idx < min_days or len(cal) - idx < min_days:
        return None
    return [('段1 %s~%s' % (cal[0], cal[idx - 1]), cal[:idx]),
            ('段2 %s~%s' % (cal[idx], cal[-1]), cal[idx:])]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pool', default='tech', choices=['tech', 'medical'])
    ap.add_argument('--strategy', default=None)
    ap.add_argument('--offsets', type=int, default=20)
    ap.add_argument('--sims', type=int, default=2000)
    ap.add_argument('--hold', type=int, default=10)
    ap.add_argument('--start', default=None)
    ap.add_argument('--end', default=None)
    ap.add_argument('--split', nargs='?', const='auto', default='auto',
                    help="跨周期分段验证的分割日期 YYYYMMDD；默认 auto=按交易日中点自动切分")
    ap.add_argument('--splits', default=None,
                    help="多切分点稳健性矩阵（逗号分隔）。如 '20260101,20260601,auto' 或 "
                         "'25%%,50%%,75%%'；单独写 'auto' 等价于 '25%%,50%%,75%%'。"
                         "给出则启用矩阵模式（此时忽略 --split）")
    ap.add_argument('--no-split', action='store_true',
                    help='关闭分段，退化为单段（全样本）模式')
    ap.add_argument('--json', default=None, help='结果另存为 json')
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

    print('=== chip-deep 回测防伪门禁 v1.3 ===')
    print('池=%s | 开工日=%d | 随机对照=%d次 | 持有=%d日 | %s' % (
        args.pool, args.offsets, args.sims, args.hold, time.strftime('%Y-%m-%d %H:%M')))
    t0 = time.time()
    m = Market(args.pool, args.start, args.end)

    print('评估区间 %s~%s (%d 交易日) | 池 %d 只\n' % (
        m.cal[0], m.cal[-1], len(m.cal), m.n_pool))

    strats = build_strategies()
    todo = [(k, f, l) for k, f, l in strats if (args.strategy is None or k == args.strategy)]
    if not todo:
        raise SystemExit('未知策略: %s' % args.strategy)
    labels = {k: l for k, _, l in todo}
    keys = [k for k, _, _ in todo if k != 'all_pool']

    # ══ 模式 A：多切分点稳健性矩阵（--splits）══════════════════════════
    # 单一切分点的结论不可信（实测: 自然年 2/14 PASS vs 中点 0/14）。
    # 本模式对同一策略在多个切分点下重复验证，只有**全切分点**都通过才算稳健。
    if args.splits:
        specs = [s.strip() for s in args.splits.split(',') if s.strip()]
        if specs == ['auto']:
            specs = ['25%', '50%', '75%']
        print('--- 多切分点稳健性复核：%d 个切分点 × %d 策略 ---' % (len(specs), len(todo)))
        print('    规则：某策略在该切分点的两段都 PASS，该切分点才算通过\n')
        grid = {}
        for spec in specs:
            segs = split_segments(m.cal, spec, args.hold)
            if segs is None:
                print('  [跳过] %-8s 样本不足（每段需 >= %d 交易日）' % (spec, args.hold * 3))
                continue
            print('  切分 %-8s 段1 %s~%s (%d日) | 段2 %s~%s (%d日)' % (
                spec, segs[0][1][0], segs[0][1][-1], len(segs[0][1]),
                segs[1][1][0], segs[1][1][-1], len(segs[1][1])))
            row = {}
            for k, f, l in todo:
                if k == 'all_pool':
                    row[k] = True
                    continue
                ok = True
                for _, seg in segs:
                    if not judge(evaluate(m, k, f, l, args.offsets, args.sims, args.hold, days=seg),
                                 verbose=False):
                        ok = False
                        break          # 段1 即可否掉，省下后段时间
                row[k] = ok
            grid[spec] = row
            print('           -> %s\n' % ' | '.join(
                '%s %s' % (labels[k][:12], 'P' if row[k] else 'F') for k in keys))

        cols = list(grid.keys())
        print('--- 策略 × 切分点 稳健性矩阵 ---')
        print('  %-22s%s  稳健' % ('策略', ''.join('%-9s' % c for c in cols)))
        robust, ranked = [], []
        for k in keys:
            n = sum(1 for c in cols if grid[c][k])
            ranked.append((n, labels[k]))
            if n == len(cols):
                robust.append(labels[k])
            print('  %-22s%s  %d/%d' % (
                labels[k],
                ''.join('%-9s' % ('PASS' if grid[c][k] else 'FAIL') for c in cols), n, len(cols)))
        print('\n--- 结论 ---')
        if robust:
            print('  ✅ 全切分点稳健（%d 个）：' % len(robust))
            for l in robust:
                print('     %s' % l)
        else:
            print('  ❌ 没有任何策略在所有 %d 个切分点下都稳健' % len(cols))
            print('     按通过率排序（最接近稳健）：')
            for n, l in sorted(ranked, reverse=True)[:4]:
                print('     %d/%d  %s' % (n, len(cols), l))
        if args.json:
            import json
            json.dump({'specs': cols, 'grid': grid, 'robust': robust},
                      open(args.json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
            print('  已存 %s' % args.json)
        print('\n耗时 %.1fs | 退出码 %d (0=有全切分点稳健策略, 2=无)'
              % (time.time() - t0, 0 if robust else 2))
        return 0 if robust else 2

    # ══ 模式 B：单切分（默认 --split）══════════════════════════════════
    # 两段**独立**验证，只有两段都 PASS 才算通过 —— 过滤掉只在某段行情里
    # 成立的不稳定因子（实测: cgs∈[10,15)、仅 accumulate 都因此被证伪）。
    if args.no_split:
        segments = [('全样本', m.cal)]
    else:
        segments = (split_segments(m.cal, args.split, args.hold)
                    or [('全样本(样本不足未分段)', m.cal)])

    print('分段: %s\n' % ' | '.join(s[0] for s in segments))
    print('--- 评估（每段 %d 个开工日 + %d 次随机对照）---' % (args.offsets, args.sims))
    out = []
    for k, f, l in todo:
        rows = []
        for seg_label, seg in segments:
            r = evaluate(m, k, f, l, args.offsets, args.sims, args.hold, days=seg)
            rows.append((seg_label, r, judge(r, verbose=False)))
        base_mode = (k == 'all_pool')
        final_ok = True if base_mode else all(o for _, _, o in rows)
        cells = ['%s 中位%+.1f%% 基准%+.1f%% 随机%s %s' % (
            sl.split(' ')[0], rr['med'], rr['bmed'],
            ('%.0f%%' % rr['pmed']) if rr['pmed'] is not None else 'n/a',
            'P' if ok else 'F') for sl, rr, ok in rows]
        print('  %-18s %s%s' % (l, ' | '.join(cells),
                               '' if base_mode else ('   → **PASS**' if final_ok else '   → FAIL')))
        out.append(dict(
            name=k, label=l, base_mode=base_mode, ok=final_ok,
            seg=[dict(label=sl, ok=ok, med=rr['med'], bmed=rr['bmed'], pmed=rr['pmed'],
                      win=rr['win'], c1=rr['c1'], c2=rr['c2'], c3=rr['c3'], c4=rr['c4'],
                      n_periods=len(rr['tot']))
                 for sl, rr, ok in rows]))

    npass = sum(1 for r in out if r['ok'] and not r['base_mode'])
    nstrat = sum(1 for r in out if not r['base_mode'])
    print('\n--- 判定汇总（%s: PASS %d / %d）---' % (
        '跨周期双段' if len(segments) > 1 else '单段', npass, nstrat))
    for r in out:
        if r['base_mode']:
            continue
        if r['ok']:
            print('    PASS %-18s %s' % (r['label'], ' | '.join(
                '%s 随机%.0f%%' % (s['label'].split(' ')[0], s['pmed'] or 0) for s in r['seg'])))
        else:
            fails = []
            for s in r['seg']:
                if s['ok']:
                    continue
                why = []
                if not s['c1']:
                    why.append('中位不及基准')
                if not s['c2']:
                    why.append('胜率%.0f%%' % s['win'])
                if not s['c3']:
                    why.append('随机%s<90%%' % (('%.0f%%' % s['pmed']) if s['pmed'] is not None else 'n/a'))
                if not s['c4']:
                    why.append('尾部更差')
                fails.append('%s(%s)' % (s['label'].split(' ')[0], ','.join(why)))
            print('    FAIL %-18s %s' % (r['label'], ' ; '.join(fails)))
    if args.json:
        import json
        json.dump(out, open(args.json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('  已存 %s' % args.json)
    print('\n耗时 %.1fs | 退出码 %d (0=有 PASS, 2=全 FAIL)' % (time.time() - t0, 0 if npass else 2))
    return 0 if npass else 2


if __name__ == '__main__':
    sys.exit(main())

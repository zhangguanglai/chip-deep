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
            from pools.config_medical import MEDICAL_CODES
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

        # 日历裁剪到"有信号"的区间，避免前期空仓污染
        all_days = [x[0] for x in self.px.get(self.codes_all[0], {}).items()]
        lo = min(self.byday) if self.byday else None
        if lo is None:
            raise SystemExit("无信号数据")
        self.cal = [x for x in cal if x >= lo and (start is None or x >= start) and (end is None or x <= end)]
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


def evaluate(m, name, fn, label, offsets, sims, hold, seed=20260101):
    rng = np.random.default_rng(seed)

    def periods_for(off):
        return [(m.cal[i], m.cal[min(i + hold - 1, len(m.cal) - 1)])
                for i in range(off, len(m.cal) - hold + 1, hold)]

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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pool', default='tech', choices=['tech', 'medical'])
    ap.add_argument('--strategy', default=None)
    ap.add_argument('--offsets', type=int, default=20)
    ap.add_argument('--sims', type=int, default=2000)
    ap.add_argument('--hold', type=int, default=10)
    ap.add_argument('--start', default=None)
    ap.add_argument('--end', default=None)
    ap.add_argument('--json', default=None, help='结果另存为 json')
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

    print('=== chip-deep 回测防伪门禁 v1.1 ===')
    print('池=%s | 开工日=%d | 随机对照=%d次 | 持有=%d日 | %s' % (
        args.pool, args.offsets, args.sims, args.hold, time.strftime('%Y-%m-%d %H:%M')))
    t0 = time.time()
    m = Market(args.pool, args.start, args.end)
    print('评估区间 %s~%s (%d 交易日) | 池 %d 只 | 有信号 %d 天\n' % (
        m.cal[0], m.cal[-1], len(m.cal), m.n_pool, len(m.byday)))

    strats = build_strategies()
    todo = [(k, f, l) for k, f, l in strats if (args.strategy is None or k == args.strategy)]
    if not todo:
        raise SystemExit('未知策略: %s' % args.strategy)
    print('--- 评估 ---')
    out = []
    for k, f, l in todo:
        r = evaluate(m, k, f, l, args.offsets, args.sims, args.hold)
        ok = judge(r)
        out.append(r)

    npass = sum(1 for r in out if r['ok'])
    print('\n--- 判定汇总（PASS %d / %d）---' % (npass, len(out)))
    for r in out:
        if r['base_mode']:
            continue
        if r['ok']:
            print('    PASS %-18s 中位%+.2f%% vs 基准%+.2f%% | 随机对照%.1f%%' % (
                r['label'], r['med'], r['bmed'], r['pmed']))
        else:
            f = []
            if not r['c1']: f.append('中位不及基准')
            if not r['c2']: f.append('胜率%.0f%%<70%%' % r['win'])
            if not r['c3']: f.append('随机对照%s<90%%' % (('%.1f%%' % r['pmed']) if r['pmed'] is not None else 'n/a'))
            if not r['c4']: f.append('尾部更差')
            print('    FAIL %-18s %s' % (r['label'], ', '.join(f)))
    if args.json:
        import json
        json.dump([{k: v for k, v in r.items() if k != 'tot'} | {'tot': r['tot']} for r in out],
                  open(args.json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('  已存 %s' % args.json)
    print('\n耗时 %.1fs | 退出码 %d' % (time.time() - t0, 0 if npass else 2))
    return 0 if npass else 2


if __name__ == '__main__':
    sys.exit(main())

"""星级信号体检 —— 一次跑完"这个信号到底有没有用"的全套检验（只读）

为什么把它放进仓库
------------------
本脚本是 2026-10-05 那轮结论（见 `docs/analysis/alpha_vs_beta_20261005.md` 与
`negative_results.md` NR-009/NR-010）的实际计算过程。它原先只存在于临时目录，
导致文档里的"复现命令"实际不可复现 —— 这里固化为仓库内的可执行资产。

它做的事（不需要 TUSHARE_TOKEN，不需要网络，不改任何数据库）：
  1. **per-star 表**：各星级的 n / 命中率 acc / 平均收益 EV / 盈亏比 / 覆盖天数
  2. **超额与中性化**：相对本池等权的超额、beta 调整后 alpha、行业中性超额
     （市场代理 = raw_daily 全部代码等权；beta = T 前一日为止的 60 日 OLS，无前视）
  3. **日级配对**：≥4★ − ≤3★ 的同日超额差 + move-block bootstrap 置信区间
  4. **稳健性与去极值**（关键）：CI 对块长/随机种子是否稳定；剔除最好 1%/5%/10%
     交易日后结论是否还在 —— 这一步曾把一个"15/15 显著的弱 alpha"翻转为"尾部现象"

用法::

    python docs/analysis/scripts/star_signal_audit.py                 # 两池全测
    python docs/analysis/scripts/star_signal_audit.py --pool tech
    python docs/analysis/scripts/star_signal_audit.py --json out.json

设计口径（与文档一致，勿轻易改动，否则结论不可比）：
    HOLD=10（T→T+10，主窗口）；beta 窗口 60 日、最少 40 个观测；块长 10 ≈ 一个持有期；
    仅使用 correct10 NOT NULL 且 data_flag IS NULL 的信号行。
"""
import argparse
import json
import os
import sqlite3
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from chipdeep.config.medical import CODES as MED          # noqa: E402
from chipdeep.paths import RAW_DB, pool_db                # noqa: E402

HOLD, BETA_WIN, BETA_MIN, BLOCK, BOOT = 10, 60, 40, 10, 2000
SEEDS = (1, 2, 3)


def load_universe():
    """价格面板 + 日历 + 行业标签。"""
    raw = sqlite3.connect("file:%s?mode=ro" % str(RAW_DB).replace("\\", "/"), uri=True)
    cal = [r[0] for r in raw.execute(
        "SELECT cal_date FROM raw_cal WHERE is_open=1 ORDER BY cal_date")]
    px = pd.read_sql_query("SELECT ts_code, trade_date, close FROM raw_daily", raw)
    raw.close()
    px = px[px["close"] > 0]
    P = px.pivot(index="trade_date", columns="ts_code", values="close").reindex(cal).sort_index()
    return cal, P, P.pct_change(fill_method=None)


def load_sectors():
    """科技池的行业标签（config.toml 的 [batch].stocks 是 [名称, 代码, 行业]）。"""
    try:
        import tomllib
        with open(os.path.join(ROOT, "config.toml"), "rb") as fh:
            stocks = tomllib.load(fh)["batch"]["stocks"]
        return [s[1] for s in stocks], {s[1]: s[2] for s in stocks}
    except Exception:                      # noqa: BLE001 - 缺 config 时退化为"无行业中性"
        return [], {}


def block_ci(vals, block=BLOCK, boot=BOOT, seed=1):
    """日级序列的 move-block bootstrap 95% CI（块长 ≈ 一个持有期）。"""
    v = np.asarray([x for x in vals if np.isfinite(x)], dtype=float)
    if len(v) < 3:
        return (np.nan, np.nan)
    rng = np.random.default_rng(seed)
    n, nb = len(v), int(np.ceil(len(v) / block))
    starts = rng.integers(0, n, size=(boot, nb))
    ix = (starts[:, :, None] + np.arange(block)[None, None, :]) % n
    means = v[ix].reshape(boot, -1)[:, :n].mean(axis=1)
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def main():
    ap = argparse.ArgumentParser(description="星级信号体检（只读）")
    ap.add_argument("--pool", default="both", choices=["tech", "medical", "both"])
    ap.add_argument("--json", default=None, help="把结果另存为 JSON")
    args = ap.parse_args()

    cal, P, R = load_universe()
    TECH, SECTOR = load_sectors()
    pos = {d: i for i, d in enumerate(cal)}
    mkt_idx = (1 + R.mean(axis=1).fillna(0)).cumprod()
    cov = R.rolling(BETA_WIN, min_periods=BETA_MIN).cov(R.mean(axis=1))
    var = R.mean(axis=1).rolling(BETA_WIN, min_periods=BETA_MIN).var()
    BETA = cov.div(var, axis=0)

    def idx_of(codes):
        cols = [c for c in codes if c in R.columns]
        return (1 + R[cols].mean(axis=1).fillna(0)).cumprod()

    sec_idx = {}
    if TECH and SECTOR:
        for s in set(SECTOR.values()):
            sec_idx[s] = idx_of([c for c in TECH if SECTOR[c] == s])

    def ret(idx, d0, d1):
        try:
            return float(idx.loc[d1] / idx.loc[d0] - 1)
        except Exception:                  # noqa: BLE001 - 缺价则该项为 NaN
            return np.nan

    pools = {"tech": TECH, "medical": list(MED)}
    if args.pool != "both":
        pools = {args.pool: pools[args.pool]}
    rows = []
    for pool, codes in pools.items():
        pool_idx = idx_of(codes)
        con = sqlite3.connect("file:%s?mode=ro" % str(pool_db(pool)).replace("\\", "/"), uri=True)
        df = pd.read_sql_query(
            "SELECT ts_code, T_day, stars, chg10 FROM predictions "
            "WHERE correct10 IS NOT NULL AND data_flag IS NULL", con)
        con.close()
        df = df[df["T_day"].isin(pos)]
        for r in df.itertuples(index=False):
            i = pos[r.T_day]
            if i + HOLD >= len(cal):
                continue
            d0, d1 = cal[i], cal[i + HOLD]
            b = BETA.iloc[i - 1][r.ts_code] if (i >= 1 and r.ts_code in BETA.columns) else np.nan
            rows.append((pool, r.ts_code, r.T_day, int(r.stars), float(r.chg10) / 100.0,
                         ret(pool_idx, d0, d1), ret(mkt_idx, d0, d1), b,
                         ret(sec_idx[SECTOR[r.ts_code]], d0, d1)
                         if pool == "tech" and r.ts_code in SECTOR else np.nan))
    df = pd.DataFrame(rows, columns=["pool", "code", "day", "stars", "raw",
                                     "F_pool", "F_mkt", "beta", "F_sec"])
    df["pool_excess"] = df["raw"] - df["F_pool"]
    df["beta_alpha"] = df["raw"] - df["beta"] * df["F_mkt"]
    df["sector_excess"] = df["raw"] - df["F_sec"]
    print("样本 %d 条 | beta 可用 %d | 行业中性可用 %d | 日历 %d 日"
          % (len(df), df["beta"].notna().sum(), df["sector_excess"].notna().sum(), len(cal)))

    out = {}
    for pool in pools:
        g_all = df[df.pool == pool]
        print("\n=== %s · per-star ===" % pool)
        print("  星级      n   天数     acc%      raw%    池超额%   池超中位%   beta    β调整α%   行业中性%")
        for s in sorted(g_all["stars"].unique(), reverse=True):
            g = g_all[g_all.stars == s]
            acc = 100.0 * (g["raw"] > 0).mean()
            f = lambda x: ("%8.2f" % (100 * x)) if np.isfinite(x) else "     n/a"
            print("  %-4s %6d %5d %7.1f %8.2f %10.2f %11.2f %7.2f %10s %11s" % (
                "%d★" % s, len(g), g["day"].nunique(), acc, 100 * g["raw"].mean(),
                100 * g["pool_excess"].mean(), 100 * g["pool_excess"].median(),
                g["beta"].mean(), f(g["beta_alpha"].mean()), f(g["sector_excess"].mean())))
            out.setdefault(pool, {})[int(s)] = {
                "n": int(len(g)), "days": int(g["day"].nunique()), "acc": float(acc),
                "raw": float(g["raw"].mean()),
                "pool_excess": float(g["pool_excess"].mean()),
                "pool_excess_median": float(g["pool_excess"].median()),
                "beta": float(g["beta"].mean()),
                "beta_alpha": float(g["beta_alpha"].mean()),
                "sector_excess": float(g["sector_excess"].mean()),
            }

        print("  日级配对（≥4★ − ≤3★，同日）：")
        dcorr, diff = [], []
        for _day, sub in g_all.groupby("day"):
            if len(sub) >= 5 and sub["stars"].nunique() >= 2:
                c = sub["stars"].corr(sub["pool_excess"], method="spearman")
                if np.isfinite(c):
                    dcorr.append(c)
            hi, lo = sub[sub.stars >= 4], sub[sub.stars <= 3]
            if len(hi) and len(lo):
                diff.append(hi["pool_excess"].mean() - lo["pool_excess"].mean())
        for name, vals in (("星级秩相关 ρ", dcorr), ("高-低 池超额", diff)):
            v = np.asarray([x for x in vals if np.isfinite(x)])
            if len(v) < 3:
                continue
            lo_, hi_ = block_ci(v)
            print("    %-14s 均值 %+6.2f%%  中位 %+6.2f%%  CI=[%+6.2f%%, %+6.2f%%]  胜率 %.0f%%  %s"
                  % (name, 100 * v.mean(), 100 * np.median(v), 100 * lo_, 100 * hi_,
                     100 * (v > 0).mean(), "显著" if (lo_ > 0 or hi_ < 0) else "不显著"))
            out[pool][name] = {"mean": float(v.mean()), "ci": [lo_, hi_],
                               "win": float((v > 0).mean()), "days": int(len(v))}

        if diff:
            v = np.asarray([x for x in diff if np.isfinite(x)])
            print("  稳健性：CI 对块长/种子（高-低 池超额）")
            for blk in (3, 5, 10, 20, 40):
                cis = [block_ci(v, block=blk, seed=sd) for sd in SEEDS]
                excl = sum(1 for a, b in cis if a > 0 or b < 0)
                print("    块长 %-3d  " % blk + "  ".join("[%+5.2f,%+5.2f]" % (a * 100, b * 100)
                                                          for a, b in cis) + "  排除0: %d/3" % excl)
            print("  去极值检验（这是决定性的一步）")
            outs = {}
            for q in (0.99, 0.95, 0.90):
                keep = v[v <= np.quantile(v, q)]
                outs["top%d" % round((1 - q) * 100)] = float(keep.mean())
                print("    剔除最好 %2.0f%% 交易日 → 均值 %+6.2f%%（原 %+6.2f%%）"
                      % ((1 - q) * 100, 100 * keep.mean(), 100 * v.mean()))
            out[pool]["leave_out"] = outs

    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=1)
        print("\n已存 %s" % args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())

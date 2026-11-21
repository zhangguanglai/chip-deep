"""容量检查 —— 策略可执行性筛查

可执行的方法论：见 docs/methodology/falsification_playbook.md 检查 4

背景
----
「统计上有效」不等于「能交易」。一个策略若每天筛出 80 只标的，
即使跑赢基准也毫无意义 —— 你不可能同时持有 80 只。

本工具在**跑任何回测之前**先回答一个问题：
    这个信号每天实际筛出几只？

实测（2026-10，tech 池，中位）：
    >=1星   76 只/天（占池 44%） -> 不可执行
    >=4星    7 只/天             -> 可执行，但该桶回测全 FAIL
    => 有优势的不可执行，可执行的没优势 —— 结构性死结

**顺序建议**：先跑本工具（秒级、只读），容量过了再跑 backtest_guard（分钟级）。
容量这关过不了，后面都不用做。

用法
----
    python capacity_check.py --pool tech
    python capacity_check.py --pool all --max-positions 5
"""
import argparse
import os
import sqlite3
import statistics as st

from chipdeep.storage.log_setup import ensure_stdout_utf8

# (显示名, SQL 条件)；按星级从宽到严
BUCKETS = [
    ("≥1★", "stars >= 1"),
    ("≥3★", "stars >= 3"),
    ("≥4★", "stars >= 4"),
    ("==5★", "stars = 5"),
]

def pool_info(pool):
    """返回 (db_path, 池标的数) —— 配置来自 chipdeep/config/（单一权威）"""
    if pool == "tech":
        from chipdeep.config.tech import DB, CODES
        return DB, len(CODES)
    from chipdeep.config.medical import DB, CODES
    return DB, len(CODES)

def rating(median, n_pool, max_pos, days, total_days):
    """可执行性评级"""
    if median <= 0:
        return "—（无信号）"
    if median > max_pos:
        head = "❌ 不可执行（%d 只/天 > 上限 %d）" % (median, max_pos)
    elif median > max_pos * 0.8:
        head = "⚠️ 偏多（%d 只/天）" % median
    else:
        head = "✅ 可执行（%d 只/天）" % median
    tags = [head]
    if median > n_pool * 0.25:
        tags.append("占池 %.0f%%" % (100.0 * median / n_pool))
    if total_days and days < total_days * 0.5:
        tags.append("仅 %d/%d 天有信号" % (days, total_days))
    return " | ".join(tags)

def check(pool, max_pos):
    """返回超过持仓上限的桶数"""
    db, n_pool = pool_info(pool)
    if not os.path.exists(db):
        print("  [跳过] %s：数据库不存在 %s" % (pool, db))
        return 0
    con = sqlite3.connect(db)
    cols = [r[1] for r in con.execute("PRAGMA table_info(predictions)")]
    # 与 verify_data_quality 的口径保持一致：除权污染行（data_flag）不计入容量
    flag = " AND data_flag IS NULL" if "data_flag" in cols else ""
    total_days = con.execute("SELECT COUNT(DISTINCT T_day) FROM predictions").fetchone()[0]
    print("=== 容量检查：%s 池（%d 只 / %d 个交易日）===" % (pool, n_pool, total_days))
    if flag:
        nf = con.execute("SELECT COUNT(*) FROM predictions WHERE data_flag IS NOT NULL").fetchone()[0]
        print("  （已剔除 %d 笔除权污染标记记录）" % nf)
    print("  %-6s %5s %5s %5s %5s %5s %6s   %s"
          % ("桶", "天数", "中位", "均值", "P10", "P90", "最大", "可执行性"))
    over = 0
    for label, cond in BUCKETS:
        ns = sorted(n for _, n in con.execute(
            "SELECT T_day, COUNT(*) FROM predictions WHERE %s%s GROUP BY T_day" % (cond, flag)))
        if not ns:
            print("  %-6s %5d   —" % (label, 0))
            continue
        # 分位下标做边界保护（原实现对 n<10 会取到越界/退化下标）
        lo = ns[max(0, min(len(ns) - 1, int(0.1 * len(ns))))]
        hi = ns[max(0, min(len(ns) - 1, int(0.9 * len(ns))))]
        med = int(st.median(ns))
        print("  %-6s %5d %5d %5.0f %5d %5d %6d   %s" % (
            label, len(ns), med, sum(ns) / len(ns), lo, hi, ns[-1],
            rating(med, n_pool, max_pos, len(ns), total_days)))
        if med > max_pos:
            over += 1
    con.close()
    print()
    if over:
        print("  ⚠️ %d 个桶超过每日持仓上限 %d 只 → 容量上不可行"
              % (over, max_pos))
        print("     先解决容量，再谈收益（falsification_playbook.md 检查 4）")
    return over

def main():
    ap = argparse.ArgumentParser(description="策略可执行性（容量）筛查 —— 只读")
    ap.add_argument("--pool", default="tech", choices=["tech", "medical", "all"])
    ap.add_argument("--max-positions", type=int, default=10,
                    help="每日可接受的持仓上限（默认 10）")
    args = ap.parse_args()
    ensure_stdout_utf8()          # 统一入口（原为本地 reconfigure + except pass）
    pools = ["tech", "medical"] if args.pool == "all" else [args.pool]
    for p in pools:
        check(p, args.max_positions)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

"""数据资产盘点（只读）—— 原始行情/筹码 + 回测飞轮

固化 2026-10-10 那次盘点的全部查询，供随时复跑（见 `docs/analysis/data_asset_review_20261010.md`）。
不改任何数据库、不需要 TUSHARE_TOKEN、不需要网络。

输出六部分：
  1. 文件层（体积 / 修改时间）
  2. 原始层：各表行数、品种数、日期范围、缺口
  3. 原始层异常：筹码 SUM(percent) 分布、逐股覆盖率
  4. 飞轮层：predictions 规模 / stars / 标签覆盖 / 列填充率 / 写入时间线
  5. 遗留与死列（写入面 vs 52 列）
  6. 面板构成与全市场扩容估算

用法::

    python docs/analysis/scripts/data_asset_review.py            # 全部
    python docs/analysis/scripts/data_asset_review.py --quick     # 跳过 raw_chips 全表扫描（约 30s → 1s）
"""
import argparse
import os
import sqlite3
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from chipdeep.paths import DATA_DIR, RAW_DB, pool_db          # noqa: E402

# 写入 predictions 的活列（与 db_writer.SIGNAL_COLUMNS 保持一致，用于识别遗留列）
try:
    from chipdeep.storage.db_writer import SIGNAL_COLUMNS as LIVE_COLS
except Exception:                                             # noqa: BLE001
    LIVE_COLS = []
# 由 labels.py 独占管理的标签列
LABEL_COLS = ["chg5", "correct5", "chg10", "correct10"]


def ro(path):
    return sqlite3.connect("file:%s?mode=ro" % str(path).replace("\\", "/"), uri=True)


def tables(con):
    return [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]


def main():
    ap = argparse.ArgumentParser(description="数据资产盘点（只读）")
    ap.add_argument("--quick", action="store_true", help="跳过 raw_chips 全表聚合")
    args = ap.parse_args()

    print("=" * 78)
    print("1. 文件层")
    print("=" * 78)
    for f in sorted(os.listdir(DATA_DIR)):
        p = os.path.join(DATA_DIR, f)
        if os.path.isfile(p):
            st = os.stat(p)
            print("  %-24s %9.1f MB  %s" % (
                f, st.st_size / 1e6, time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))))

    raw = ro(RAW_DB)
    print("\n" + "=" * 78)
    print("2. 原始层各表")
    print("=" * 78)
    date_cols = ("trade_date", "cal_date")
    code_cols = ("ts_code", "code")
    for t in tables(raw):
        cols = [r[1] for r in raw.execute("PRAGMA table_info(%s)" % t)]
        n = raw.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
        extra = ""
        dc = next((c for c in date_cols if c in cols), None)
        cc = next((c for c in code_cols if c in cols), None)
        if dc:
            mn, mx = raw.execute("SELECT MIN(%s), MAX(%s) FROM %s" % (dc, dc, t)).fetchone()
            extra += " | %s~%s" % (mn, mx)
        if cc:
            extra += " | 品种 %d" % raw.execute("SELECT COUNT(DISTINCT %s) FROM %s" % (cc, t)).fetchone()[0]
        print("  %-16s %12s 行%s" % (t, "{:,}".format(n), extra))

    print("\n  交易日缺口（对照 raw_cal 开放日）:")
    cal = [r[0] for r in raw.execute(
        "SELECT cal_date FROM raw_cal WHERE is_open=1 ORDER BY cal_date")]
    if cal:
        for t in tables(raw):
            cols = [r[1] for r in raw.execute("PRAGMA table_info(%s)" % t)]
            if "trade_date" not in cols:
                continue
            have = {r[0] for r in raw.execute("SELECT DISTINCT trade_date FROM %s" % t)}
            missed = [d for d in cal if d not in have]
            print("    %-16s 日历 %d 日 | 缺 %d 日 %s" % (
                t, len(cal), len(missed), missed[:8] + (["…"] if len(missed) > 8 else [])))

    print("\n" + "=" * 78)
    print("3. 原始层异常")
    print("=" * 78)
    if args.quick:
        print("  （--quick：跳过 raw_chips 聚合）")
    else:
        rows = raw.execute("""
        SELECT CASE WHEN s BETWEEN 95 AND 105 THEN '95~105 正常'
                    WHEN s > 105 AND s <= 150 THEN '105~150 偏高'
                    WHEN s > 150 THEN '>150 疑似量纲/重复'
                    WHEN s >= 50 THEN '50~95 偏低'
                    ELSE '<50 近乎空记录' END band, COUNT(*)
        FROM (SELECT SUM(percent) s FROM raw_chips GROUP BY ts_code, trade_date)
        GROUP BY 1""").fetchall()
        tot = sum(n for _, n in rows) or 1
        print("  筹码 SUM(percent) 分布（理论≈100）:")
        for band, n in sorted(rows, key=lambda x: -x[1]):
            print("    %-20s %8s  (%.2f%%)" % (band, "{:,}".format(n), 100.0 * n / tot))
        have = raw.execute("SELECT COUNT(DISTINCT ts_code||'|'||trade_date) FROM raw_chips").fetchone()[0]
        codes = raw.execute("SELECT COUNT(DISTINCT ts_code) FROM raw_daily").fetchone()[0]
        theo = codes * len(cal)
        print("  (股,日) 筹码覆盖率: %s / %s = %.1f%%" % ("{:,}".format(have),
                                                        "{:,}".format(theo), 100.0 * have / theo))
    raw.close()

    for pool in ("tech", "medical"):
        con = ro(pool_db(pool))
        print("\n" + "=" * 78)
        print("4. 飞轮层 %s.db" % pool)
        print("=" * 78)
        n = con.execute("SELECT COUNT(*) FROM predictions").fetchone()[0]
        mn, mx, days = con.execute(
            "SELECT MIN(T_day), MAX(T_day), COUNT(DISTINCT T_day) FROM predictions").fetchone()
        codes = con.execute("SELECT COUNT(DISTINCT ts_code) FROM predictions").fetchone()[0]
        print("  predictions: %s 行 | %d 只 | %d 交易日 | %s~%s" % ("{:,}".format(n), codes, days, mn, mx))
        print("  stars 分布:", con.execute(
            "SELECT stars, COUNT(*) FROM predictions GROUP BY stars ORDER BY stars").fetchall())
        lab = con.execute("SELECT COUNT(*) FROM predictions WHERE correct10 IS NOT NULL "
                          "AND data_flag IS NULL").fetchone()[0]
        print("  可用 T+10 标签: %s (%.1f%%)" % ("{:,}".format(lab), 100.0 * lab / n))

        cols = [r[1] for r in con.execute("PRAGMA table_info(predictions)")]
        legacy = [c for c in cols if LIVE_COLS and c not in LIVE_COLS and c not in LABEL_COLS]
        dead = [c for c in legacy if con.execute(
            "SELECT COUNT(*) FROM predictions WHERE %s IS NOT NULL AND %s != ''" % (c, c)
        ).fetchone()[0] == 0]
        print("  列总数 %d | 活列 %d | 非活列 %d（其中恒空死列 %d: %s）"
              % (len(cols), len(LIVE_COLS), len(legacy), len(dead), ", ".join(dead) or "无"))
        if "engine_version" in cols:
            print("  engine_version: 已落盘 ✅")
        else:
            print("  engine_version: **未落盘** ⚠️（表为混合版本且无标记）")

        print("  写入时间线（created_at 按月）:")
        for ym, c, a, b in con.execute(
                "SELECT substr(created_at,1,7), COUNT(*), MIN(T_day), MAX(T_day) "
                "FROM predictions GROUP BY 1 ORDER BY 1"):
            print("    %-8s %8s 行 | T_day %s~%s" % (ym, "{:,}".format(c), a, b))
        for t in tables(con):
            if t != "predictions":
                c = con.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
                print("  %s: %s 行" % (t, "{:,}".format(c)))
                if t == "verification_history" and c:
                    last = con.execute("SELECT MAX(run_at) FROM verification_history").fetchone()[0]
                    print("    → 最后写入: %s | **现行代码无写入者**（遗留表）" % last)
        con.close()

    print("\n" + "=" * 78)
    print("5. 面板构成与扩容估算")
    print("=" * 78)
    try:
        import tomllib
        tech = [s[1] for s in tomllib.load(open(os.path.join(ROOT, "config.toml"), "rb"))["batch"]["stocks"]]
    except Exception:                                          # noqa: BLE001
        tech = []
    from chipdeep.config.medical import CODES as med
    raw = ro(RAW_DB)
    panel = {r[0] for r in raw.execute("SELECT DISTINCT ts_code FROM raw_daily")}
    basic = raw.execute("SELECT COUNT(*) FROM raw_basic").fetchone()[0]
    rows = raw.execute("SELECT COUNT(*) FROM raw_chips").fetchone()[0] if not args.quick else 16298723
    raw.close()
    print("  全市场名单 raw_basic: %s 只" % "{:,}".format(basic))
    print("  有行情面板: %d 只（tech %d + medical %d + 池外 %d）= 全市场 %.1f%%"
          % (len(panel), len(tech), len(med), len(panel - set(tech) - set(med)),
             100.0 * len(panel) / basic))
    per_day = rows / 163727 if not args.quick else 99.5
    full = basic * len(cal) * per_day
    print("  扩容到全市场: %s 行（%.1f×）≈ %.1f GB（按 %.0f 字节/行）"
          % ("{:,}".format(int(full)), full / rows, full * (1680.1e6 / rows) / 1e9, 1680.1e6 / rows))
    print("  注意：扩容改善横截面精度，但**不改变独立持有期数量**（时间维度）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

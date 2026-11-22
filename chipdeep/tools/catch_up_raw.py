"""catch_up_raw.py — 把原始层补齐到最新交易日（v3.0.0）

为什么需要它
------------
实测（2026-10-10）原始层并非"零缺日"，而是 **2026-09-19 起下载管道就坏了**：

| 交易日 | daily | chips | perf | turnover |
|:--|:--|:--|:--|:--|
| 09-16~09-18 | 386/386 | 386/386 | 386/386 | 386/386 |
| 09-21~09-30 | **1~2/434** | 74/434 | **1/434** | **0/434** |
| 10-08~10-09 | 0 | 0 | 0 | 0 |

（"日期级完整"曾让人误判为"数据级完整"：只要某日有 1 行，按日期查缺口就看不见。）

同时补上两个数据层缺陷：
* `TushareLocalProvider.trade_cal()` 原先只判 `len(rows)>=10` 就返回缓存，**不看区间覆盖**
  → 新月份的交易日永远补不进来（日历曾停在 2026-09-30）。
* `raw_turnover` **全仓没有写入者**（core 只读不写）→ 新增 `daily_basic()` 缓存方法。

用法::

    python -m chipdeep.tools.catch_up_raw                      # 补齐到最新交易日
    python -m chipdeep.tools.catch_up_raw --dry-run            # 只报告要补什么
    python -m chipdeep.tools.catch_up_raw --limit-codes 3      # 冒烟测试
    python -m chipdeep.tools.catch_up_raw --no-chips           # 跳过筹码（最慢的一步）
    python -m chipdeep.tools.catch_up_raw --start 20260919 --end 20261009

退出码：0 = 无失败；2 = 有失败项（逐项已记录）。可安全重复运行（幂等）。
"""
import argparse
import sys
import time

from chipdeep.storage import db as _db
from chipdeep.storage.log_setup import ensure_stdout_utf8, get_logger
from chipdeep.storage.provider import get_provider

log = get_logger(__name__)

TABLES = ("raw_daily", "raw_chips", "raw_perf", "raw_turnover")
SLEEP_RANGE = 0.25      # daily / cyq_perf / daily_basic（一次取整段）
SLEEP_CHIPS = 0.30      # cyq_chips（一次只取一天）
RATE_LIMIT_WAIT = 60


def _codes(pool):
    if pool == "tech":
        from chipdeep.config.tech import CODES
        return list(CODES)
    if pool == "medical":
        from chipdeep.config.medical import CODES
        return list(CODES)
    from chipdeep.config.medical import CODES as MED
    from chipdeep.config.tech import CODES as TECH
    return list(dict.fromkeys(list(TECH) + list(MED)))


def _call(fn, desc, code, failures, retry_on_limit=True):
    """调用取数接口：失败**必须可见**（记录到 failures），频率限制等 60s 重试一次。"""
    try:
        return fn()
    except Exception as exc:                     # noqa: BLE001 - 逐标的容错，但绝不静默
        msg = str(exc)
        limited = ("Frequency" in msg or "每分钟" in msg or "limit" in msg.lower())
        if limited and retry_on_limit:
            log.warning("触发频率限制，等待 %ds 后重试 %s", RATE_LIMIT_WAIT, desc)
            time.sleep(RATE_LIMIT_WAIT)
            try:
                return fn()
            except Exception as exc2:            # noqa: BLE001 - 重试仍失败则记录
                failures.append((code, "%s: %s" % (desc, str(exc2)[:100])))
                return None
        failures.append((code, "%s: %s" % (desc, msg[:100])))
        return None


def _open_days(con, start, end):
    return [r[0] for r in con.execute(
        "SELECT cal_date FROM raw_cal WHERE is_open=1 AND cal_date BETWEEN ? AND ? "
        "ORDER BY cal_date", (start, end))]


def _have_pairs(con, table, start, end):
    """该表在区间内已有的 (ts_code, trade_date) 集合。"""
    return {(r[0], r[1]) for r in con.execute(
        "SELECT ts_code, trade_date FROM %s WHERE trade_date BETWEEN ? AND ?" % table,
        (start, end))}


def _first_seen(con):
    """每只标的**首次有数据**的交易日（跨 4 表取最早）。

    作用：界定"**期望区间**"。上市前的日期永远不可能有数据，
    若不排除，`688818.SH` 之类会永远显示"缺 280+ 天"，且复核永远达不到 0。
    """
    rows = con.execute("""
        SELECT ts_code, MIN(d) FROM (
            SELECT ts_code, MIN(trade_date) AS d FROM raw_daily   GROUP BY ts_code
            UNION ALL SELECT ts_code, MIN(trade_date) FROM raw_perf    GROUP BY ts_code
            UNION ALL SELECT ts_code, MIN(trade_date) FROM raw_chips   GROUP BY ts_code
            UNION ALL SELECT ts_code, MIN(trade_date) FROM raw_turnover GROUP BY ts_code
        ) GROUP BY ts_code""").fetchall()
    return {r[0]: r[1] for r in rows}


def _missing_by_code(con, table, codes, days, first_seen):
    """逐标的缺口：{code: [缺失交易日...]}（已剔除上市前的日期）。

    ⚠️ 这里**必须**逐标的算，不能看 `MAX(trade_date)`：只要有一只标的已经到最新，
    表级 MAX 就等于最新日，于是"其余 385 只停在 09-30"这种**覆盖率塌陷完全隐形**。
    （本工具初版就犯了这个错 —— 与它要修的那个缺陷同源，已由 dry-run 抓出。）
    """
    if not days:
        return {}
    have = _have_pairs(con, table, days[0], days[-1])
    out = {}
    for c in codes:
        f0 = first_seen.get(c, days[0])
        miss = [d for d in days if d >= f0 and (c, d) not in have]
        if miss:
            out[c] = miss
    return out


def _coverage(con, codes, days, first_seen):
    """区间内**逐标的**缺失 (股,日) 数（比"按日计数"严格）。"""
    return {t: sum(len(v) for v in _missing_by_code(con, t, codes, days, first_seen).values())
            for t in TABLES}


def main():
    ensure_stdout_utf8()
    ap = argparse.ArgumentParser(description="把原始层补齐到最新交易日")
    ap.add_argument("--pool", default="all", choices=["tech", "medical", "all"])
    ap.add_argument("--start", default=None, help="默认为各表最新日期的次日")
    ap.add_argument("--end", default=None, help="默认为日历中不晚于今天的最后一个交易日")
    ap.add_argument("--no-chips", action="store_true", help="跳过筹码（最慢的一步）")
    ap.add_argument("--limit-codes", type=int, default=0, help="只用前 N 只（冒烟测试）")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    con = _db.raw()
    pro = get_provider()

    today = time.strftime("%Y%m%d")
    # 1) 先刷日历（provider 已修区间覆盖判断）
    pro.trade_cal(start_date="20250101", end_date="20261231")
    cal_max = con.execute("SELECT MAX(cal_date) FROM raw_cal WHERE is_open=1 AND cal_date<=?",
                          (today,)).fetchone()[0]
    cal_min = con.execute("SELECT MIN(cal_date) FROM raw_cal WHERE is_open=1").fetchone()[0]
    end = args.end or cal_max
    start = args.start or cal_min
    days = _open_days(con, start, end)
    codes = _codes(args.pool)
    if args.limit_codes:
        codes = codes[:args.limit_codes]

    # 逐标的缺口（**不能**用表级 MAX：见 _missing_by_code 的注释）
    first_seen = _first_seen(con)
    missing = {t: _missing_by_code(con, t, codes, days, first_seen) for t in TABLES}
    before = {t: sum(len(v) for v in missing[t].values()) for t in TABLES}

    print("=== 补齐计划 ===")
    print("  池=%s | 标的 %d 只 | 区间 %s~%s（%d 个交易日）"
          % (args.pool, len(codes), start, end, len(days)))
    for t in TABLES:
        print("  %-14s 缺 %6d 个(股,日)  涉及 %3d 只标的" % (t, before[t], len(missing[t])))
    if args.dry_run:
        worst = sorted(((len(v), t, c, v[0]) for t in TABLES for c, v in missing[t].items()),
                       reverse=True)[:5]
        print("  （--dry-run：未下载）缺口最大的示例: %s" % worst)
        return 0

    failures = []
    t0 = time.time()
    calls = 0

    # 2) 区间类：daily / cyq_perf / 换手 —— 只对**确实有缺口**的标的发起
    for i, code in enumerate(codes, 1):
        for table, fetch in (("raw_daily", pro.daily), ("raw_perf", pro.cyq_perf),
                             ("raw_turnover", pro.daily_basic)):
            miss = missing[table].get(code)
            if not miss:
                continue
            _call(lambda f=fetch, c=code, a=miss[0], b=miss[-1]:
                  f(ts_code=c, start_date=a, end_date=b), table, code, failures)
            calls += 1
            time.sleep(SLEEP_RANGE)
        if i % 25 == 0 or i == len(codes):
            print("  [区间类] %d/%d 只 | 已发 %d 次请求 | 已用 %.0fs | 失败 %d"
                  % (i, len(codes), calls, time.time() - t0, len(failures)), flush=True)

    # 3) 筹码：逐 (股,日)
    if not args.no_chips:
        have = _have_pairs(con, "raw_chips", start, end)
        todo = [(c, d) for c in codes for d in days
                if d >= first_seen.get(c, days[0]) and (c, d) not in have]
        print("\n  筹码待补 %d 个 (股,日)" % len(todo))
        for j, (c, d) in enumerate(todo, 1):
            _call(lambda c=c, d=d: pro.cyq_chips(ts_code=c, trade_date=d),
                  "cyq_chips", "%s@%s" % (c, d), failures)
            time.sleep(SLEEP_CHIPS)
            if j % 200 == 0 or j == len(todo):
                print("  [筹码] %d/%d | 已用 %.0fs | 失败 %d"
                      % (j, len(todo), time.time() - t0, len(failures)), flush=True)

    # 4) 复核
    after = _coverage(con, codes, days, first_seen)
    print("\n=== 复核（区间内仍缺的 (股,日)）===")
    for t in TABLES:
        print("  %-14s %6d -> %-6d  %s" % (t, before[t], after[t],
                                            "OK" if after[t] == 0 else "仍缺"))
    print("\n用时 %.0fs | 请求 %d 次 | 失败 %d 项" % (time.time() - t0, calls, len(failures)))
    if failures:
        log.warning("失败明细（前 10）:")
        for who, why in failures[:10]:
            log.warning("  %s: %s", who, why)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

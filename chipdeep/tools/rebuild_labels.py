"""T+5 / T+10 标签重建 —— 恢复被清空的回测标签（v3.0 · 步1）

为什么需要
----------
1. `db_writer` 曾用 `INSERT OR REPLACE` 只写 38/52 列，重扫历史日会把
   `correct5/chg5/correct10/chg10` 清成 NULL（P0-1 已复现）；
2. `run_daily` 还会在扫描前 `delete_day()`，于是标签**只减不增**；
3. 全仓**没有任何活跃代码**能重建标签 —— T+10 的写入者根本不存在。

实测缺口（2026-10-04 快照）：
    tech    T+5  12,884 / 28,542 行（45.1%）
    medical T+5  26,980 / 48,845 行（55.2%）
而按可打标窗口衡量，缺口远大于"尾部 10 天"。

用法::

    python -m chipdeep.tools.rebuild_labels --pool all --dry-run   # 先看会写多少
    python -m chipdeep.tools.rebuild_labels --pool all             # 补齐 NULL（安全）
    python -m chipdeep.tools.rebuild_labels --pool tech --validate # 反查语义是否正确
    python -m chipdeep.tools.rebuild_labels --pool tech --force    # 全部重算

安全约束
--------
* `force=False`（默认）**只填 NULL**，绝不覆盖已有标签；
* **`data_flag` 非空的污染行一律跳过** —— 按 schema 约定它们的 chg/correct 必须
  保持 NULL 以剔除出统计（本项目 248 行：tech 136 + medical 112）。
  第一版会把这些行一并填上，等于把除权跳变重新灌回准确率统计。

语义与 LEGACY 逐字一致，已用存量 78,746 行标签回归验证（零不一致）：
    chg = round((close(T+n) / price_T - 1) * 100, 2);  correct = 1 if chg > 0 else 0
"""
import argparse
import sys

from chipdeep.storage import db, labels
from chipdeep.storage.log_setup import ensure_stdout_utf8, get_logger

log = get_logger(__name__)


def main(argv=None):
    ap = argparse.ArgumentParser(description="T+5/T+10 标签重建")
    ap.add_argument("--pool", default="all", choices=["tech", "medical", "all"])
    ap.add_argument("--horizons", default="5,10", help="逗号分隔，默认 5,10")
    ap.add_argument("--code", default=None, help="仅处理该标的")
    ap.add_argument("--force", action="store_true", help="重算全部（覆盖已有标签）")
    ap.add_argument("--dry-run", action="store_true", help="只统计，不写库")
    ap.add_argument("--validate", action="store_true",
                    help="用存量标签反查本模块语义（只读）")
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args(argv)

    ensure_stdout_utf8()
    horizons = tuple(int(x) for x in args.horizons.split(",") if x.strip())
    pools = ("tech", "medical") if args.pool == "all" else (args.pool,)
    raw = db.raw()
    rc = 0

    for pool in pools:
        con = db.predictions(pool)
        if args.validate:
            print("=== %s：语义反查（只读）===" % pool)
            for h in horizons:
                checked, bad = labels.validate_against_existing(
                    con, raw, pool, horizon=h, limit=args.limit)
                status = "全部一致" if not bad else "**不一致 %d 例**" % len(bad)
                print("  T+%-2d 校验 %d 行 -> %s" % (h, checked, status))
                for b in bad[:5]:
                    print("      %s" % (b,))
                if bad:
                    rc = 1
            continue

        rep = labels.refresh(con, raw, pool, horizons, code=args.code,
                             force=args.force, limit=args.limit, dry_run=args.dry_run)
        print("=== %s%s ===" % (pool, "（dry-run，未写库）" if args.dry_run else ""))
        print("  " + rep.summary())
        cov = labels.coverage(con)
        for h in horizons:
            c = cov["T+%d" % h]
            print("  T+%d 覆盖: 行 %d/%d (%.1f%%) | 交易日 %d/%d"
                  % (h, c["rows_filled"], cov["rows"], c["row_rate"],
                     c["days_filled"], c["days_total"]))
    return rc


if __name__ == "__main__":
    sys.exit(main())

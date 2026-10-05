"""建库入口 —— "全新环境可复现"的唯一保证点（v3.0 · 步1）

为什么需要
----------
重构前：`predictions` 表**全仓无人创建**，`raw_turnover` 只存在于
`schema/raw_data.sql`（不被执行）而代码的内联 DDL 漏建它。后果是
全新环境跑 `run_daily` 必然 "no such table"，或让换手率静默为 0。

本脚本执行 `schema/*.sql`（唯一 DDL 权威），一次建齐：
  * raw_data.db 的 6 张表（含 raw_turnover）
  * tech.db / medical.db 的 predictions（52 列）

用法::

    python -m chipdeep.tools.init_db                 # 建表（幂等、快）
    python -m chipdeep.tools.init_db --indexes       # 同时建索引
    python -m chipdeep.tools.init_db --pool tech

⚠️ `--indexes` 会为 1.6 GB / 16.3M 行的 raw_chips 建索引，真实耗时并增大文件，
   因此**默认不建**；日常连接只执行"建表"（幂等且廉价）。
"""
import argparse
import sys

from chipdeep.storage import db
from chipdeep.storage.log_setup import ensure_stdout_utf8


def main(argv=None):
    ap = argparse.ArgumentParser(description="chip-deep 建库 / 建索引")
    ap.add_argument("--pool", default="all", choices=["tech", "medical", "all"])
    ap.add_argument("--indexes", action="store_true",
                    help="同时创建索引（raw_chips 16.3M 行，会耗时）")
    ap.add_argument("--no-raw", action="store_true", help="跳过 raw_data.db")
    args = ap.parse_args(argv)

    ensure_stdout_utf8()
    pools = ("tech", "medical") if args.pool == "all" else (args.pool,)
    print("=== chip-deep 建库（DDL 权威: schema/*.sql）===")
    report = db.init(pools=pools, with_raw=not args.no_raw, with_indexes=args.indexes)
    for path, n in report.items():
        print("  %-52s %2d 条 DDL" % (path, n))
    print("索引: %s" % ("已创建" if args.indexes else "跳过（加 --indexes 启用）"))
    return 0


if __name__ == "__main__":
    sys.exit(main())

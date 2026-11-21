"""Backfill missing trading days into a pool DB — v3.0.0

v3.0.0 修复
-----------
* **路径**：`BASE = dirname(__file__)` 在包化后指向 `chipdeep/tools/`，
  于是 `data/tech.db`、`config.toml` 全部解析到不存在的路径（第三个同类缺陷）。
  现统一走 `chipdeep.paths`。
* **stdout 编码**：删除 `io.TextIOWrapper` 二次包装，改用 `ensure_stdout_utf8()`。
* **写入**：复用 `db_writer.sync_day` 的单事务 upsert（保留标签，且不会留下半日数据）。
* 异常不再 `pass`，逐标的记录原因。

Usage:
    python -m chipdeep.tools.backfill_tech_gaps
"""
import logging
import sys

from chipdeep.config.tech import CODES as TECH_CODES
from chipdeep.engine.core import analyze_one
from chipdeep.primitives.market_momentum import _market_momentum
from chipdeep.storage import db as _db
from chipdeep.storage.db_writer import sync_day
from chipdeep.storage.log_setup import ensure_stdout_utf8, get_logger

log = get_logger(__name__)


def backfill(codes=None, pool='tech'):
    codes = list(codes or TECH_CODES)
    con = _db.predictions(pool)
    raw = _db.raw()

    # 只回填"raw_daily 覆盖足够"的交易日（覆盖不足的日子引擎无法分析）
    min_codes = max(1, int(len(codes) * 0.99))
    all_days = [r[0] for r in raw.execute(
        "SELECT trade_date FROM raw_daily GROUP BY trade_date "
        "HAVING COUNT(DISTINCT ts_code)>=? ORDER BY trade_date", (min_codes,)).fetchall()]
    db_days = set(r[0] for r in con.execute('SELECT DISTINCT T_day FROM predictions').fetchall())
    missing = [d for d in all_days if d not in db_days]
    print('待回填: %d 天 %s' % (len(missing), missing), flush=True)
    if not missing:
        print('无缺口，跳过')
        return 0

    total_ok = total_err = 0
    for td in missing:
        reg = _market_momentum(target_date=td)
        reg_v = reg[0] if reg else 0
        results, day_err = [], 0
        for code in codes:
            try:
                r = analyze_one(code, 30, d_today_str=td, _market_regime=reg_v)
                if r.get('error'):
                    day_err += 1
                    continue
                if r.get('stars', 0) <= 0:
                    continue
                results.append(r)
            except Exception as exc:          # noqa: BLE001 - 单只失败不阻断整日
                day_err += 1
                log.warning('分析失败 %s %s: %s: %s', td, code, type(exc).__name__, exc)
        day_ok, _deleted = sync_day(con, td, results, reg_v, pool)
        total_ok += day_ok
        total_err += day_err
        print('  %s: +%d 信号 | 累计%d%s' % (
            td, day_ok, total_ok, ('  ⚠ 失败 %d' % day_err) if day_err else ''), flush=True)

    r = con.execute('SELECT COUNT(*), COUNT(DISTINCT T_day) FROM predictions').fetchone()
    print('完成: %d 条 / %d 天%s' % (
        r[0], r[1], ('  | 累计失败 %d' % total_err) if total_err else ''), flush=True)
    return 0 if not total_err else 2


if __name__ == '__main__':
    ensure_stdout_utf8()
    sys.exit(backfill())

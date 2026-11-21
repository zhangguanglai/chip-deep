"""Daily raw-data downloader — v3.0.0

v3.0.0 修复
-----------
* **stdout 编码**：删除 `io.TextIOWrapper` 二次包装（P0-4），改 `ensure_stdout_utf8()`。
* **路径**：改走 `chipdeep.paths`（原 `DATA_DIR` 拼接 + 自建连接）。
* **写入**：改走 Provider 的 cache-first 单一路径（内部即 `INSERT OR IGNORE`），
  不再在工具里重复一份 INSERT 列映射。
* **异常可见**：原 `except Exception: pass` 会把鉴权/限频失败整日吞掉，
  且只识别字符串 `'Frequency'`；现逐标的记录原因并统计。
* **计数**：原 `if ok % 30 == 0` 用"成功数"做取模，失败时每轮都成立；
  现按循环序号提交。

Usage:
    python -m chipdeep.tools.download_today [--pool medical] [--date 20260713]
"""
import argparse
import logging
import sys
import time

from chipdeep.storage import db as _db
from chipdeep.storage.log_setup import ensure_stdout_utf8, get_logger
from chipdeep.storage.provider import get_provider

log = get_logger(__name__)

MIN_COVER_RATIO = 0.5
COMMIT_EVERY = 30


def download_daily(pool_name="tech", target_date=None):
    """补下载目标日的 daily / cyq_perf；返回 (daily_ok, perf_ok, failures)。"""
    from chipdeep.engine.core import auto_detect_today
    if target_date is None:
        target_date = auto_detect_today()

    if pool_name == "tech":
        from chipdeep.config.tech import CODES
    else:
        from chipdeep.config.medical import CODES

    con = _db.raw()
    pro = get_provider()
    failures = []

    existing = con.execute(
        'SELECT COUNT(DISTINCT ts_code) FROM raw_daily WHERE trade_date=?',
        (target_date,)).fetchone()[0]
    print('%s: %d/%d stocks cached' % (target_date, existing, len(CODES)))
    floor = max(1, int(len(CODES) * MIN_COVER_RATIO))

    # ── daily ──────────────────────────────────────────────
    ok = 0
    if existing >= len(CODES) * 0.9:
        print('daily: already sufficient, skip')
    else:
        print('Downloading daily for %d stocks...' % len(CODES))
        for i, code in enumerate(CODES, 1):
            try:
                df = pro.daily(ts_code=code, start_date=target_date,
                               end_date=target_date,
                               fields='ts_code,trade_date,open,high,low,close,vol,amount')
                if df is not None and len(df) > 0:
                    ok += 1
            except Exception as exc:          # noqa: BLE001 - 逐标的容错，失败必须可见
                failures.append((code, '%s: %s' % (type(exc).__name__, str(exc)[:80])))
                if 'Frequency' in str(exc):
                    print('Rate limited, waiting 60s...')
                    time.sleep(60)
            if i % COMMIT_EVERY == 0:
                print('  %d/%d (ok=%d)' % (i, len(CODES), ok), flush=True)
            time.sleep(0.2)
        final = con.execute(
            'SELECT COUNT(DISTINCT ts_code) FROM raw_daily WHERE trade_date=?',
            (target_date,)).fetchone()[0]
        print('daily done: %d/%d stocks (ok=%d)' % (final, len(CODES), ok))

    # ── perf ───────────────────────────────────────────────
    perf = con.execute(
        'SELECT COUNT(DISTINCT ts_code) FROM raw_perf WHERE trade_date=?',
        (target_date,)).fetchone()[0]
    ok2 = 0
    if perf >= floor:
        print('perf: already sufficient (%d), skip' % perf)
    else:
        print('Downloading perf (%d cached, floor %d)...' % (perf, floor))
        for i, code in enumerate(CODES, 1):
            try:
                df = pro.cyq_perf(ts_code=code, start_date=target_date, end_date=target_date)
                if df is not None and len(df) > 0:
                    ok2 += 1
            except Exception as exc:          # noqa: BLE001 - 逐标的容错，失败必须可见
                failures.append((code, 'perf %s: %s' % (type(exc).__name__, str(exc)[:70])))
            if i % COMMIT_EVERY == 0:
                print('  perf %d/%d (ok=%d)' % (i, len(CODES), ok2), flush=True)
            time.sleep(0.15)
        perf = con.execute(
            'SELECT COUNT(DISTINCT ts_code) FROM raw_perf WHERE trade_date=?',
            (target_date,)).fetchone()[0]
        print('perf done: %d stocks' % perf)

    if failures:
        log.warning('%d 只标的下载失败（原实现会静默吞掉）:', len(failures))
        for code, why in failures[:5]:
            log.warning('  %s: %s', code, why)
        if len(failures) > 5:
            log.warning('  ... 其余 %d 条', len(failures) - 5)
    return ok, ok2, failures


if __name__ == '__main__':
    ensure_stdout_utf8()
    p = argparse.ArgumentParser()
    p.add_argument('--pool', default='tech')
    p.add_argument('--date', default=None)
    args = p.parse_args()
    _ok, _ok2, _fail = download_daily(args.pool, args.date)
    sys.exit(2 if _fail else 0)

"""raw_data.py - Tushare local data warehouse v2.0.0 (cache-first)

v2.0.0（步1）变更
-----------------
1. **连接与 DDL 交给 `chipdeep.storage.db`**：原 `_get_db()` 每次调用都
   `sqlite3.connect` + 5×`CREATE TABLE` + 2×`PRAGMA` + `commit`，而 `analyze()`
   每标的约调用本模块 20 次 → 171 只/日 ≈ 3,400 次连接 / 16,800 条 DDL。
   现改为进程内共享连接，DDL 只在首次连接时执行一次。
2. **建表清单来自 `schema/raw_data.sql`**（唯一 DDL 权威）：原先的内联 DDL
   漏建 `raw_turnover`，导致按代码重建的库必然让换手率静默为 0。
3. **不再手动 `close()`**：连接归 `db` 模块管理（`db.close_all()` 统一回收）。
4. **缓存覆盖不足时记 WARNING**：原实现只比较 `cached_end >= end_date`，
   忽略 `start_date`，可能把 3 行缓存当成 30 日窗口的"完整"数据（P1-7）。
   v2.0.0 不改写返回语义（避免影响既有回归），但会**显式告警**，不再静默。
"""
import logging
import os
import time

import tushare as ts

from chipdeep.paths import RAW_DB
from chipdeep.storage import db as _db

__all__ = ["TushareLocalProvider", "DB_PATH", "_get_db"]

log = logging.getLogger(__name__)

DB_PATH = RAW_DB

# ── Tushare 频率限制保护 ───────────────────────────────────
# cyq_chips 等接口约 200次/分钟。冷缓存扫描时 analyze_one 会密集调用，
# 若无节流会瞬间超限 → 整批标的分析失败（predictions 远低于下限、健康检查红）。
# 仅在**真实 API 调用**（缓存未命中）后节流；缓存命中不走这里，故热扫描仍快。
_PRO_THROTTLE = 0.30          # 每次成功 API 调用后间隔（秒）→ 实测约 120-150 次/分
_RATE_LIMIT_WAIT = 65         # 命中限流后退避秒数（>60s 跨过 1 分钟窗口）
_RATE_LIMIT_RETRY = 2         # 退避重试次数


def _is_rate_limit(exc):
    """识别 tushare 的限流报错（中英文混合：频率超限 / 每分钟 / Frequency / limit）。"""
    msg = str(exc)
    return ('频率超限' in msg or '频次' in msg or '每分钟' in msg
            or '分钟' in msg or 'Frequency' in msg or 'limit' in msg.lower())


def _get_db():
    """兼容别名 —— 返回共享的 raw_data.db 连接（**不要 close**）。"""
    return _db.raw()


def _warn_short_cache(table, key_desc, cached_start, cached_end, want_start, want_end):
    if str(cached_start) > str(want_start):
        log.warning(
            "%s 缓存起始 %s 晚于请求起始 %s（%s）：本次返回的是短窗口，"
            "相关指标可能失真", table, cached_start, want_start, key_desc)


class TushareLocalProvider:
    """Tushare 本地缓存层。所有读写都经共享连接，DDL 只执行一次。"""

    def __init__(self, token=None):
        self._pro = ts.pro_api(token or os.environ.get('TUSHARE_TOKEN', ''), timeout=15)

    def _pro_call(self, method, *args, **kwargs):
        """带节流 + 限流退避的 tushare 调用。**仅用于真实 API 调用**（缓存命中不走这里）。"""
        func = getattr(self._pro, method)
        for attempt in range(1 + _RATE_LIMIT_RETRY):
            try:
                result = func(*args, **kwargs)
                time.sleep(_PRO_THROTTLE)
                return result
            except Exception as exc:                # noqa: BLE001 - 仅对限流重试，其余透传
                if attempt < _RATE_LIMIT_RETRY and _is_rate_limit(exc):
                    log.warning('tushare %s 命中限流，%ds 后重试（%d/%d）: %s',
                                method, _RATE_LIMIT_WAIT, attempt + 1, _RATE_LIMIT_RETRY, exc)
                    time.sleep(_RATE_LIMIT_WAIT)
                    continue
                raise

    # ── 日历 ────────────────────────────────────────────────
    def trade_cal(self, exchange='SSE', start_date=None, end_date=None):
        con = _get_db()
        rows = con.execute(
            'SELECT cal_date, is_open FROM raw_cal WHERE cal_date BETWEEN ? AND ?',
            (start_date, end_date)).fetchall()
        # v3.0.0 修复：原实现只判 `len(rows) >= 10` 就返回缓存，**不看区间是否覆盖**。
        # 后果：请求 2026-10 的日历会拿到 2025-01~2026-09 的旧缓存并直接返回，
        # 于是**新月份的交易日永远补不进来**（实测日历曾停在 20260930）。
        if rows and rows[0][0] <= str(start_date) and rows[-1][0] >= str(end_date):
            import pandas as pd
            return pd.DataFrame(rows, columns=['cal_date', 'is_open'])
        df = self._pro_call('trade_cal', exchange=exchange, start_date=start_date, end_date=end_date)
        if df is not None and len(df) > 0:
            with _db.transaction(con):
                for _, r in df.iterrows():
                    con.execute('INSERT OR IGNORE INTO raw_cal VALUES(?,?)',
                                (r['cal_date'], int(r['is_open'])))
        return df

    # ── 标的静态信息 ────────────────────────────────────────
    def stock_basic(self, ts_code=None, fields=None):
        """注：`fields` 仅为兼容旧签名，实际始终返回 raw_basic 的 5 列。"""
        con = _get_db()
        if ts_code:
            row = con.execute('SELECT * FROM raw_basic WHERE ts_code=?', (ts_code,)).fetchone()
            if row:
                import pandas as pd
                return pd.DataFrame([row], columns=['ts_code', 'name', 'market', 'list_date', 'total_share'])
        df = self._pro_call('stock_basic', ts_code=ts_code, fields='ts_code,name,market,list_date,total_share')
        if df is not None and len(df) > 0:
            with _db.transaction(con):
                for _, r in df.iterrows():
                    con.execute('INSERT OR REPLACE INTO raw_basic'
                                '(ts_code,name,market,list_date,total_share) VALUES(?,?,?,?,?)',
                                (r['ts_code'], r['name'], r.get('market', ''), r.get('list_date', ''),
                                 r.get('total_share', 0)))
        return df

    # ── 日线 ────────────────────────────────────────────────
    def daily(self, ts_code=None, start_date=None, end_date=None, fields=None):
        con = _get_db()
        rows = con.execute(
            'SELECT ts_code, trade_date, open, high, low, close, vol, amount FROM raw_daily '
            'WHERE ts_code=? AND trade_date BETWEEN ? AND ? ORDER BY trade_date',
            (ts_code, start_date, end_date)).fetchall()
        if len(rows) >= 3 and rows[-1][1] >= str(end_date):
            if rows[0][1] > str(start_date):
                _warn_short_cache('raw_daily', '%s %s~%s' % (ts_code, start_date, end_date),
                                  rows[0][1], rows[-1][1], start_date, end_date)
            import pandas as pd
            return pd.DataFrame(rows, columns=['ts_code', 'trade_date', 'open', 'high', 'low',
                                               'close', 'vol', 'amount'])
        df = self._pro_call('daily', ts_code=ts_code, start_date=start_date, end_date=end_date)
        if df is not None and len(df) > 0:
            with _db.transaction(con):
                for _, r in df.iterrows():
                    con.execute('INSERT OR IGNORE INTO raw_daily VALUES(?,?,?,?,?,?,?,?)',
                                (r['ts_code'], r['trade_date'], float(r['open']), float(r['high']),
                                 float(r['low']), float(r['close']), float(r['vol']),
                                 float(r.get('amount', 0))))
        return df

    # ── 筹码分布 ────────────────────────────────────────────
    def cyq_chips(self, ts_code=None, trade_date=None):
        con = _get_db()
        rows = con.execute(
            'SELECT price, percent FROM raw_chips WHERE ts_code=? AND trade_date=? ORDER BY price',
            (ts_code, trade_date)).fetchall()
        if len(rows) > 0:
            import pandas as pd
            return pd.DataFrame(rows, columns=['price', 'percent'])
        df = self._pro_call('cyq_chips', ts_code=ts_code, trade_date=trade_date)
        if df is not None and len(df) > 0:
            with _db.transaction(con):
                for _, r in df.iterrows():
                    con.execute('INSERT OR IGNORE INTO raw_chips VALUES(?,?,?,?)',
                                (ts_code, trade_date, float(r['price']), float(r['percent'])))
        return df

    # ── 筹码绩效 ────────────────────────────────────────────
    def cyq_perf(self, ts_code=None, start_date=None, end_date=None):
        con = _get_db()
        rows = con.execute(
            'SELECT ts_code, trade_date, weight_avg, winner_rate FROM raw_perf '
            'WHERE ts_code=? AND trade_date BETWEEN ? AND ? ORDER BY trade_date',
            (ts_code, start_date, end_date)).fetchall()
        if len(rows) >= 3 and rows[-1][1] >= str(end_date):
            if rows[0][1] > str(start_date):
                _warn_short_cache('raw_perf', '%s %s~%s' % (ts_code, start_date, end_date),
                                  rows[0][1], rows[-1][1], start_date, end_date)
            import pandas as pd
            return pd.DataFrame(rows, columns=['ts_code', 'trade_date', 'weight_avg', 'winner_rate'])
        df = self._pro_call('cyq_perf', ts_code=ts_code, start_date=start_date, end_date=end_date)
        if df is not None and len(df) > 0:
            with _db.transaction(con):
                for _, r in df.iterrows():
                    con.execute('INSERT OR IGNORE INTO raw_perf VALUES(?,?,?,?)',
                                (r['ts_code'], r['trade_date'], float(r['weight_avg']),
                                 float(r['winner_rate'])))
        return df

    # ── 换手率（daily_basic）────────────────────────────────
    def daily_basic(self, ts_code=None, start_date=None, end_date=None):
        """换手率缓存层。

        **为什么必须补这个方法**：`raw_turnover` 在此之前**全仓没有任何写入者** ——
        `core._read_turnover()` 会读它（turnover_today / turnover_5d / turnover_chg），
        但没有任何代码写它，于是它只能靠 2026-07 之前的遗留脚本维护，之后永久停更
        （实测停于 20260918，202607 缺 3,149 个(股,日)）。
        "有读者、无写者"的数据表 = 三列静默为空，且**没有任何告警**。
        """
        con = _get_db()
        rows = con.execute(
            'SELECT ts_code, trade_date, turnover_rate FROM raw_turnover '
            'WHERE ts_code=? AND trade_date BETWEEN ? AND ? ORDER BY trade_date',
            (ts_code, start_date, end_date)).fetchall()
        if rows and rows[-1][1] >= str(end_date):
            import pandas as pd
            return pd.DataFrame(rows, columns=['ts_code', 'trade_date', 'turnover_rate'])
        df = self._pro_call('daily_basic', ts_code=ts_code, start_date=start_date, end_date=end_date,
                            fields='ts_code,trade_date,turnover_rate')
        if df is not None and len(df) > 0:
            import pandas as pd
            with _db.transaction(con):
                for _, r in df.iterrows():
                    tr = r.get('turnover_rate')
                    if tr is None or pd.isna(tr):
                        continue
                    con.execute('INSERT OR IGNORE INTO raw_turnover VALUES(?,?,?)',
                                (r['ts_code'], r['trade_date'], float(tr)))
        return df

    # ── 批量下载 ────────────────────────────────────────────
    def download_pool(self, pool_codes, start_date, end_date):
        print('Downloading %d stocks %s~%s...' % (len(pool_codes), start_date, end_date))
        for i, code in enumerate(pool_codes):
            try:
                self.daily(ts_code=code, start_date=start_date, end_date=end_date)
                self.cyq_perf(ts_code=code, start_date=start_date, end_date=end_date)
            except Exception as e:                      # noqa: BLE001 - 单标的失败不阻断整池
                log.warning('daily/perf 下载失败 %s: %s', code, e)
            if (i + 1) % 20 == 0:
                print('  daily+perf: %d/%d' % (i + 1, len(pool_codes)))
            time.sleep(0.3)
        # 日历只需取一次（原先在每只标的的循环里重复调用）
        cal = self.trade_cal(start_date=start_date, end_date=end_date)
        tdays = sorted(cal[cal['is_open'] == 1]['cal_date'].tolist())
        for i, code in enumerate(pool_codes):
            for td in tdays:
                try:
                    con = _get_db()
                    n = con.execute('SELECT 1 FROM raw_chips WHERE ts_code=? AND trade_date=?',
                                    (code, td)).fetchone()
                    if not n:
                        self.cyq_chips(ts_code=code, trade_date=td)
                        time.sleep(0.5)
                except Exception as e:                  # noqa: BLE001 - 单日失败不阻断整池
                    log.warning('chips 下载失败 %s %s: %s', code, td, e)
            if (i + 1) % 10 == 0:
                print('  chips: %d/%d' % (i + 1, len(pool_codes)))

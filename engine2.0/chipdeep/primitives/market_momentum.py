"""Market momentum v1.0.0 — single-SQL local-only pool 5-day avg, zero API dependency"""
import datetime
import logging
import os
import sqlite3
import time
import toml
from collections import defaultdict

from chipdeep.paths import CONFIG_TOML, DATA_DIR

log = logging.getLogger(__name__)

def _market_momentum(target_date=None, max_stocks=None):
    """Compute pool-level 5-day average return from local raw_data.db.
    
    Args:
        target_date: str 'YYYYMMDD', defaults to today. Use for historical dates.
        max_stocks: int, unused (kept for backward compat). Always uses full pool.
    
    Returns:
        (avg_chg_pct, up_count, total_stocks, avg>0) or None on failure.
    """
    if target_date is None and max_stocks is None and hasattr(_market_momentum, '_cache_ts'):
        if time.time() - _market_momentum._cache_ts < 120:
            return _market_momentum._cache_val

    try:
        _cfg = toml.load(CONFIG_TOML)
        _pool_codes = [s[1] for s in _cfg['batch']['stocks']]
        
        if target_date is None:
            target_date = datetime.date.today().strftime('%Y%m%d')
        
        _db = sqlite3.connect(os.path.join(DATA_DIR, 'raw_data.db'))
        
        # Find T-5 from calendar
        _cal_rows = _db.execute(
            'SELECT cal_date FROM raw_cal WHERE is_open=1 AND cal_date <= ? ORDER BY cal_date DESC LIMIT 6',
            (target_date,)
        ).fetchall()
        
        if len(_cal_rows) < 6:
            _db.close()
            return None
        
        _t5_date = _cal_rows[-1][0]
        
        # Single query: get close prices for all pool stocks at T and T-5
        _ph = ','.join(['?'] * len(_pool_codes))
        _rows = _db.execute(
            f'SELECT ts_code, trade_date, close FROM raw_daily WHERE trade_date IN (?,?) AND ts_code IN ({_ph}) ORDER BY ts_code, trade_date',
            [_t5_date, target_date] + _pool_codes
        ).fetchall()
        _db.close()
        
        # Group by stock
        _by_code = defaultdict(dict)
        for _code, _td, _close in _rows:
            _by_code[_code][_td] = _close
        
        # Compute 5-day change for each stock
        _chg_vals = []
        for _code, _prices in _by_code.items():
            if _t5_date in _prices and target_date in _prices and _prices[_t5_date] > 0:
                _chg = (_prices[target_date] / _prices[_t5_date] - 1) * 100
                if abs(_chg) < 50:  # outlier filter
                    _chg_vals.append(_chg)
        
        if len(_chg_vals) < 5:
            return None
        
        _avg = round(sum(_chg_vals) / len(_chg_vals), 2)
        _up = sum(1 for v in _chg_vals if v > 0)
        _res = (_avg, _up, len(_chg_vals), _avg > 0)
        
        if target_date is None and max_stocks is None:
            _market_momentum._cache_ts = time.time()
            _market_momentum._cache_val = _res
        
        return _res
    except Exception as exc:       # 保留"失败即 None"的既有契约，但**不再静默**
        # 这是 P1-4 的入口：调用方 core.analyze 在 regime 缺失时会默认 0.0，
        # 而 regime 是星级判定的第一输入 —— 数据故障会静默改变星级。
        log.warning("regime 计算失败 target_date=%s: %s: %s",
                    target_date, type(exc).__name__, exc)
        return None

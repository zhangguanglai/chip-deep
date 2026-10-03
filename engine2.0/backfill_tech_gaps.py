"""Backfill missing trading days into tech.db

v2.9: 改为复用 db_writer 的单一写入实现（此前与 run_daily.scan_pool 各维护一份
38 列映射，已实际造成不同步）。同时：
  - 去掉硬编码起点 '20260112'，改为按 raw_daily 覆盖度自动判定
  - 分析失败/error 会计数并在输出中可见（不再静默丢弃）

Usage:
    python backfill_tech_gaps.py
"""
import io
import os
import sqlite3
import sys
import toml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

from core import analyze_one                       # noqa: E402
from db_writer import insert_signal                # noqa: E402
from market_momentum import _market_momentum       # noqa: E402

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, 'data')


def backfill():
    tech = sqlite3.connect(os.path.join(DATA, 'tech.db'))
    raw = sqlite3.connect(os.path.join(DATA, 'raw_data.db'))
    cfg = toml.load(os.path.join(BASE, 'config.toml'))
    codes = [s[1] for s in cfg['batch']['stocks']]

    # 只回填"raw_daily 覆盖足够"的交易日（覆盖不足的日子引擎无法分析）
    min_codes = max(1, int(len(codes) * 0.99))
    all_days = [r[0] for r in raw.execute(
        "SELECT trade_date FROM raw_daily GROUP BY trade_date "
        "HAVING COUNT(DISTINCT ts_code)>=? ORDER BY trade_date", (min_codes,)).fetchall()]
    db_days = set(r[0] for r in tech.execute('SELECT DISTINCT T_day FROM predictions').fetchall())
    missing = [d for d in all_days if d not in db_days]
    print('待回填: %d 天 %s' % (len(missing), missing), flush=True)
    if not missing:
        print('无缺口，跳过')
        tech.close()
        raw.close()
        return

    total_ok = total_err = 0
    for td in missing:
        reg = _market_momentum(target_date=td)
        reg_v = reg[0] if reg else 0
        day_ok = day_err = 0
        for code in codes:
            try:
                r = analyze_one(code, 30, d_today_str=td, _market_regime=reg_v)
                if r.get('error'):
                    day_err += 1
                    continue
                if r.get('stars', 0) <= 0:
                    continue
                insert_signal(tech, code, td, r, reg_v, 'tech')
                day_ok += 1
            except Exception:                      # 单只失败不阻断整日
                day_err += 1
        tech.commit()
        total_ok += day_ok
        total_err += day_err
        print('  %s: +%d 信号 | 累计%d%s' % (td, day_ok, total_ok, ('  ⚠ 失败 %d' % day_err) if day_err else ''), flush=True)

    r = tech.execute('SELECT COUNT(*), COUNT(DISTINCT T_day) FROM predictions').fetchone()
    print('完成: %d 条 / %d 天%s' % (r[0], r[1], ('  | 累计失败 %d' % total_err) if total_err else ''), flush=True)
    tech.close()
    raw.close()


if __name__ == '__main__':
    backfill()

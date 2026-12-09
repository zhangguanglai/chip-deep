"""
Core analysis engine. Main dependencies: numpy, provider.

v2.0.0（步2/步3）变更
--------------------
* **导入零副作用**：不再在模块级构造 Tushare 客户端（原 `pro = get_provider()`）。
  无 `TUSHARE_TOKEN` 时导入本模块仍成功，测试因此可离线运行。
* **参数唯一权威**：模块级 `C` 字典（19 个在用 + 3 个死参数）与
  `chip_momentum` 的双默认阈值已合并到 `chipdeep.config.params`。
* **路径唯一权威**：`dirname(__file__)/data` 改为 `chipdeep.paths`（该写法在
  v2.9.2 包化后失效且被 `except` 吞掉，见 P0-2）。
"""
import logging
import os
import sys
from datetime import datetime as _dt

import numpy as np

from chipdeep.config.params import PARAMS as _P, chips_for_pool
from chipdeep.paths import RAW_DB
from chipdeep.primitives.chip_momentum import analyze_chip_momentum
from chipdeep.primitives.models import SignalResult
from chipdeep.storage import db as _db
from chipdeep.version import VERSION

__all__ = ["analyze", "analyze_one", "analyze_quick", "base_stars",
           "auto_detect_today", "verify", "get_struct_direction", "STRUCT_DIRECTION", "VERSION"]

log = logging.getLogger(__name__)


def _get_pro():
    """惰性取 Provider 单例（导入本模块不再构造 Tushare 客户端）。"""
    from chipdeep.storage.provider import get_provider
    return get_provider()


# 波段结构 → 回测方向。唯一权威；新增结构必须同步更新此表与测试。
STRUCT_DIRECTION = {
    '锁仓拉升': 'up',
    '温和上涨': 'up',
    '偏冷收集': 'up',
    '冰点洗盘': 'up',
    '砸盘吸筹': 'up',
    '边拉边出': 'down',
    '恐慌出逃': 'down',
    '方向不明': 'none',
}


def _as_native(obj):
    """numpy 标量 → 原生 Python 类型（递归）。

    为什么需要（v3.0 发现）：`analyze()` 的返回值里有 15 个字段实际是
    `np.float64`、以及若干 `np.bool_`（来自 numpy 比较式，例如 `BLR <= 50`
    被 `and` 短路后原样返回）。后果：
      * `json.dumps` 直接抛 `TypeError: Object of type bool is not JSON serializable`
        —— 黄金基线**根本无法用全字段生成**（这正是它此前只有 18 个字段的原因之一）；
      * 类型契约测试形同虚设（`isinstance(np.float64, float)` 恰为 True，
        而 `np.bool_` 不是 `bool`）。
    统一转成原生类型后，返回值可序列化、类型可断言，且数值**逐位不变**。
    """
    if isinstance(obj, np.generic):
        return obj.item()
    if isinstance(obj, dict):
        return {k: _as_native(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_as_native(v) for v in obj]
    return obj


def auto_detect_today():
    import sqlite3
    from datetime import date as _date
    today_str = _date.today().strftime('%Y%m%d')
    db_path = RAW_DB          # 唯一路径权威（原为 DATA_DIR 拼接）
    
    # Step 1: latest trading day from calendar
    raw = sqlite3.connect(db_path)
    cal = raw.execute("SELECT MAX(cal_date) FROM raw_cal WHERE is_open=1 AND cal_date<=?", (today_str,)).fetchone()
    if not cal or not cal[0]:
        raw.close()
        return today_str
    latest_cal = cal[0]
    
    # Step 2: check local cache
    daily = raw.execute("SELECT COUNT(DISTINCT ts_code) FROM raw_daily WHERE trade_date=?", (latest_cal,)).fetchone()[0]
    chips = raw.execute("SELECT COUNT(DISTINCT ts_code) FROM raw_chips WHERE trade_date=?", (latest_cal,)).fetchone()[0]
    raw.close()
    
    if daily >= 170 and chips >= 100:
        return latest_cal  # cache complete, return immediately
    
    # Step 3: cache incomplete — try quick API download (3s timeout)
    try:
        import tushare as ts
        pro = ts.pro_api(os.environ.get('TUSHARE_TOKEN', ''))
        df = pro.daily(ts_code='600522.SH', start_date=latest_cal, end_date=latest_cal,
                       fields='ts_code,trade_date,open,high,low,close,vol,amount')
        if df is not None and len(df) > 0:
            raw2 = sqlite3.connect(db_path)
            for _, row in df.iterrows():
                raw2.execute('INSERT OR IGNORE INTO raw_daily VALUES(?,?,?,?,?,?,?,?)',
                           (row['ts_code'], row['trade_date'], float(row['open']), float(row['high']),
                            float(row['low']), float(row['close']), float(row['vol']), float(row['amount'])))
            raw2.commit()
            daily2 = raw2.execute("SELECT COUNT(DISTINCT ts_code) FROM raw_daily WHERE trade_date=?", (latest_cal,)).fetchone()[0]
            raw2.close()
            if daily2 >= 170:
                return latest_cal
    except Exception as exc:                  # noqa: BLE001 - 探测失败则回退到本地最新完整日
        log.warning("auto_detect_today 快速探测失败（回退本地最新完整日）: %s: %s",
                    type(exc).__name__, exc)
    
    # Step 4: API unavailable — fall back to last complete date
    raw3 = sqlite3.connect(db_path)
    r = raw3.execute("SELECT MAX(trade_date) FROM raw_daily GROUP BY trade_date HAVING COUNT(DISTINCT ts_code)>=170 ORDER BY trade_date DESC LIMIT 1").fetchone()
    raw3.close()
    return latest_cal if r and r[0] else today_str

# ======== ANALYZE FUNCTION (core logic, returns dict) ========
def base_stars(pool_id, pattern, mr, cgs, wr, wr_delta_3d, cgs_strong=10):
    """星级基础分 —— 池差异化规则（从 analyze() 提取，v2.9）

    提取目的：让策略核心规则**可独立单元测试**（见 tests/test_star_rules.py）。
    规则与提取前逐字等价（由 tests/golden_baseline.json 端到端守住）。

    参数
    ----
    pool_id     : 'tech' | 'medical'
    pattern     : D1_pattern（accumulate / drive_up / wash / distribute / none / swap）
    mr          : 池级市场环境 regime（池均 T-5 收益，<0 为弱势）
    cgs         : 筹码集中度变化率（%）
    wr          : 获利盘比例（0-100）
    wr_delta_3d : 3 日获利盘变化
    cgs_strong  : cgs 强度阈值（仅科技池使用）
    """
    if pool_id == "medical":
        # Medical pool v2.7: 4-tier monotonic (85d/17.7k rec)
        # 4★: 65.8% | 3★: 59.1% | 2★: 53.9% | 1★: 28.7%
        # 注: 医疗池分支**不使用** cgs_strong
        if pattern == 'accumulate' and mr < 0 and wr >= 40 and wr < 80:
            return 4
        if pattern in ('accumulate', 'drive_up', 'wash') and mr < 0 and wr_delta_3d > 0:
            return 3
        if pattern in ('accumulate', 'drive_up', 'wash') and mr < 0:
            return 2
        if pattern in ('accumulate', 'drive_up', 'wash') and mr >= 0:
            return 1
        if pattern == 'distribute':
            return 1
        return 0
    # Tech pool star rating v2.5: pattern + market, cgs only in star (not pattern)
    if pattern == 'drive_up' and mr < 0:
        return 5
    if pattern == 'accumulate' and mr < 0 and cgs >= cgs_strong:
        return 4
    if pattern == 'accumulate' and mr < 0:
        return 3
    if pattern == 'wash' and mr < 0:
        return 2
    # Bull market: same patterns, downgrade one tier
    if pattern == "accumulate" and mr >= 0 and cgs >= cgs_strong:
        return 4  # Bull acc=56.2% => deserve 4★
    if pattern == "drive_up" and mr >= 0:
        return 3
    if pattern == "accumulate" and mr >= 0:
        return 2
    if pattern in ("drive_up", "accumulate", "wash", "distribute"):
        return 1
    return 0

def _load_market_data(ts_code, td, d_today, d_30d, d_today_str, _provider, _preloaded):
    """加载 daily / cyq_perf / stock_basic 并构建查询字典（v2.9 从 analyze() 提取）

    返回
    ----
    (df_daily, close_30d_max, close_map, high_map, vol_map,
     df_perf, perf_map, name, market_type, total_share)
    """
    if _preloaded and 'daily' in _preloaded and ts_code in _preloaded['daily']:
        df_daily = _preloaded['daily'][ts_code]
        df_daily = df_daily[(df_daily['trade_date'] >= d_30d) & (df_daily['trade_date'] <= d_today)].sort_values('trade_date')
    else:
        df_daily = _provider.daily(ts_code=ts_code, start_date=d_30d, end_date=d_today).sort_values('trade_date')
    # v1.0.0: daily data validation
    actual_dates = df_daily['trade_date'].tolist()
    if actual_dates:
        _actual_last = actual_dates[-1]
        if d_today_str is None:
            # Auto mode: keep d_today from auto_detect, don't let spillover change it
            if _actual_last > d_today:
                _actual_last = d_today
        else:
            # Historical mode: refuse if no data for requested date
            if _actual_last < d_today:
                raise ValueError('No daily data for %s, latest available is %s' % (d_today, _actual_last))
    # Filter to requested window (guard against Tushare spillover, v8.3.9)
    df_daily = df_daily[df_daily['trade_date'] <= d_today]
    close_30d_max = df_daily['close'].max()
    close_map = dict(zip(df_daily['trade_date'], df_daily['close']))
    high_map = dict(zip(df_daily['trade_date'], df_daily['high']))
    vol_map = dict(zip(df_daily['trade_date'], df_daily['vol']))

    if _preloaded and 'perf' in _preloaded and ts_code in _preloaded['perf']:
        df_perf = _preloaded['perf'][ts_code]
        df_perf = df_perf[(df_perf['trade_date'] >= d_30d) & (df_perf['trade_date'] <= d_today)].sort_values('trade_date')
    else:
        df_perf = _provider.cyq_perf(ts_code=ts_code, start_date=d_30d, end_date=d_today).sort_values('trade_date')
    perf_map = {}
    for _, r in df_perf.iterrows():
        perf_map[r['trade_date']] = dict(weight_avg=r['weight_avg'], winner_rate=r['winner_rate'])

    if _preloaded and 'basic' in _preloaded and ts_code in _preloaded['basic']:
        df_basic = _preloaded['basic'][ts_code]
    else:
        df_basic = _provider.stock_basic(ts_code=ts_code, fields='ts_code,name,market,list_date,total_share')
    if df_basic is None or len(df_basic) == 0:
        raise ValueError("stock_basic returned empty for %s" % ts_code)
    name = df_basic.iloc[0]['name']
    market_type = df_basic.iloc[0]['market']
    total_share = float(df_basic.iloc[0].get('total_share', 0)) if len(df_basic) > 0 else 0

    return (df_daily, close_30d_max, close_map, high_map, vol_map,
            df_perf, perf_map, name, market_type, total_share)

# 筹码回退时最多尝试的前序交易日数（v2.9）
# 原实现一路枚举到窗口起点（最多 30 个日期），对"数据源本就没有筹码"的日期
# 会产生大量必然失败的 API 调用，是 cyq_chips 频率超限的主要放大器。
_MAX_CHIP_FALLBACK = 3

def _load_chips(ts_code, td, _provider):
    """加载最近 11 个交易日的筹码分布，含「回退到前序交易日」逻辑（v2.9 提取）

    返回 (d_all, chip_dates, chips_data)
    """
    d_all = td[-11:]
    chip_dates = {str(i): d_all[i] for i in range(len(d_all))}
    chip_dates.update({'10d': d_all[0], 'D4': d_all[-6], 'D3': d_all[-5],
                       'D2': d_all[-4], 'D1': d_all[-3], 'TD': d_all[-1]})
    chips_data = {}
    for label, d in chip_dates.items():
        chips_data[label] = _provider.cyq_chips(ts_code=ts_code, trade_date=d)
        if len(chips_data[label]) == 0:
            # Fall back: 回退到最近的**前序交易日**取筹码。
            # 限制回退次数 (v2.9): 原实现会一路枚举到窗口起点（最多 30 个日期）。
            # 对「数据源本就没有该标的筹码」的日期，这些调用永远返回空，
            # 却会真实消耗 Tushare 调用配额 —— 实测是 cyq_chips 频率超限的主要放大器
            # （表现为部分标的反复失败，回填时每天丢 5~10 只）。
            for fallback_d in list(reversed(td[:td.index(d)]))[:_MAX_CHIP_FALLBACK]:
                f = _provider.cyq_chips(ts_code=ts_code, trade_date=fallback_d)
                if len(f) > 0:
                    chips_data[label] = f
                    break
    return d_all, chip_dates, chips_data

def _read_turnover(ts_code, td):
    """读取近 5 / 20 日换手率（v2.9 提取）

    这是 analyze() 中**唯一含数据库 IO 的辅助段**，隔离后 analyze() 只做计算。
    数据不足或读取异常时返回 (0, 0, 0.0) —— 与提取前行为一致（换手率是辅助字段，
    缺失时不阻断主流程）。
    """
    turnover_5d = 0
    turnover_today = 0
    turnover_chg = 0.0
    if len(td) >= 5:
        try:
            trdb = _db.raw()
            _qd = ','.join(['?'] * 5)
            # ORDER BY 显式化：原实现依赖「PK 索引恰好升序」才让 _tr[-1] 等于最近一日，
            # 属隐式契约（查询计划一变即静默取错日期）。
            _tr = [r[0] for r in trdb.execute(
                'SELECT turnover_rate FROM raw_turnover WHERE ts_code=? AND trade_date IN (' + _qd + ') ORDER BY trade_date',
                [ts_code] + td[-5:]).fetchall() if r[0] is not None]
            if len(_tr) >= 3:
                turnover_5d = sum(_tr) / len(_tr)
            if _tr:
                turnover_today = _tr[-1]
            # 5d avg vs 20d avg change
            _qd20 = ','.join(['?'] * 20)
            _tr20 = [r[0] for r in trdb.execute(
                'SELECT turnover_rate FROM raw_turnover WHERE ts_code=? AND trade_date IN (' + _qd20 + ') ORDER BY trade_date',
                [ts_code] + td[-20:]).fetchall() if r[0] is not None]
            if len(_tr20) >= 10 and len(_tr) >= 3:
                _avg20 = sum(_tr20) / len(_tr20)
                if _avg20 > 0:
                    turnover_chg = round((turnover_5d / _avg20 - 1) * 100, 1)
        except Exception as exc:              # noqa: BLE001 - 换手率为辅助字段，缺失不阻断
            # 不再静默：这里正是 paths.py 记载的「turnover 长期为 0 且无人发现」的入口
            log.warning("换手率读取失败 %s: %s: %s", ts_code, type(exc).__name__, exc)
    return turnover_5d, turnover_today, turnover_chg

def analyze(ts_code, trade_days=30, d_today_str=None, _preloaded=None, _market_regime=None, _cgs_strong=10, _pool_id="tech") -> SignalResult:
    import datetime
    if d_today_str:
        _today = d_today_str
    else:
        _today = auto_detect_today()
        d_today_str = _today  # v1.0.0: pin to detected date for historical mode
    # v1.0.0: window-adaptive — use available data, not fixed 30T
    _tc_key = (_today, trade_days)
    if not hasattr(analyze, '_tc_cache'): analyze._tc_cache = {}
    _provider = _get_pro()          # 单例（原为每标的 new 一个 provider）
    if _tc_key in analyze._tc_cache:
        td = analyze._tc_cache[_tc_key]
    else:
        # 日历窗口须足够长（>=30 交易日），否则 d_all[-6] 等索引越界
        _cal_start = '20250101'
        df_cal = _provider.trade_cal(exchange='SSE', start_date=_cal_start, end_date=_today)
        td_all = sorted(df_cal[df_cal['is_open']==1]['cal_date'].tolist())
        # Take last trade_days that fall after the earliest available perf date
        td = td_all[-trade_days:] if len(td_all) >= trade_days else td_all
        analyze._tc_cache[_tc_key] = td
    _actual_window = len(td)
    d_today = td[-1]; d_d1 = td[-2] if len(td)>1 else d_today
    d_d2 = td[-3] if len(td)>2 else d_d1; d_d3 = td[-4] if len(td)>3 else d_d2
    d_d4 = td[-5] if len(td)>4 else d_d3; _actual_d_today = d_today
    d_10d = td[-11] if len(td)>10 else td[0]; d_3d = td[-4] if len(td)>4 else td[0]
    d_30d = td[0]
    
    (df_daily, close_30d_max, close_map, high_map, vol_map,
     df_perf, perf_map, name, market_type, total_share) = _load_market_data(
        ts_code, td, d_today, d_30d, d_today_str, _provider, _preloaded)

    d_all, chip_dates, chips_data = _load_chips(ts_code, td, _provider)
    
    # Bins from today's chips only
    today_chips = chips_data[sorted(chips_data.keys())[-1]]
    if len(today_chips) == 0:
        raise ValueError(f"No chip data available for {ts_code}")
    prices_sorted = np.sort(today_chips['price'].values)
    native_step = float(np.median(np.diff(prices_sorted)))
    step = round(3 * native_step, 2)
    pcts_sorted = today_chips['percent'].values[np.argsort(today_chips['price'].values)]
    cumsum = np.cumsum(pcts_sorted)
    # 防御 (v2.9): 部分标的的筹码 percent 总和可能 < 99（数据不完整），
    # 此时 np.searchsorted 会返回 len(prices_sorted) 导致索引越界
    # （曾报 "index 96 is out of bounds for axis 0 with size 96" 并被静默吞掉）
    _n = len(prices_sorted)
    p1 = prices_sorted[min(int(np.searchsorted(cumsum, 0.5)), _n - 1)]
    p99 = prices_sorted[min(int(np.searchsorted(cumsum, 99.0)), _n - 1)]
    # 防御 (v2.9): 数据异常时 step 可能非有限值、p1 > p99 会让分箱退化为空，
    # 随后 np.argmax(bp_now) 报 "attempt to get argmax of an empty sequence"。
    # 这里抛出**明确原因**，便于诊断为数据问题而非代码问题。
    if not np.isfinite(step) or step <= 0:
        raise ValueError("筹码步长异常 step=%r (ts_code=%s)" % (step, ts_code))
    bins = np.arange(np.floor(p1/step)*step, np.ceil(p99/step)*step+step, step)
    if len(bins) < 2:
        raise ValueError("筹码分箱退化 p1=%r p99=%r step=%r (ts_code=%s)" % (p1, p99, step, ts_code))
    
    bp_map = {}
    for label, df in chips_data.items():
        bp_map[label] = np.histogram(df['price'], bins=bins, weights=df['percent'])[0]
    
    # Defensive access with fallbacks for suspended/missing-data stocks (v1.0.0)
    close_now  = close_map.get(d_today, float(df_daily['close'].iloc[-1]) if len(df_daily) > 0 else 0)
    close_10d  = close_map.get(d_10d, close_now)
    close_30d  = close_map.get(d_30d, close_10d)
    perf_today = perf_map.get(d_today, {})
    perf_10d   = perf_map.get(d_10d, {})
    w_avg_now  = perf_today.get('weight_avg', close_now)
    w_avg_10d  = perf_10d.get('weight_avg', close_10d)
    # 3-day WAC for cgs_short acceleration (P0)
    _perf_keys = sorted(perf_map.keys())
    _perf_idx = -4 if len(_perf_keys) >= 4 else -1
    _perf_key = _perf_keys[_perf_idx] if _perf_idx < 0 else d_today
    _perf_3d = perf_map.get(_perf_key, {})
    w_avg_3d   = _perf_3d.get('weight_avg', w_avg_now) if _perf_3d else w_avg_now
    wr_3d_ago  = _perf_3d.get('winner_rate', 50.0) if _perf_3d else 50.0
    wr_now     = perf_today.get('winner_rate', 50.0)
    wr_delta_3d = wr_now - wr_3d_ago
    bp_keys = sorted([k for k in bp_map.keys() if k.isdigit()], key=lambda x: int(x))
    bp_frames = [bp_map[k] for k in bp_keys]
    bp_now = bp_frames[-1]
    bp_10d = bp_frames[0]
    _prices = [close_map.get(d_all[int(k)], close_now) for k in bp_keys]
    # 池阈值来自唯一权威 chipdeep.config.params
    # （原为内联字典 + chip_momentum 内的双默认值，见 params.py 说明）
    _thresholds = chips_for_pool(_pool_id)
    _d1_new = analyze_chip_momentum(bp_frames, bins, _prices, horizon=10, thresholds=_thresholds)

    D1_dir = _d1_new['direction']
    D1_pattern = _d1_new['pattern']
    D1_label = _d1_new['label']
    D1_intensity = _d1_new['intensity']
    D1_confidence = _d1_new['confidence']
    
    # D1_5d: 6-frame
    if len(bp_frames) >= 6:
        _d1_5d = analyze_chip_momentum(bp_frames[-6:], bins, _prices[-6:], horizon=5, thresholds=_thresholds)
        D1_5d_intensity = _d1_5d["intensity"]
        D1_5d_pattern = _d1_5d['pattern']
        D1_5d_label = _d1_5d['label']
        D1_5d_intensity = _d1_5d['intensity']
        D1_5d_confidence = _d1_5d['confidence']
        D1_5d_dir = _d1_5d['direction']
    else:
        D1_5d_score = 0
        D1_5d_pattern = 'none'
        D1_5d_label = ''
        D1_5d_intensity = 0
        D1_5d_confidence = ''
        D1_5d_dir = '?'
    
    # D1 migration analysis (used by D7/fused_signal)
    chg_all = [bp_now[i] - bp_10d[i] for i in range(len(bins)-1)]
    d10_window = df_daily.iloc[-11:]
    max_price_10d = d10_window['high'].max() if len(d10_window) > 0 else close_now
    valid_inf_bins = [(chg_all[i], i) for i in range(len(chg_all)) if bins[i] <= max_price_10d * 1.02]
    inf = int(sorted(valid_inf_bins, key=lambda x: -x[0])[0][1]) if valid_inf_bins else int(np.argmax(chg_all))
    outf = int(np.argmin(chg_all))
    mig_up = inf > outf
    mig_str = chg_all[inf] + abs(chg_all[outf])
    D1_dir = _d1_new["direction"]
    
    # D2: peak-expansion
    peak_d2 = int(np.argmax(bp_now))
    l2=r2=peak_d2; cp2=bp_now[peak_d2]
    while cp2 < 50:
        lp2=bp_now[l2-1] if l2-1>=0 else -1
        rp2=bp_now[r2+1] if r2+1<len(bp_now) else -1
        if lp2==-1 and rp2==-1: break
        if lp2>=rp2: l2-=1; cp2+=lp2
        else: r2+=1; cp2+=rp2
    ci_w = bins[r2+1]-bins[l2] if r2+1<len(bins) else bins[-1]-bins[l2]
    k_h, k_m = (_P.ci_k_high_low_price,_P.ci_k_mid_low_price) if close_now<20 else (_P.ci_k_high,_P.ci_k_mid)
    D2_score = 1.0 if ci_w<step*k_h else (0.5 if ci_w<step*k_m else 0)
    
    # CI handover detection (v8.3.7): track 6-day CI trajectory
    close_5d_early = close_map.get(d_d4, close_10d)
    price_chg_5d_early = (close_now/close_5d_early-1)*100 if close_5d_early>0 else 0
    ci_traj = []
    for label in sorted(chips_data.keys()):
        bp = bp_map[label]
        pk = int(np.argmax(bp)); l3=pk; r3=pk; cp3=bp[pk]
        while cp3 < 50:
            lp3=bp[l3-1] if l3-1>=0 else -1; rp3=bp[r3+1] if r3+1<len(bp) else -1
            if lp3==-1 and rp3==-1: break
            if lp3>=rp3: l3-=1; cp3+=lp3
            else: r3+=1; cp3+=rp3
        ci_traj.append(bins[r3+1]-bins[l3] if r3+1<len(bins) else bins[-1]-bins[l3])
    # CI handover: expanded 3x+ from minimum, then contracted 30%+ from peak
    ci_max_hist = max(ci_traj[:-1]) if len(ci_traj) > 1 else ci_traj[-1]
    ci_min_hist = min(ci_traj[:-1]) if len(ci_traj) > 1 else ci_traj[-1]
    ci_handover = (ci_max_hist > ci_min_hist * 3 and ci_traj[-1] < ci_max_hist * 0.7 
                   and price_chg_5d_early > 0 and D2_score < 1.0)
    ci_note = ''
    if ci_handover:
        ci_note = f'🔄 新旧换手完成: CI {ci_traj[0]:.0f}→{max(ci_traj):.0f}→{ci_traj[-1]:.0f}元,新峰形成'
        ci_handover_detected = True
    else:
        ci_handover_detected = False
    
    # D3: D1-coordinated
    if mig_up:
        D3_score = 1.0
        D3_label = '偏暖' if wr_now>=60 else ('均衡' if wr_now>=40 else ('偏冷' if wr_now>=20 else '冰点'))
    else:
        if wr_now > 90: D3_score=0; D3_label='高位派发'
        elif wr_now >= 20: D3_score=0.5; D3_label='偏暖但流出' if wr_now>=60 else ('均衡但流出' if wr_now>=40 else '偏冷+流出')
        else: D3_score=0; D3_label='劣质低胜率'
    
    # D4 — D1协同三档评分
    cgs = (w_avg_now/w_avg_10d-1)*100
    cgs_short = (w_avg_now/w_avg_3d-1)*100 if w_avg_3d > 0 else cgs
    cgs_direction = 'rising' if cgs_short > 3 else ('stable' if cgs_short > 1 else 'falling')
    # P0: cgs_price_divergence — cgs>=20 but price falling 2+ days
    _recent5 = [close_map.get(td[-(i+1)], 0) for i in range(5) if len(td) > i]
    cgs_price_divergence = False      # 显式初始化（原用 `'x' in dir()` 反射判断，见 P1-11）
    if _recent5:
        _down_fn = lambda arr: sum(1 for i in range(1, len(arr)) if 0 < arr[i] < arr[i-1])
        _consecutive_down = _down_fn(list(reversed(_recent5)))
        cgs_price_divergence = cgs >= 20 and _consecutive_down >= 2
    
    
    # Fresh 5★ marker: cgs 10-15% = just triggered, highest acc
    fresh_5 = (D1_pattern == 'drive_up' and cgs is not None and cgs >= 10 and cgs < 15)
    # cgs tier annotation (merged from early_signal v2.2)
    _cgs_tier = ''
    if cgs is not None and D1_pattern in ('accumulate','drive_up'):
        if cgs >= 10: _cgs_tier = 'cgs加速'
        elif cgs >= 8: _cgs_tier = 'cgs升温'

    
    # D4 — D1協同三檔評分
    if mig_up:
        if cgs > _P.cgs_steep: D4_score = 0.5
        elif cgs > _P.cgs_moderate: D4_score = 0.25
        else: D4_score = 0.25
    else:
        if cgs > _P.cgs_steep: D4_score = 0
        elif cgs < _P.cgs_crash: D4_score = 0
        elif cgs > 0 and mig_str > _P.d1_migration_mild and wr_now < 20:
            D4_score = 0.5
        else: D4_score = 0.25
    
    os_val = (close_now/w_avg_now-1)*100
    
    os_price = (close_now/close_30d_max-1)*100
    if os_val>_P.os_overheat or (os_price<_P.os_price_crash and os_val>-15): D5_score=0
    elif os_price<_P.os_price_crash: D5_score=0.25
    elif abs(os_val)<=5: D5_score=0.5
    else: D5_score=0.25
    
    # D6
    below_1bin = sum(bp_now[i] for i in range(len(bins)-1) if bins[i+1]<close_now)
    D6_score = 0 if below_1bin<5 else 0.25
    
    # D7: BLR
    low_zone = [i for i in range(len(bins)-1) if bins[i]<close_now*0.85]
    blrc = sum(bp_now[i] for i in low_zone)
    blr0 = sum(bp_10d[i] for i in low_zone)
    BLR = min(100, (blrc/blr0*100)) if blr0>0 else 0
    # BLR weak-signal detection: if <5% of chips in low zone, BLR is based on tail noise
    blr_weak = (blrc < 5)  # low-zone chips too sparse → BLR ratio unreliable
    price_drop_10d = (close_now/close_10d-1)*100
    fast_decline = (BLR <= 50 and price_drop_10d < -12)
    
    # ======== 5-day window for short-term trading ========
    bp_5d = bp_map['D4']  # D4 = 5 trading days ago
    chg_5d = [bp_now[i] - bp_5d[i] for i in range(len(bins)-1)]
    inf_5d = int(np.argmax(chg_5d)); outf_5d = int(np.argmin(chg_5d))
    mig_up_5d = inf_5d > outf_5d
    mig_str_5d = chg_5d[inf_5d] + abs(chg_5d[outf_5d])
    close_5d = close_map.get(d_d4, close_10d)
    price_chg_5d = (close_now/close_5d-1)*100 if close_5d>0 else 0
    # 5d BLR
    blrc_5d = sum(bp_now[i] for i in low_zone)
    blr0_5d = sum(bp_5d[i] for i in low_zone)
    BLR_5d = min(100, (blrc_5d/blr0_5d*100)) if blr0_5d>0 else 0
    # ======== D1_5d: 5-day D1 score (same logic as D1, shorter window) ========
    valid_5d = [(chg_5d[i], i) for i in range(len(chg_5d)) if bins[i] <= max_price_10d * 1.02]
    inf_5d_pv = int(sorted(valid_5d, key=lambda x: -x[0])[0][1]) if valid_5d else int(np.argmax(chg_5d))
    outf_5d_pv = int(np.argmin(chg_5d))
    mig_up_5d_pv = inf_5d_pv > outf_5d_pv
    if mig_up_5d_pv and mig_str_5d > _P.d1_migration_strong: D1_5d_base = 2.0
    elif mig_up_5d_pv and mig_str_5d > _P.d1_migration_mild: D1_5d_base = 0.25
    elif not mig_up_5d_pv and mig_str_5d > _P.d1_down_strength: D1_5d_base = 0.25
    else: D1_5d_base = 0
    if mig_str_5d > 30: D1_5d_conf = 1.0
    elif mig_str_5d > 15: D1_5d_conf = 0.75
    elif mig_str_5d > 5: D1_5d_conf = 0.5
    else: D1_5d_conf = 0.25
    D1_5d = round(D1_5d_base * D1_5d_conf, 2)
    # ======== D1_1d: 1-day D1 score (bp_now vs bp_d1) ========
    bp_d1 = bp_map.get('D1')
    if bp_d1 is not None:
        chg_1d = [bp_now[i] - bp_d1[i] for i in range(len(bins)-1)]
        valid_1d = [(chg_1d[i], i) for i in range(len(chg_1d)) if bins[i] <= max_price_10d * 1.02]
        inf_1d = int(sorted(valid_1d, key=lambda x: -x[0])[0][1]) if valid_1d else int(np.argmax(chg_1d))
        outf_1d = int(np.argmin(chg_1d))
        mig_up_1d = inf_1d > outf_1d
        mig_str_1d = chg_1d[inf_1d] + abs(chg_1d[outf_1d])
        if mig_up_1d and mig_str_1d > _P.d1_migration_strong: D1_1d_base = 2.0
        elif mig_up_1d and mig_str_1d > _P.d1_migration_mild: D1_1d_base = 0.25
        elif not mig_up_1d and mig_str_1d > _P.d1_down_strength: D1_1d_base = 0.25
        else: D1_1d_base = 0
        if mig_str_1d > 30: D1_1d_conf = 1.0
        elif mig_str_1d > 15: D1_1d_conf = 0.75
        elif mig_str_1d > 5: D1_1d_conf = 0.5
        else: D1_1d_conf = 0.25
        D1_1d = round(D1_1d_base * D1_1d_conf, 2)
    else:
        D1_1d = 0.0
    # ======== FIXED-ZONE CHIP DISTRIBUTION ANALYSIS (D7 primary) ========
    # Define 4 fixed price zones based on today's close
    # These zones stay fixed for all historical comparisons — no floating threshold
    zones = {
        '底部区': (0, close_now * 0.85),
        '成本区': (close_now * 0.85, close_now),
        '盈利区': (close_now, close_now * 1.15),
        '高位区': (close_now * 1.15, float('inf')),
    }
    zone_labels = ['底部区','成本区','盈利区','高位区']
    
    # Compute zone percentages for today and 10 days ago
    zone_today = {}
    zone_10d = {}
    for zl, (lo, hi) in zones.items():
        mask = [i for i in range(len(bins)-1) if lo <= bins[i+1] < hi]
        zone_today[zl] = sum(bp_now[i] for i in mask)
        zone_10d[zl]  = sum(bp_10d[i] for i in mask if i < len(bp_10d))
    
    bottom_t = zone_today['底部区']
    profit_t = zone_today['盈利区']
    bottom_10d = zone_10d['底部区']
    profit_10d = zone_10d['盈利区']
    bottom_chg = bottom_t - bottom_10d   # 10日变化
    profit_chg = profit_t - profit_10d   # 10日变化
    
    # D7 scoring based on fixed-zone distribution changes + D1 direction
    D7_override_note = ''
    blr_ref_note = f'BLR={BLR:.0f}%(参考)'
    bottom_pct = bottom_t
    bottom_valid = bottom_pct >= 5  # sufficient bottom chips for meaningful analysis
    
    if not bottom_valid:
        D7_score = 0.25; D7_label = '底部筹码稀疏'
        D7_override_note = f'底部区仅{bottom_pct:.1f}%,不足5%'
    elif mig_up:
        if bottom_chg < -5 and profit_chg > 5:
            D7_score = 0.5;  D7_label = '✅健康换手(获利了结→新资金接盘)'
            D7_override_note = f'底部区{bottom_chg:+.0f}pp,盈利区{profit_chg:+.0f}pp(10日),D1↑向上——健康轮动'
        elif bottom_chg > 0:
            D7_score = 0.5;  D7_label = '✅底仓积累'
            D7_override_note = f'底部区+{bottom_chg:.0f}pp(10日)'
        elif abs(bottom_chg) <= 5:
            D7_score = 0.5;  D7_label = '✅底仓稳定'
            D7_override_note = f'底部区变化{bottom_chg:+.0f}pp(10日)'
        else:
            D7_score = 0.25; D7_label = '⚠️底仓少量流出,方向向上'
            D7_override_note = f'底部区{bottom_chg:+.0f}pp(10日),但D1↑向上'
    else:  # D1↓向下
        if bottom_chg < -5 and profit_chg < -5:
            D7_score = 0.0;  D7_label = '❌全面出逃'
            D7_override_note = f'底部区{bottom_chg:+.0f}pp+盈利区{profit_chg:+.0f}pp,资金全面撤离'
        elif bottom_chg < -5:
            D7_score = 0.0;  D7_label = '❌底仓流失'
            D7_override_note = f'底部区{bottom_chg:+.0f}pp(10日),底仓流出中'
        elif bottom_chg > 5:
            D7_score = 0.25; D7_label = '⚠️逆势吸筹(方向↓但底仓增加)'
            D7_override_note = f'底部区+{bottom_chg:.0f}pp但D1↓向下,矛盾信号'
        else:
            D7_score = 0.25; D7_label = '⚠️底仓稳定但方向向下'
            D7_override_note = f'底部区变化{bottom_chg:+.0f}pp,D1↓向下'
    
    # Price-derived effect detection (supplementary check)
    price_drop_1d = abs((close_now / close_map.get(d_d1, close_10d) - 1) * 100) if d_d1 in close_map else 0
    if price_drop_1d > 5 and bottom_chg < -5 and mig_up:
        # Price drop caused bottom zone shrinkage even though D1 is up
        D7_label = '⚠️底仓减少(价格派生+换手),方向向上'
        D7_override_note += f';当日跌幅{price_drop_1d:.0f}%导致底部区统计收窄,非完全真实出逃'
    
    # D8
    vol_5d = np.mean([vol_map[d] for d in [d_d4,d_d3,d_d2,d_d1,d_today] if d in vol_map])
    vol_20d = np.mean([vol_map[d] for d in td[-20:] if d in vol_map])
    vol_ratio = vol_5d/vol_20d if vol_20d>0 else 1.0
    D8_score = 0.25 if not mig_up else (0.5 if vol_ratio>_P.vol_surge else (0.25 if vol_ratio>_P.vol_normal else 0))
    # Turnover 5-day avg（DB IO 已隔离到 _read_turnover）
    _turnover_5d, _turnover_today, _turnover_chg = _read_turnover(ts_code, td)
    
    # ======== CHIP MIGRATION SPEED ========
    peak_now_idx = int(np.argmax(bp_now)); peak_10d_idx = int(np.argmax(bp_10d))
    peak_now_price = bins[peak_now_idx] + step/2
    peak_10d_price = bins[peak_10d_idx] + step/2
    mig_speed = (peak_now_price - peak_10d_price) / 10  # price/day
    mig_pct = (peak_now_price/peak_10d_price - 1) * 100 if peak_10d_price > 0 else 0
    if mig_speed > 0.3: mig_label = '快速拉升↑↑'
    elif mig_speed > 0.1: mig_label = '温和上移↑'
    elif mig_speed < -0.3: mig_label = '快速下移↓↓'
    elif mig_speed < -0.1: mig_label = '温和下移↓'
    else: mig_label = '横盘稳定→'
    
    # v1.0.0: pool-level market regime (T-5 avg across all pool stocks)
    if _market_regime is not None:
        _mr = _market_regime
    else:
        try:
            from chipdeep.primitives.market_momentum import _market_momentum
            _mr_date = d_today_str or _actual_d_today
            _mm = _market_momentum(target_date=_mr_date)
            _mr = _mm[0] if _mm and _mm[3] is not None else 0.0
        except Exception:
            _mr = 0.0
    
    # synergy removed: deprecated — no data support, display-only text'
    

    
    # Star rating: pool-specific logic（规则实现见模块级 base_stars()）
    base_star = base_stars(_pool_id, D1_pattern, _mr, cgs, wr_now, wr_delta_3d, _cgs_strong)

    # ======== 波段结构 (10日窗口) ========
    # ======== 波段结构 (10日窗口) ========
    price_trend_10d='上涨' if close_now>close_10d else '下跌'
    # 30日涨幅条件已从结构类型中剥离(移入延伸风险修正层)
    if price_trend_10d=='上涨' and mig_up:
        if wr_now>=_P.wr_warm:
            struct='锁仓拉升'
        elif wr_now>=_P.wr_balanced:
            struct='温和上涨'
        elif wr_now>=_P.wr_cold:
            struct='偏冷收集'
        else:
            struct='冰点洗盘'
    elif price_trend_10d=='下跌' and mig_up and wr_now<_P.wr_balanced:
        struct='砸盘吸筹'
    elif price_trend_10d=='上涨' and not mig_up:
        struct='边拉边出'
    elif price_trend_10d=='下跌' and not mig_up:
        struct='恐慌出逃'
    else:
        struct='方向不明'
    price_trend_30d='上涨' if close_now>close_30d else '下跌'
    # 10d vs 30d trend check (cap removed per PRD)
    # v8.3.8: 边拉边出假阳性修正 -- D1>=1.5时实为过渡到锁仓拉升
    if struct=='边拉边出' and D1_intensity >= 3:
        struct = '锁仓拉升'

    final_stars = base_star
    # P0: wr_delta_3d trend penalty
    if wr_delta_3d < -50 and final_stars >= 3 and _mr < 0:
        final_stars = max(final_stars - 1, 1)  # severe wr collapse (acc 50% vs baseline 57%)
    # P2 v2.8: system risk day circuit breaker
    # regime < -2% → 5★ unreliable (acc 55.8% vs 61.6%), downgrade 5★→4★
    _crash_day = False
    if _mr is not None and _mr < -2.0:
        _crash_day = True
        if final_stars >= 5:
            final_stars = 4

    # v2.4: cgs overheating downgrade
    # Overheat: cgs>40% AND w_wide>1.3 = true reversal risk
    overheat_downgraded = False
    _ww_d1 = _d1_new.get('w_wide', 0) if isinstance(_d1_new, dict) else 0
    if final_stars >= 5 and cgs >= 40:
        final_stars = 4
        overheat_downgraded = True
    elif final_stars >= 4 and cgs >= 40:
        final_stars = 3
        overheat_downgraded = True
    # ======== V-BOTTOM REVERSAL DETECTION (v8.3.7) ========
    V_detected = False
    if struct in ('恐慌出逃', '边拉边出'):
        # ❶ 价峰背离: price > peak_now * (1+V%)
        price_divergence = (close_now / peak_now_price - 1) * 100
        # ❷ 站上5日均线
        ma5_dates = td[-5:]  # last 5 trading days
        ma5_vals = [close_map[d] for d in ma5_dates if d in close_map]
        ma5 = sum(ma5_vals) / len(ma5_vals) if ma5_vals else close_now
        # ❸ 5日D1向上+强度
        # ❸ 5日资金活跃: 价涨+强流动(方向可向上或向下——V底早期旧峰主导导致mig_down是正常特征)
        price_5d_up = price_chg_5d > 3  # 5日价涨>3%
        mig_5d_active = mig_str_5d >= _P.v_mig_str_5d  # 强流动(不论方向)
        # ❹ 量能放大: vol_ratio >= V threshold AND vol_today > vol_yesterday
        vol_yesterday = vol_map.get(d_d1, 0)
        vol_today = vol_map.get(d_today, 0)
        vol_expanding = vol_today > vol_yesterday
        vol_surge_ok = vol_ratio >= _P.v_vol_ratio
        # All four conditions
        if price_divergence > _P.v_divergence_pct and close_now > ma5 and price_5d_up and mig_5d_active and vol_surge_ok and vol_expanding:
            struct = '砸盘吸筹'
            D1_intensity = max(D1_intensity, 1)  # 保底温和向上
            V_detected = True
    # Stars already computed (pattern-based), V_detected is display only
    # Stars already computed by pattern-based logic above
    # No need for D2-D8 calculations (deprecated in v1.0.0)
    p5 = '上涨' if price_chg_5d > 0 else '下跌'
    if mig_up_5d:
        struct_short='短线强势↑↑' if wr_now>=60 else '短线反弹↑'; cap_short=5 if wr_now>=60 else 4
    elif p5=='上涨' and not mig_up_5d:
        struct_short='短线诱多⚠️'; cap_short=2
    elif p5=='下跌' and mig_up_5d:
        if wr_now<_P.wr_cold:
            struct_short='短线抄底🌱'; cap_short=4
        else:
            struct_short='短线分歧⇅'; cap_short=3
    elif p5=='下跌' and not mig_up_5d:
        if wr_now>=_P.wr_cold:
            struct_short='短线走弱↓'; cap_short=2
        else:
            struct_short='短线恐慌❄️'; cap_short=1
    elif mig_up_5d is None:
        struct_short='短线无方向→'; cap_short=3
    else:
        struct_short='短线不明'; cap_short=3
    # ======== 结构预警 (v8.3.7 双窗口) ========
    struct_warning = ""
    if mig_up_5d and price_chg_5d > 3 and final_stars <= 3 and struct not in ("锁仓拉升","温和上涨"):
        struct_warning = f"🟡 结构预警: 5日D1转多+价涨{price_chg_5d:.0f}%,轻仓试探,等10日确认"
    elif mig_up_5d and price_chg_5d > 3 and final_stars >= 4 and struct in ("锁仓拉升","温和上涨"):
        struct_warning = "🟢 预警确认共振: 5日+10日结构双多"

    # ======== 5-day window ========
    bp_5d_local = bp_map['D4']
    chg_5d_local = [bp_now[i] - bp_5d_local[i] for i in range(len(bins)-1)]
    inf_5d_local = int(np.argmax(chg_5d_local)); outf_5d_local = int(np.argmin(chg_5d_local))
    mig_up_5d = inf_5d_local > outf_5d_local
    mig_str_5d = chg_5d_local[inf_5d_local] + abs(chg_5d_local[outf_5d_local])
    close_5d_local = close_map.get(d_d4, close_10d)
    price_chg_5d = (close_now/close_5d_local-1)*100 if close_5d_local>0 else 0
    blrc_5d_local = sum(bp_now[i] for i in low_zone)
    blr0_5d_local = sum(bp_5d_local[i] for i in low_zone)
    BLR_5d = min(100, (blrc_5d_local/blr0_5d_local*100)) if blr0_5d_local>0 else 0
    blr_weak_5d = (blrc_5d_local < 5)
    
    # ======== MAIN FORCE CONFIDENCE ========
    # 1. Flow concentration (HHI of chg_all)
    gross = sum(abs(c) for c in chg_all)
    hhi = sum((c/gross)**2 for c in chg_all) if gross > 0 else 0
    
    # 2. BLR-D1 divergence (use price_drop as proxy for bottom chip erosion)
    blr_decline = -price_drop_10d * 3  # price drop correlates with low-zone chip movement
    
    # 3. Price-volume structure
    close_vals = [close_map[d] for d in td[-10:] if d in close_map]
    vol_vals = [vol_map[d] for d in td[-10:] if d in vol_map]
    up_vols = [vol_vals[i] for i in range(1, len(close_vals)) if close_vals[i] > close_vals[i-1]]
    down_vols = [vol_vals[i] for i in range(1, len(close_vals)) if close_vals[i] < close_vals[i-1]]
    pv_ratio = np.mean(up_vols)/np.mean(down_vols) if up_vols and down_vols else 1.0
    
    # 4. Turnover rate — use pct_chg+vol as simplified flow-scale indicator
    # total_share not always available from stock_basic, use daily_basic instead
    # v8.3.8 opt: skip daily_basic API (auxiliary mf_confidence only)
    avg_turn = 5.0  # default assumption
    
    # Confidence scoring
    mf_score = 0.50  # prior
    evidence = []
    
    # Dimension 1: Flow scale vs natural turnover  
    natural_flow = avg_turn * 10
    if mig_str > natural_flow * 2: mf_score += 0.12; evidence.append(f'mig_str{mig_str:.0f}%>自然换手2x({natural_flow:.0f}%)')
    elif mig_str > natural_flow: mf_score += 0.05
    elif mig_str < natural_flow * 0.5: mf_score -= 0.10; evidence.append(f'mig_str{mig_str:.0f}%<0.5x自然换手')
    
    # Dimension 2: Concentration
    if hhi > 0.25: mf_score += 0.15; evidence.append(f'HHI={hhi:.2f}高度集中')
    elif hhi > 0.15: mf_score += 0.08; evidence.append(f'HHI={hhi:.2f}中等集中')
    elif hhi < 0.08: mf_score -= 0.10; evidence.append(f'HHI={hhi:.2f}分散')
    
    # Dimension 3: BLR divergence
    if mig_up and blr_decline > 20: mf_score += 0.15; evidence.append(f'BLR背离{blr_decline:.0f}pp(拉升+出逃)')
    elif mig_up and blr_decline > 10: mf_score += 0.08
    elif not mig_up and blr_decline < -10: mf_score += 0.08; evidence.append('跌势中底仓累积')
    
    # Dimension 4: Price-volume
    if pv_ratio > 1.5: mf_score += 0.08; evidence.append(f'价量健康({pv_ratio:.1f}x)')
    elif pv_ratio < 0.7: mf_score -= 0.12; evidence.append(f'价量背离({pv_ratio:.1f}x)')
    
    mf_score = max(0.05, min(0.95, mf_score))
    mf_level = '显著' if mf_score > 0.70 else ('偏高' if mf_score > 0.55 else ('中等' if mf_score > 0.40 else '偏低'))
    
    # Boost tag: 3D quality enhancement (v2.4)
    boost_tag = None
    _t5d = _turnover_5d
    _is_bear = _mr is not None and _mr < 0
    _is_bull = _mr is not None and _mr >= 0
    _cgs_val = cgs if cgs is not None else 0
    if fresh_5 and _is_bear and _t5d > 5:
        boost_tag = 'STRONG'
    elif final_stars == 3 and _is_bull and _t5d > 0 and _t5d <= 2:
        boost_tag = 'SHUNSHI'
    

    _peak_fracture = False
    _peak_fracture_pct = 0.0
    _price_gap = (close_now / peak_now_price - 1) * 100 if peak_now_price > 0 else 0
    # Peak fracture: compare today vs yesterday peak from raw_data.db
    try:
        _rdb = _db.raw()   # 唯一路径权威；原为 dirname(__file__)/data，包化后指向不存在目录
        _prev_date = _rdb.execute("SELECT cal_date FROM raw_cal WHERE is_open=1 AND cal_date<? ORDER BY cal_date DESC LIMIT 1", (d_today,)).fetchone()
        if _prev_date:
            _prev_pk = _rdb.execute("SELECT price, percent FROM raw_chips WHERE ts_code=? AND trade_date=?", (ts_code, _prev_date[0])).fetchall()
            if len(_prev_pk) > 0:
                _np = __import__("numpy")
                _pp = _np.array([r[0] for r in _prev_pk])
                _ppc = _np.array([r[1] for r in _prev_pk])
                _prev_peak = _pp[_ppc.argmax()]
                if _prev_peak > 0 and close_now < _prev_peak:
                    _drop = (close_now / _prev_peak - 1) * 100
                    if _drop < -5:
                        _peak_fracture = True
                        _peak_fracture_pct = round(_drop, 1)
    except Exception as exc:              # noqa: BLE001 - 诊断字段，失败不影响主流程
        # 原为静默 pass：包化重构后该路径全部失败却无人发现（P0-2）
        log.warning("peak_fracture 计算失败 %s: %s: %s", ts_code, type(exc).__name__, exc)
    # 统一筹码背离：取 peak_fracture 与 price-gap 中**更深**的负值（无背离则 0）。
    # 注（v3.0.0）：该计算**必须在 try 之后** —— 原实现放在 try 之前，于是永远读到
    # 初始值 `_peak_fracture_pct = 0.0`，这一维度实际是死代码（对抗性复核发现）。
    # 同时删除死变量 `_wr_alarm`（算完从未使用），并把注释改成与代码一致的 min 语义。
    chip_divergence = (round(min(_peak_fracture_pct, _price_gap), 1)
                       if (_peak_fracture_pct < 0 or _price_gap < 0) else 0.0)
    # os-based signal enhancement (v2.5)
    _os_tag = ""
    if final_stars == 4 and os_val < -5:
        _os_tag = "成本支撑"
    elif final_stars == 5 and os_val > 15:
        _os_tag = "追高风险"
    # wr_delta surge detection (v2.7): flag sharp reversal
    _wr_surge = ""
    if wr_delta_3d >= 30:
        _wr_surge = "wr急升+{:.0f}pp 短期反转".format(wr_delta_3d)
    # cgs peak warning (v2.7): cgs>=30% + 3d acceleration negative
    _cgs_peak = ""
    if final_stars >= 5 and cgs is not None and cgs >= 30 and cgs_short is not None and cgs_short < 0:
        _cgs_peak = "cgs见顶⚠️"  # n=11 acc=45.5% vs baseline 58.8%

    return _as_native({
        'window_days': _actual_window,  # v1.0.0
        'data_date': d_today_str,
        'ts_code': ts_code, 'name': name, 'price': round(close_now,2),
        'wr': round(wr_now), 'blr': round(BLR), 'mig_str': round(mig_str,1),
        'D1': D1_intensity, 'D1_dir': D1_dir, 'D2': D2_score, 'D3': D3_score, 
        'D3_label': D3_label,
        'D7': D7_score, 'D7_label': D7_label, 'D7_override_note': D7_override_note,
        'stars': final_stars, 'stars_str': '⭐'*final_stars, 'boost_tag': boost_tag,
        'struct': struct, 'struct_short': struct_short, 'cap_short': cap_short, 'fast_decline': fast_decline, 'BLR': round(BLR),
        'mig_up': mig_up, 'cgs': round(cgs,1), 'os': round(os_val,1),
        'vol_ratio': round(vol_ratio,2), 'turnover_5d': round(_turnover_5d, 1), 'turnover_today': round(_turnover_today, 2), 'turnover_chg': _turnover_chg, '_volumes': [round(vol_map.get(d,0),0) for d in td[-6:]], 'ci_w': round(ci_w,1),
        'wr_now': round(wr_now), 'blr_weak': blr_weak, 'blrc': round(blrc, 1),
        'mf_confidence': round(mf_score, 2), 'mf_level': mf_level,
        'mf_hhi': round(hhi, 2), 'mf_blr_div': round(blr_decline, 1),
        'mf_pv_ratio': round(pv_ratio, 2), 'mf_evidence': evidence,
        'mig_str_5d': round(mig_str_5d,1), 'mig_up_5d': mig_up_5d,
        'D1_5d': D1_5d_intensity, 'D1_5d_pattern': D1_5d_pattern, 'D1_5d_label': D1_5d_label, 'D1_5d_intensity': D1_5d_intensity, 'D1_5d_confidence': D1_5d_confidence, 'D1_5d_dir': D1_5d_dir, 'D1_1d': D1_1d,
        'BLR_5d': round(BLR_5d),
        'peak_now_price': round(peak_now_price,1), 'peak_10d_price': round(peak_10d_price,1),
        'mig_speed': round(mig_speed,2), 'mig_label': mig_label, '_d_today': _actual_d_today, 'V_detected': V_detected, 'ci_note': ci_note, 'ci_handover': ci_handover_detected, 'struct_warning': struct_warning, # v1.0.0: market_regime = pool T-5 avg (NOT individual stock chg)
        'price_chg_5d': round(price_chg_5d, 2),  # individual, for reference only
        'D1_pattern': D1_pattern, 'D1_label': D1_label,
        'D1_intensity': D1_intensity, 'D1_confidence': D1_confidence,
        'd1_p_slope': _d1_new.get('p_slope', 0) or 0, 'd1_w_wide': _d1_new.get('w_wide', 0) or 0, 'd1_cgs_chip': _d1_new.get('cgs_chip', 0) or 0,
        'weight_avg': round(w_avg_now, 2), 'recent_high': round(max(high_map.values()), 2), '_peak_fracture': _peak_fracture, '_peak_fracture_pct': _peak_fracture_pct, 'chip_divergence': chip_divergence, 'cgs_short': round(cgs_short,1), 'cgs_direction': cgs_direction, 'cgs_price_divergence': cgs_price_divergence, 'cgs_tier': _cgs_tier, 'fresh_5': (final_stars==5 and cgs is not None and cgs>=10 and cgs<15), 'crash_day': _crash_day, 'os_tag': _os_tag, 'wr_surge': _wr_surge, 'cgs_peak': _cgs_peak, '_pool_id': _pool_id, 'wr_delta_3d': round(wr_delta_3d,1), 'regime_5d': round(_mr, 2) if _mr is not None else round(price_chg_5d, 2),

    })

def analyze_quick(ts_code):
    '''Quick analysis for batch use — returns dict with scores only, no dashboard'''
    return analyze(ts_code)

# ======== VERIFY: Anchor verification ========
def verify():
    '''校准锚点验证：确认评分系统内部一致性。
    注：锚点在固定的历史时间点定义，随市场演变可能过期。
    verify 检查的是合理性范围，非精确匹配。'''
    r1 = analyze('000960.SZ', 30)  # 锡业股份 — 曾锁仓拉升
    r2 = analyze('601288.SH', 30)  # 农业银行(横盘)
    ok1 = r1['stars'] >= 3  # 当前偏冷收集阶段，>=3星合理
    ok2 = r2['stars'] <= 2  # 横盘恐慌，<=2星
    ok1_mark = '✅' if ok1 else '❌'
    ok2_mark = '✅' if ok2 else '❌'
    all_mark = '✅ 通过' if ok1 and ok2 else '❌ 失败'
    print(f'锡业股份: {r1["stars_str"]} ({r1["struct"]}) {ok1_mark} (当前偏冷收集，>=3星合理)')
    print(f'农业银行: {r2["stars_str"]} ({r2["struct"]}) {ok2_mark} (预期<=2星)')
    print(f'锚点验证: {all_mark}')
    return ok1 and ok2

def get_struct_direction(struct, stars=None):
    """Get backtest direction from struct name, with quality awareness.
    - stars<=3 + up-struct: returns 'none' (weak signal, don't count as directional)
    - Otherwise: returns struct's natural direction
    """
    base = STRUCT_DIRECTION.get(struct, 'none')
    if base == 'up' and stars is not None and stars <= 3:
        return 'none'
    return base


def analyze_one(ts_code_input, trade_days=30, d_today_str=None, _preloaded=None, _market_regime=None, _cgs_strong=10, _pool_id="tech") -> SignalResult:
    """Wrapper around analyze() for CLI and batch use. Returns full dict with fused signal."""
    ts_code = ts_code_input
    if '.SH' not in ts_code and '.SZ' not in ts_code and '.BJ' not in ts_code:
        if ts_code.startswith('6'): ts_code += '.SH'
        elif ts_code.startswith(('0','3')): ts_code += '.SZ'
        elif ts_code.startswith('8'): ts_code += '.BJ'
    # TASK-0009：异常 payload 额外带 error_type / stage，供 run summary 逐条归因。
    # 除新增这两个诊断键外，计算与返回值保持不变；stage 仅用于区分
    # "analyze() 本身失败" 与 "analyze() 已返回、后处理阶段失败"。
    stage = "analyze"
    try:
        r = analyze(ts_code, trade_days, d_today_str, _preloaded, _market_regime, _cgs_strong, _pool_id)
        stage = "postprocess"
        if isinstance(r, dict):
            r["data_date"] = r.get("data_date", _dt.now().strftime("%Y%m%d"))
            r['data_date'] = r.get("data_date", _dt.now().strftime("%Y%m%d"))
            # v8.3.8 guard: warn if historical date was requested but not used
            if d_today_str and r.get('_d_today', '') and r['_d_today'] != d_today_str:
                import sys
                print(f'WARNING: analyze_one asked for {d_today_str} but analyze used {r["_d_today"]}', file=sys.stderr)
            r['engine_version'] = VERSION
            # Fused signal
            try:
                stars,struct,s5,d1 = r['stars'],r['struct'],r.get('struct_short','?'),r.get('D1',0)
                SD={'短线强势↑↑':'up','短线反弹↑':'up','短线抄底🌱':'up','短线诱多⚠️':'down','短线走弱↓':'down','短线恐慌❄️':'down','短线分歧⇅':'none'}
                # Structural bull = 三层方向一致 (v8.3.9, 结构无关)
                _sb=d1>=1.5 and r.get('D1_intensity',0)>=3 and r.get('wr',0)>=40
                def _fs(s,t,x,d):
                    if t=='冰点洗盘': return ('🟡 波段看多','冰点洗盘 N=89 acc=67% ret=+10%,建议持有')
                    brs=s<=2 and t in ('恐慌出逃','边拉边出')
                    sd=SD.get(x,'none');bs=sd=='up' and d>=3 and x in ('短线强势↑↑','短线抄底🌱','短线反弹↑')
                    br=x in ('短线分歧⇅','短线诱多⚠️','短线恐慌❄️') or (sd=='down' and d<1)
                    if _sb and bs: return ('🟢 强共振','三层看多+短线看多,可积极参与')
                    if _sb: return ('🟡 波段看多','三层方向一致,持有/轻仓')
                    if brs: return ('🔴 全信号看空','波段看空,回避')
                    return ('⚪ 观望','方向不明,等待信号')
                fs,fn = _fs(stars,struct,s5,d1)
                vol_sig = '放量' if r.get('vol_ratio',0)>1.5 else ('正常' if r.get('vol_ratio',0)>0.85 else '缩量')
                d1d_sig = '反转↑' if d1>=3 else ('偏多' if d1>=1 else ('偏空' if d1==0 else '向下'))
                r['fused_signal']=fs; r['fused_note']=fn
                r['short_aux']={'vol_ratio':round(r.get('vol_ratio',0),2),'vol_signal':vol_sig,'struct_5d':s5,'d1_1d':d1,'d1_1d_signal':d1d_sig}
            except Exception as exc:      # noqa: BLE001 - 融合标签为附加信息，不影响主返回值
                log.warning("fused_signal 计算失败 %s: %s: %s", ts_code_input,
                            type(exc).__name__, exc)
            # grade removed: deprecated
            return r
    except Exception as e:
        log.error("analyze_one 失败 %s: %s: %s", ts_code_input, type(e).__name__, e)
        return {"ts_code": ts_code_input, "error": str(e), "stars": 0,
                "error_type": type(e).__name__, "stage": stage}


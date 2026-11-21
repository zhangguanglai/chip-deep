"""
Intraday analysis module: T-1 chips + today OHLCV overlay.
Depends on: core (for analyze function)
"""
import tushare as ts, os, datetime, time
import numpy as np
from chipdeep.engine.core import analyze, analyze_one, VERSION, pro

def _sina_realtime(ts_code):
    """Fetch real-time OHLCV from Sina Finance when Tushare data is unavailable (intraday).
    Returns dict with close, high, low, open, volume, amount, chg_pct or None on failure.
    """
    try:
        import requests as _req
        # Map ts_code to sina format
        _sina_code = ('sh' if '.SH' in ts_code else 'sz' if '.SZ' in ts_code else 'bj' if '.BJ' in ts_code else '') + ts_code.split('.')[0]
        _url = f'https://hq.sinajs.cn/list={_sina_code}'
        _headers = {'Referer':'https://finance.sina.com.cn','User-Agent':'Mozilla/5.0'}
        _resp = _req.get(_url, headers=_headers, timeout=8)
        _resp.encoding = 'gbk'
        _line = _resp.text.strip()
        if '\"' not in _line: return None
        _data = _line.split('\"')[1].split(',')
        if len(_data) < 10: return None
        _prev_close = float(_data[2]) if _data[2] else 0
        _price = float(_data[3]) if _data[3] else 0
        if _prev_close <= 0 or _price <= 0: return None
        return {
            'close': _price,
            'open': float(_data[1]) if _data[1] else 0,
            'high': float(_data[4]) if _data[4] else 0,
            'low': float(_data[5]) if _data[5] else 0,
            'volume': int(_data[8]) if _data[8] else 0,
            'amount': float(_data[9]) if _data[9] else 0,
            'chg_pct': round((_price/_prev_close-1)*100, 2),
            'prev_close': _prev_close,
        }
    except Exception:  # noqa: BLE001 - 新浪实时行情不可用时降级为 None，调用方回退到日线
        return None

def analyze_intraday(ts_code_input, trade_days=30):
    """盘中分析: 检测今日筹码是否就绪，未就绪则用T-1推演。
    返回 dict with mode='full'|'estimated', chip_quality, alerts.
    """
    ts_code = ts_code_input
    if '.SH' not in ts_code and '.SZ' not in ts_code and '.BJ' not in ts_code:
        if ts_code.startswith('6'): ts_code += '.SH'
        elif ts_code.startswith(('0','3')): ts_code += '.SZ'
        elif ts_code.startswith('8'): ts_code += '.BJ'
    
    import datetime as _dt2
    _today = _dt2.date.today().strftime('%Y%m%d')
    
    # Check if today's cyq_chips is available
    try:
        today_chips = pro.cyq_chips(ts_code=ts_code, trade_date=_today)
        chips_ready = len(today_chips) > 0
    except Exception:
        chips_ready = False
    
    if chips_ready:
        r = analyze_one(ts_code, trade_days)
        r['mode'] = 'full'; r['chip_estimated'] = False
        return r
    
    # === Estimated mode: T-1 analysis + today realtime overlay ===
    df_cal = pro.trade_cal(exchange='SSE', start_date='20260401', end_date=_today)
    td_all = sorted(df_cal[df_cal['is_open']==1]['cal_date'].tolist())
    td = td_all[-trade_days:]
    d_yesterday = td[-2] if len(td) > 1 else td[-1]
    
    # Run T-1 analysis
    import datetime as _dm
    orig_date = _dm.date
    y,m,d = int(d_yesterday[:4]), int(d_yesterday[4:6]), int(d_yesterday[6:8])
    class FD(orig_date):
        @classmethod
        def today(cls): return cls(y,m,d)
    _dm.date = FD
    try:
        r_t1 = analyze(ts_code, trade_days)
    finally:
        _dm.date = orig_date
    
    # Today realtime OHLCV (Tushare preferred, Sina fallback for intraday)
    df_today = pro.daily(ts_code=ts_code, start_date=_today, end_date=_today)
    _use_sina = False
    if len(df_today) == 0:
        # Tushare unavailable — try Sina Finance real-time API
        _sina = _sina_realtime(ts_code)
        if _sina:
            close_today = _sina['close']
            high_today = _sina['high']
            low_today = _sina['low']
            vol_today = _sina['volume']
            _use_sina = True
            _sina_chg = _sina['chg_pct']
            _sina_open = _sina['open']
        else:
            r_t1['ts_code'] = ts_code; r_t1['mode'] = 'estimated'
            r_t1['chip_estimated'] = True; r_t1['chip_quality'] = '今日数据未就绪'
            r_t1['data_date'] = d_yesterday; r_t1['engine_version'] = VERSION
            r_t1['alerts'] = ['⚠️ 今日行情数据尚未就绪,分析基于T-1(' + d_yesterday + ')']
            return r_t1
    else:
        close_today = float(df_today.iloc[0]['close'])
        high_today = float(df_today.iloc[0]['high'])
        low_today = float(df_today.iloc[0]['low'])
        vol_today = float(df_today.iloc[0]['vol'])
    
    # Turnover
    turnover = 5.0
    try:
        dfb = pro.daily_basic(ts_code=ts_code, start_date=_today, end_date=_today,
                              fields='ts_code,trade_date,turnover_rate')
        if len(dfb) > 0: turnover = float(dfb.iloc[0]['turnover_rate'])
    except Exception: pass  # noqa: BLE001 - 盘中可选字段（换手率/筹码/资金流）缺失则用默认值
    
    # cyq_perf
    wr_today = r_t1.get('wr', 50); w_avg_today = close_today
    try:
        dfp = pro.cyq_perf(ts_code=ts_code, start_date=_today, end_date=_today)
        if len(dfp) > 0:
            wr_today = float(dfp.iloc[0]['winner_rate'])
            w_avg_today = float(dfp.iloc[0]['weight_avg'])
    except Exception: pass  # noqa: BLE001 - 盘中可选字段（换手率/筹码/资金流）缺失则用默认值
    
    # Moneyflow
    mf_net = 0.0
    try:
        df_mf = pro.moneyflow(ts_code=ts_code, start_date=_today, end_date=_today)
        if len(df_mf) > 0:
            r0 = df_mf.iloc[0]
            mf_net = (float(r0.get('buy_elg_amount',0)) + float(r0.get('buy_lg_amount',0))
                      - float(r0.get('sell_elg_amount',0)) - float(r0.get('sell_lg_amount',0)))
            mf_net /= 10000
    except Exception: pass  # noqa: BLE001 - 盘中可选字段（换手率/筹码/资金流）缺失则用默认值
    
    # Build result
    r = dict(r_t1)
    r['ts_code'] = ts_code; r['mode'] = 'estimated'; r['chip_estimated'] = True
    if _use_sina:
        r['data_source'] = 'sina_realtime'
        r['sina_chg_pct'] = _sina_chg
        r['sina_open'] = _sina_open
    r['price'] = close_today; r['price_prev'] = r_t1.get('price', close_today)
    r['wr'] = wr_today; r['wr_now'] = wr_today
    r['mf_net'] = round(mf_net, 2); r['vol_today'] = vol_today
    r['turnover'] = round(turnover, 1)
    r['high_today'] = high_today; r['low_today'] = low_today
    r['data_date'] = _today; r['engine_version'] = VERSION
    
    w_avg_prev = r_t1.get('price', close_today)
    chip_bias = abs(w_avg_today / w_avg_prev - 1) * 100 if w_avg_prev > 0 else 0
    r['chip_quality'] = f'推演偏差~{chip_bias:.1f}%(T-1筹码+今日换手{turnover:.1f}%)'
    
    # Price vs T-1 peak
    peak_prev = r_t1.get('peak_now_price', close_today)
    if close_today > peak_prev * 1.02: r['price_vs_peak'] = 'above'
    elif close_today < peak_prev * 0.98: r['price_vs_peak'] = 'below'
    else: r['price_vs_peak'] = 'near'
    # D1 estimation (P0: price vs peak three-level annotation)
    D1_est_status = ''
    if close_today > peak_prev * 1.02:
        D1_est_status = '🟢 D1维持向上'
    elif close_today < peak_prev * 0.95:
        D1_est_status = '🟡 D1可能转弱'
    else:
        D1_est_status = '⚪ D1维持T-1方向'
    r['D1_est_status'] = D1_est_status
    chg_1d = (close_today / r_t1.get('price', close_today) - 1) * 100
    # P0: cgs_price_divergence for estimated mode
    _cgs_t1 = r_t1.get('cgs', 0)
    _y_close = r_t1.get('price', close_today)
    if _cgs_t1 and _cgs_t1 >= 20 and close_today < _y_close and chg_1d < -2:
        # Check if T-1 was also a down day
        _t2_close = r_t1.get('price_prev', _y_close) or _y_close
        if _y_close < _t2_close:
            r['cgs_price_divergence'] = True
        else:
            r['cgs_price_divergence'] = False
    else:
        r['cgs_price_divergence'] = False
    
    # 6 Alert Rules
    alerts = []
    if _use_sina:
        alerts.append(f'📡 实时行情(新浪): ¥{close_today:.2f} ({_sina_chg:+.2f}%) | 高¥{high_today:.2f} 低¥{low_today:.2f}')
    wr_chg = wr_today - r_t1.get('wr', 50)
    mig_up = r_t1.get('mig_up', False)
    D1_val = r_t1.get('D1', 0)
    struct_v = r_t1.get('struct', '')
    D7_label = r_t1.get('D7_label', '')
    
    if close_today > peak_prev * 1.05 and mig_up:
        alerts.append(f'📈 价格突破昨日筹码峰+5%,筹码可能正在上移')
    if chg_1d > 3 and wr_chg > 15:
        alerts.append(f'🔥 涨{chg_1d:.1f}%+wr跳升{wr_chg:.0f}pp→短期可能过热')
    if chg_1d > 2 and mf_net < -0.1:
        alerts.append(f'⚠️ 价涨{chg_1d:.1f}%但主力净流出{mf_net:.1f}亿→诱多嫌疑')
    if chg_1d < -5 and D1_val >= 1.5 and struct_v in ('偏冷收集','冰点洗盘','温和上涨','锁仓拉升','砸盘吸筹'):
        alerts.append(f'🔄 急跌{chg_1d:.1f}%但D1>=1.5+结构健康→可能是震仓洗盘')
    elif chg_1d < -3 and D1_val >= 0.5 and struct_v in ('偏冷收集','冰点洗盘','温和上涨','锁仓拉升','砸盘吸筹'):
        alerts.append(f'📉 急跌{chg_1d:.1f}%+D1存活→观察是否止跌')
    if '健康换手' in D7_label and chg_1d < -2:
        alerts.append('🌊 健康换手中的回调→等企稳信号')
    if turnover > 10 and abs(chg_1d) > 3:
        alerts.append(f'⚠️ 换手率{turnover:.0f}%极高,筹码可能在剧烈重分布')
    r['alerts'] = alerts
    # Compute grade and fused signal for estimated mode (v8.3.9)
    try:
        from chipdeep.primitives.market_momentum import _market_momentum
        _mm = _market_momentum()
        _real_regime = _mm[0] if _mm and _mm[3] is not None else 0
        r['intraday_regime'] = _real_regime
        _g, _gn = _cg(r.get('D1',0), r.get('wr',0), r.get('cgs',0), _real_regime)
        _st=r.get('stars',0); _struct=r.get('struct',''); _s5=r.get('struct_short',''); _d1=r.get('D1',0)
        _smap={'短线强势↑↑':'up','短线反弹↑':'up','短线抄底🌱':'up','短线诱多⚠️':'down','短线走弱↓':'down','短线恐慌❄️':'down','短线分歧⇅':'none'}
        _sb=_d1>=3 and r.get('D2',0)>=0.375 and r.get('D3',0)>=1.0 and r.get('D7',0)>=0.25
        _brs=_st<=2 and _struct in ('恐慌出逃','边拉边出')
        _sd=_smap.get(_s5,'none'); _bs=_sd=='up' and _d1>=3 and _s5 in ('短线强势↑↑','短线抄底🌱','短线反弹↑')
        if _struct=='冰点洗盘': r['fused_signal']='🟡 波段看多'
        elif _sb and _bs: r['fused_signal']='🟢 强共振'
        elif _sb: r['fused_signal']='🟡 波段看多'
        elif _brs: r['fused_signal']='🔴 全信号看空'
        else: r['fused_signal']='⚪ 观望'
    except Exception:  # noqa: BLE001 - fused_signal 为展示性附加标签
        pass
    
    return r
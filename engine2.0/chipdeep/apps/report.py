"""个股报告模块 — format_full_report(r) -> markdown

演进: v1.0.0 五章结构 + 滚动分析 | v2.0.0 pattern+星级决策 | v2.1.0 多周期
v3.0.0: 路径改由 chipdeep.paths 提供（原 dirname(__file__)/data 在包化后失效）
"""
import logging
import sqlite3

from chipdeep.engine.core import VERSION
from chipdeep.paths import pool_db

log = logging.getLogger(__name__)

# boost_tag 显示标签；括号里的准确率**一律从库中读**，不再硬编码
_BOOST_LABEL = {"STRONG": "🔥强确认", "SHUNSHI": "📈顺势",
                "SUOCANG": "🔒锁仓", "ZHULI": "🏛主力"}
# 展示统计所需的最小样本（低于此值只显示标签，不显示数字，更不编造）
_MIN_TAG_N = 30


def _get_stats(pool_id, where, params=(), horizon=10, min_n=5):
    """从 predictions 读回测统计 —— **唯一真相源**。

    v3.0.0 起：报告里不再有任何硬编码准确率。修复前 `format_full_report` 把
    STRONG 写成 "73%acc"、fresh_5 写成 n=106/acc=70.8（T+5 均收益 9.33%），
    而库中真实值是 STRONG tech 53.9%（医疗仅 **35.8%**，且 EV 为负）、
    fresh_5 tech 61.9%（n=194）。报告因此长期**高估**自己的信号（P1-17）。

    Returns {'n','acc','avg','ok','bad'}；样本数 < min_n 时返回全 0（视为无数据）。
    """
    corr, chg = ('correct10', 'chg10') if horizon > 5 else ('correct5', 'chg5')
    try:
        con = sqlite3.connect(pool_db(pool_id))
        row = con.execute(
            "SELECT COUNT(*), ROUND(AVG(CASE WHEN {c}=1 THEN 1.0 ELSE 0 END)*100,1), "
            "ROUND(AVG({g}),2), ROUND(AVG(CASE WHEN {c}=1 THEN {g} END),2), "
            "ROUND(AVG(CASE WHEN {c}=0 THEN {g} END),2) "
            "FROM predictions WHERE {c} IS NOT NULL AND ({w})".format(c=corr, g=chg, w=where),
            params).fetchone()
        con.close()
        if row and row[0] >= min_n:
            return {'n': row[0], 'acc': row[1], 'avg': row[2], 'ok': row[3], 'bad': row[4]}
    except Exception as exc:      # noqa: BLE001 - 报告为只读展示，回测数据缺失时降级
        # 原为静默 pass：包化后该查询**永久失败**却无人发现（P0-2），故必须留痕
        log.warning("回测统计读取失败 pool=%s where=%s: %s: %s",
                    pool_id, where, type(exc).__name__, exc)
    return {'n': 0, 'acc': 0, 'avg': 0, 'ok': 0, 'bad': 0}


def _get_bt(pool_id, stars_int, horizon=5):
    """按星级取统计（保留旧签名）。"""
    return _get_stats(pool_id, "stars=?", (stars_int,), horizon=horizon)


def _merge_horizons(pool_id, where, params=(), min_n=5):
    """T+5 与 T+10 合并为报告卡片所需的 dict；两个口径都无样本时返回 None。"""
    b5 = _get_stats(pool_id, where, params, horizon=5, min_n=min_n)
    b10 = _get_stats(pool_id, where, params, horizon=10, min_n=min_n)
    if b5['n'] == 0 and b10['n'] == 0:
        return None
    ratio = lambda ok, bad: round(ok / abs(bad), 2) if bad else 0      # noqa: E731
    return {'n': b5['n'], 'acc': b5['acc'], 'avg': b5['avg'], 'ok': b5['ok'], 'bad': b5['bad'],
            'ratio': ratio(b5['ok'], b5['bad']),
            'n10': b10['n'], 'acc10': b10['acc'], 'avg10': b10['avg'],
            'ok10': b10['ok'], 'bad10': b10['bad'], 'ratio10': ratio(b10['ok'], b10['bad'])}


def _tag_display(pool_id, tag):
    """boost_tag 的显示串：数字来自库，样本不足则只显示标签（不编造）。"""
    if not tag:
        return ""
    label = _BOOST_LABEL.get(tag, tag)
    st = _get_stats(pool_id, "boost_tag=?", (tag,), horizon=10, min_n=1)
    if st['n'] >= _MIN_TAG_N:
        return " [%s %s%%acc n=%d]" % (label, st['acc'], st['n'])
    return " [%s 样本不足 n=%d]" % (label, st['n'])


def format_full_report(r):
    """v2.0.0: 4-card individual stock report.
    Cards: 决策总览 | 关键因子 | 回测参考 | 观盘重点
    """
    if not isinstance(r, dict): return str(r)
    if r.get("error"): return "ERROR: " + r["error"]

    name = r.get("name", "?")
    ts_code = r.get("ts_code", "?")
    price = r.get("price", 0)
    date = r.get("data_date", "?")
    stars_int = r.get("stars", 0)
    stars_str = r.get("stars_str", "?")
    pattern = r.get("D1_pattern", "?")
    intensity = r.get("D1_intensity", 0)
    confidence = r.get("D1_confidence", "?")
    wr = r.get("wr", 0)
    cgs = r.get("cgs", 0)
    os_val = r.get("os", 0)
    vol = r.get("vol_ratio", 0)
    regime = r.get("regime_5d", 0)
    
    fused = r.get("fused_signal", "?")
    fused_note = r.get("fused_note", "")
    d1_5d_pattern = r.get("D1_5d_pattern", "?")
    d1_5d_intensity = r.get("D1_5d_intensity", 0)
    d1_5d_confidence = r.get("D1_5d_confidence", "?")
    VERSION = r.get("engine_version", "?")
    _src = r.get('_pool_id', 'tech') + '.db'
    _bt = r.get("boost_tag")
    # 数字一律读库（原先硬编码 73%/71%/82%，与库中真实值差距很大）
    _bt_disp = _tag_display(r.get('_pool_id', 'tech'), _bt)

    # Chinese labels
    pat_cn = {"accumulate": "主力建仓", "drive_up": "强势拉升", "distribute": "高位派发",
              "wash": "浮筹清洗", "swap": "横盘换手", "none": "无信号"}
    d5_pat_cn = pat_cn.get(d1_5d_pattern, d1_5d_pattern)
    act_cn = {5: "买入", 4: "建仓", 3: "关注", 2: "观察", 1: "参考", 0: "观望"}
    action = act_cn.get(stars_int, "--")
    regime_cn = "牛市" if regime > 0 else ("熊市" if regime < 0 else "中性")
    regime_str = f"{regime_cn} {regime:+.2f}%"

    # Backtest data：全部实时读库（唯一真相源）
    _pool_id = r.get('_pool_id', 'tech')
    bt = {}
    for s in [5, 4, 3, 2, 1, 0]:
        _m = _merge_horizons(_pool_id, "stars=?", (s,))
        if _m:
            bt[s] = _m

    b = bt.get(stars_int, {"n": 0, "acc": 0, "avg": 0, "ok": 0, "bad": 0, "ratio": 0})
    # fresh_5 用真实子样本统计覆盖（原先硬编码 n=106 / acc=70.8 / avg=9.33）；
    # 样本不足则**保留池级星级统计**，而不是塞一个编造的数字。
    _fresh = r.get('fresh_5', False)
    if _fresh:
        _m = _merge_horizons(_pool_id, "fresh_5=1", min_n=_MIN_TAG_N)
        if _m:
            b = _m

    L = []
    L.append(f"【{name} {ts_code} 筹码动能报告】  {date} | 市场:{regime_str}")
    L.append("")

    # Card 1: Decision
    _fresh = r.get('fresh_5', False)
    _fresh_tag = " 🆕新鲜5★" if _fresh else ""
    _os_tag = r.get('os_tag', '')
    _wr_surge = r.get('wr_surge', '')
    _cgs_peak = r.get('cgs_peak', '')
    _os_display = f" [{_os_tag}]" if _os_tag else ""
    pat_labels = {"drive_up":"强势拉升","accumulate":"主力建仓","distribute":"高位派发","wash":"洗盘蓄力","swap":"筹码换手","none":"无方向"}
    pat_str = pat_labels.get(pattern, pattern)
    L.append(f"│ {stars_str}{_bt_disp}{_fresh_tag}{_os_display}{_wr_surge} {_cgs_peak} {action}  |  模式: {pat_str}")
    # Double-cycle check
    if pattern in ("distribute",):
        L.append(f"│ 双周期: D1_10d + D1_5d = ↓↓ 派发确认")
    else:
        if d1_5d_intensity >= 3 and intensity >= 3:
            cycle_str = "↑↑ 双周期共振向上"
        elif intensity >= 3:
            cycle_str = "↑- 4日向上,短线待确认"
        else:
            cycle_str = "-- 无明确方向"
        L.append(f"│ 双周期: = {cycle_str}")
    L.append("└" + "─"*50)

    # cgs tier annotation (v2.5: merged from early signal)
    _cgs_tier = r.get("cgs_tier", "")
    L.append("")
    if _cgs_tier:
        L.append(f"│ 成本动能: {_cgs_tier}")
    
    # Card 2: Key Factors
    L.append("")
    L.append("┌─ 关键因子 (实时:T日 | 历史:T-10→T) " + "─"*12)
    cgs_sig = "≥10✓成本急升" if cgs >= 10 else ("温和" if cgs >= 3 else "平稳")
    wr_sig = "偏热" if wr >= 60 else ("中性" if wr >= 40 else ("偏冷" if wr >= 20 else "冰点"))
    os_sig = "超买(os>15)" if os_val > 15 else ("超卖(os<-15)" if os_val < -15 else "合理")
    vol_sig = "放量>1.3x" if vol > 1.3 else ("缩量<0.8x" if vol < 0.8 else "正常")
    # Short-term vol ratio: today/5d avg (more responsive)
    vols_list = r.get("_volumes", [])
    if len(vols_list) >= 6:
        vol_today = vols_list[-1]
        vol_5d = sum(vols_list[-6:-1]) / 5
        vol_short = vol_today / vol_5d if vol_5d > 0 else 0
        if vol_short > 1.5: vs_tag = "放量" + format(vol_short, ".1f") + "x★"
        elif vol_short < 0.7: vs_tag = "缩量" + format(vol_short, ".2f") + "x▼"
        else: vs_tag = "正常"
    else:
        vs_tag = ""
    _t5d = r.get('turnover_5d', 0) or 0
    _tag = '低换锁仓' if _t5d < 2 else ('中换' if _t5d < 5 else '高换')
    # CGS stage label
    if cgs >= 20:
        cgs_stage = "爆发期(领先≈2d)"
    elif cgs >= 10:
        cgs_stage = "加速期(领先≈3d)"
    elif cgs >= 5:
        cgs_stage = "潜伏期"
    elif cgs >= 3:
        cgs_stage = "潜伏初期"
    else:
        cgs_stage = "休眠期"
    if pattern == "distribute":
        L.append(f"│ cgs(成本移速,10日) {cgs:+.1f}% (滞后期)  |  wr(获利盘,当日) {wr}% ({wr_sig})")
    else:
        _wr_d3 = r.get("wr_delta_3d", 0)
        _wr_d3_str = f" wr3日{_wr_d3:+.0f}pp" if abs(_wr_d3) > 5 else ""
        L.append(f"│ cgs(成本移速,10日) {cgs:+.1f}% ■ {cgs_stage}  |  wr(获利盘,当日) {wr}% ({wr_sig}){_wr_d3_str}")
    L.append(f"│ os(偏离均成本,当日) {os_val:+.1f}% ({os_sig})  |  换手率5日均:{_t5d:.1f}%({_tag})")

    L.append("└" + "─"*50)

    # Card 3: CGS Five-Stage Guide
    L.append("")
    L.append("┌─ CGS五阶段指引 " + "─"*37)
    stages = ["休眠(<3)", "潜伏(3~5)", "潜伏→加速(5~10)", "加速(10~20)", "爆发(≥20)"]
    arrow = "→".join(stages)
    idx = 0
    if cgs >= 20: idx = 4
    elif cgs >= 10: idx = 3
    elif cgs >= 5: idx = 2
    elif cgs >= 3: idx = 1
    marker = "★" + "─" * (idx * 6) + "●" + "─" * ((4-idx) * 6) + "★"
    if pattern == "distribute":
        L.append("│ 当前cgs=" + format(cgs,"+.1f") + "% (滞后期) | 以模式信号为准,不参考cgs阶段")
        wr_jump = "(wr骤升注意鉴别死猫跳)" if wr >= 60 else ""
        if wr_jump: L.append("│ " + wr_jump)
    else:
        _cdir = r.get("cgs_direction", "")
        _cgs_arrow = {"rising":"↑","stable":"→","falling":"↓"}.get(_cdir, "")
        stage_labels = {4:f"爆发期{_cgs_arrow}",3:f"加速期{_cgs_arrow}",2:f"潜伏后期{_cgs_arrow}",1:f"潜伏初期{_cgs_arrow}",0:f"休眠期{_cgs_arrow}"}
        stage_actions = {4:"持仓观望,关注cgs是否衰减跌破20",3:"轻仓持有,cgs≥10确认趋势",2:"观察等待,cgs站稳5以上可试探",1:"关注备选,等待cgs加速",0:"暂无信号"}
        L.append("│ " + "★" + "─" * (idx * 6) + "●" + "─" * ((4-idx) * 6) + "★")
        L.append("│ " + arrow)
        L.append("│ 当前: " + stage_labels.get(idx,"?") + " | cgs=" + format(cgs,"+.1f") + "% | " + stage_actions.get(idx,""))
        # WAC cost position insight
        wac_now = r.get("weight_avg", 0)
        if wac_now:
            price_now = r.get("price", 0)
            if price_now and wac_now:
                dev = (price_now / wac_now - 1) * 100
                L.append("│ 均成本: " + format(wac_now, ".2f") + " | 现价偏离: " + format(dev, "+.1f") + "%")
                if dev > 2:
                    L.append("│ 成本位置: 现价高于均成本 " + format(abs(dev), ".1f") + "% → 盈利支撑")
                elif dev < -2:
                    L.append("│ 成本位置: 现价低于均成本 " + format(abs(dev), ".1f") + "% → 均成本为压力")
                else:
                    L.append("│ 成本位置: 现价与均成本接近 → 方向选择期")
        # 三线关系: 价格 vs 均成本 vs 筹码峰
        peak_p = r.get("peak_now_price", 0)
        if peak_p:
            if price_now > peak_p:
                L.append("│ 三线关系: 价格>筹码峰>均成本 | 突破加速,持仓")
            elif price_now > wac_now:
                L.append("│ 三线关系: 均成本<价格<筹码峰 | 回踩蓄力,突破加仓")
            else:
                L.append("│ 三线关系: 价格<均成本<筹码峰 | 偏弱,反弹减仓")
        if cgs >= 10 and pattern in ("drive_up","accumulate"):
            L.append("│ 领先关系: cgs≥10持续上升→价格跟涨约2-3天")
        elif cgs >= 5:
            L.append("│ 领先关系: cgs在5-10区间主力小量建仓,价格尚未跟随")
        else:
            L.append("│ 领先关系: cgs低迷,无领先信号")
    L.append("└" + "─"*50)

    # Card 4: Backtest Reference
    L.append("")
    L.append("┌─ 回测参考 (预测窗口:T→T+10 / T→T+5) " + "─"*10)
    if stars_int > 0 and b["n"] > 0:
        if stars_int > 0 and b["n"] > 0:
            ev5 = b["avg"]  # EV/笔 = 平均收益率
            r5 = str(b["ratio"]) if b["ratio"] > 0 else "N/A"
            r10 = str(b["ratio10"]) if b.get("ratio10",0) > 0 else "N/A"
            kelly10 = round((b.get("acc10",b["acc"])/100 - (1-b.get("acc10",b["acc"])/100)/b.get("ratio10",b["ratio"]))*100, 1) if b.get("ratio10",0) > 0 else 0
            kelly5 = round((b["acc"]/100 - (1-b["acc"]/100)/b["ratio"])*100, 1) if b["ratio"] > 0 else 0
            L.append("│ T+10: 胜率 " + str(b.get("acc10",b["acc"])) + "% | EV/笔 " + format(b.get("avg10",b["avg"]),"+.2f") + "% | 盈亏比 " + str(b.get("ratio10",b["ratio"])) + " | Kelly " + format(kelly10,"+.0f") + "%")
            L.append("│ T+5: 胜率 " + str(b["acc"]) + "% | EV/笔 " + format(ev5,"+.2f") + "% | 盈亏比 " + r5 + " | Kelly " + format(kelly5,"+.0f") + "%")
            L.append("│      正确时 " + format(b["ok"],"+.2f") + "% | 错误时 " + format(b["bad"],"+.2f") + "%")
            L.append("│ (基于全池" + str(stars_int) + "★信号 T+5:" + str(b["n"]) + "个 / T+10:" + str(b.get("n10", b["n"])) + "个样本回测)")
        else:
            L.append("│ 无信号，无回测数据")
    else:
        L.append("│ 无信号，无回测数据")
    L.append("└" + "─"*50)

    # Card 5: Watch Points
    L.append("")
    L.append("┌─ 观盘重点 " + "─"*40)
    if stars_int >= 4 and cgs >= 20:
        pos = "20-30%"
        watch = "cgs爆发期,持有观察,若cgs跌破10则减仓"
    elif stars_int >= 4 and cgs >= 10:
        pos = "10-20%"
        watch = "cgs加速期,轻仓持有,关注cgs能否站稳20"
    elif stars_int >= 2:
        pos = "<10%"
        watch = "等待cgs≥10或模式升级信号"
    else:
        pos = "0%"
        watch = "无明确主力信号,观望"
    L.append(f"│ 建议仓位: {pos} | {watch}")
    # 尾盘预警 (盘中峰位断裂检测)
    # P0: cgs_price_divergence alert (independent of star level)
    if r.get("cgs_price_divergence"):
        L.append("│ 🚩 cgs价格背离: cgs≥20但价格连跌,背离确认,建议减仓")
    pf = r.get("_peak_fracture", False)
    pf_pct = r.get("_peak_fracture_pct", 0)
    if pf:
        L.append("│ 🚩 峰位断裂 " + str(pf_pct) + "% → 减仓: 筹码结构破坏, 主力成本区下移")
    # P1: chip divergence unified alert
    _cd = r.get("chip_divergence", 0)
    if _cd < -5:
        L.append(f"│ 💀 筹码偏离 {_cd:.1f}% → 勿追: 价格远离筹码峰, 上方套牢压力大")
    elif _cd < -3:
        L.append(f"│ ⚡ 轻微偏离 {_cd:.1f}% (价格偏离峰位), 关注明日走势")
    # 止损止盈 (基于均成本WAC和前高)
    wac_now = r.get("weight_avg", 0)
    price_now = r.get("price", 0)
    if wac_now and price_now and stars_int >= 2:
        # Stop loss: WAC = weighted avg cost, natural structural support
        if price_now > wac_now:
            stop_loss = format(wac_now, ".0f")
            L.append("│ 止损: 不破" + stop_loss + "(均成本)")
            risk_pct = abs(round((price_now - wac_now) / price_now * 100))
            L.append(f"│ 风险敞口: 最大{risk_pct}% (基于均成本)")
        else:
            # Price below WAC → stop at recent low or WAC
            stop_loss = format(wac_now, ".0f")
            L.append("│ 止损: 不破" + stop_loss + "(均成本-压力位)")
            L.append(f"│ 风险敞口: 最大7% (基于止损)")
        # 止盈: WAC基准加成, 盈亏比>=2:1
        # v2.6: tier removed, use fresh_5 for tp adjust
        if r.get('fresh_5'): tp_mult = 1.20
        elif stars_int >= 5: tp_mult = 1.15
        elif stars_int >= 5: tp_mult = 1.10
        elif stars_int >= 4: tp_mult = 1.12
        else: tp_mult = 1.08
        target = format(wac_now * tp_mult, ".0f")
        L.append(f"│ 止盈: 目标{target}(WAC+{(tp_mult-1)*100:.0f}%)")
        L.append(f"│ 辅助信号: {fused} {fused_note[:40]}")
        # Intraday alerts
        _al = r.get("alerts", [])
        if _al:
            for _a in _al:
                L.append(f"│ {_a}")
        elif r.get("mode") in ("estimated",) or r.get("data_source") == "sina_realtime":
            _p = r.get("price", 0)
            if _p:
                L.append(f"│ 📡 盘中行情: ¥{_p:.2f} (新浪)")
    L.append("└" + "─"*50)
    L.append("")
    # Card 5: Tomorrow Strategy
    L.append("┌─ 明日策略 " + "─"*40)
    stars_int = r.get("stars", 0) or 0
    cgs = r.get("cgs", 0) or 0
    pat = r.get("D1_pattern", "")
    wac_now = r.get("weight_avg", 0)
    price_now = r.get("price", 0)
    has_divergence = r.get("cgs_price_divergence", False)
    fracture = r.get("_peak_fracture", False)
    wr_val = r.get("wr", 0) or 0
    wr_d3 = r.get("wr_delta_3d", 0) or 0
    regime = r.get("regime_5d", 0) or 0
    
    # Core judgment with early signal awareness
    ct = r.get('cgs_tier', '')
    if stars_int >= 4 and cgs is not None and cgs >= 40 and not has_divergence:
        core = "cgs过热,星级降级,不宜追高"; scenario = "减仓"
    elif cgs is not None and cgs >= 40 and has_divergence:
        core = "cgs过热+预警,立即减仓"; scenario = "减仓"
    elif stars_int >= 5:
        core = "5★加速中,持有设紧止损"; scenario = "持有" 
    elif stars_int >= 4 and cgs >= 10 and not has_divergence and not fracture:
        core = "结构健康,持有观察"; scenario = "持有"
    elif stars_int >= 4 and cgs >= 10 and (has_divergence or fracture):
        core = "结构尚可但出现预警信号,谨慎"
        scenario = "减仓"
        core = "成本加速中,关注升级"
        scenario = "轻仓"
    elif stars_int >= 5:
        core = "持有观察"
        scenario = "观望"
        scenario = "轻仓"
    elif ct and cgs >= 5:
        core = "底部回升中,等待确认"
        scenario = "观望"
    else:
        core = "无明确信号,观望"
        scenario = "回避"
    L.append(f"│ 核心判断: {core}")
    
    # Scenario A: holding
    if scenario == "持有":
        stop_line = f"均成本{format(wac_now,'.0f')}" if wac_now else f"今日均价{format(price_now*0.93,'.0f')}"
        L.append(f"│ 场景A(已持仓): 持有,设{stop_line}为止损")
        if wr_d3 > 20:
            L.append(f"│   wr3日+{wr_d3:.0f}pp资金涌入良好,可上移止损至今日低点附近")
        if regime < 0 and stars_int >= 4:
            L.append(f"│")
    elif scenario == "减仓":
        L.append("│ 场景A(已持仓): 减仓至≤10%,出现预警信号")
        if fracture:
            L.append("│   峰位断裂是明确风险信号,不等明日")
        if has_divergence:
            L.append("│   cgs背离+价格连跌,尾盘减仓为佳")
    elif scenario == "轻仓":
        L.append("│ 场景A(已持仓): 轻仓5-10%观望,等待cgs突破10%或模或升级")
    elif scenario == "观望":
        L.append("│ 场景A(已持仓): 轻仓观望,等待cgs或模式升级")
    else:
        L.append("│ 场景A(已持仓): 清仓离场,等待新信号")
    
    # Scenario B: not holding
    if stars_int >= 5 and not has_divergence and not fracture:
        L.append("│ 场景B(未入场): 5★优质信号,回调至均成本附近建仓10-15%")
        if wac_now: L.append(f"│   目标买点: {format(wac_now,'.0f')}元附近(WAC支撑)")
    elif stars_int >= 4 and not has_divergence and not fracture:
        rh = r.get("recent_high", 0)
        if rh and price_now:
            gain_to_target = (rh/price_now - 1)*100
            if gain_to_target > 10:
                L.append(f"│ 场景B(未入场): 回调至均成本{format(wac_now,'.0f')}附近可建仓10-15%")
            elif gain_to_target > 5:
                L.append(f"│ 场景B(未入场): 小幅追仓10%,止损设均成本")
            else:
                L.append(f"│ 场景B(未入场): 追高风险大(距前高仅{gain_to_target:.0f}%),等回调")
        else:
            L.append(f"│ 场景B(未入场): 回调至均成本附近可轻仓建仓")
    elif fracture or has_divergence:
        L.append("│ 场景B(未入场): 不参与,预警信号未解除")
    elif stars_int >= 2:
        L.append("│ 场景B(未入场): 等待cgs≥10或升级4★后再考虑")
    else:
        L.append("│ 场景B(未入场): 不参与,无信号")
    
    # Scenario C: market crash 
    if regime < -2:
        L.append("│ 场景C(大盘续跌): 若大盘再次暴跌,关注补跌风险")
        if fracture:
            L.append("│   峰位断裂+熊市=双重压力,清仓")
        elif has_divergence:
            L.append("│   cgs背离+熊市=减仓至观望")
        elif cgs >= 10:
            L.append(f"│   cgs≥10提供缓冲,可承受大盘-3%以内的二次冲击")
        else:
            L.append("│   无cgs保护,大盘再跌-3%即考虑减仓")
    elif regime < 0:
        L.append("│ 场景C(大盘续跌): 轻度熊市,观察均成本支撑是否有效")
    
    # Intraday checkpoints
    _next_day = "次日"
    L.append(f"│ 观盘: 09:25看开盘 vs {format(wac_now,'.0f')}(均成本) | 14:00跑盘中分析看🚩 | 14:30做最终决策")
    L.append("└" + "─"*50)
    L.append("")
    L.append(f"* 引擎: {VERSION} | 数据源: Tushare L2 筹码 + {_src} 回测")

    return chr(10).join(L)

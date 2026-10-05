"""chip_chart.py — 筹码价格量能趋势图 (v1.0.0)
Usage:
  python chip_chart.py <ts_code> [days]
Examples:
  python chip_chart.py 600522.SH 10
  python chip_chart.py 300570.SZ
  python chip_chart.py 603011.SH 20
"""
import sys, io, os, numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.font_manager as fm

plt.rcParams['font.sans-serif'] = ['SimHei']
plt.rcParams['axes.unicode_minus'] = False

def chip_chart(ts_code, name=None, days=10):
    import tushare as ts
    pro = ts.pro_api(os.environ['TUSHARE_TOKEN'])
    
    if name is None:
        try:
            bdf = pro.stock_basic(ts_code=ts_code, fields='name')
            name = bdf.iloc[0]['name'] if len(bdf) > 0 else ts_code
        except Exception:
            name = ts_code
    
    # Get trade dates
    cal = pro.trade_cal(exchange='SSE', start_date='20260101', end_date='20260630')
    tdays_all = sorted(cal[cal['is_open']==1]['cal_date'].tolist())
    today = tdays_all[-1]
    # If user specified days, take that many from end
    start = max(0, len(tdays_all) - days - 5)
    valid = [d for d in tdays_all[start:] if d <= today][-days:]
    # But still check chip data exists
    tdays = []
    for td in reversed(valid):
        try:
            ch = pro.cyq_chips(ts_code=ts_code, trade_date=td)
            if len(ch) > 0:
                tdays.insert(0, td)
                if len(tdays) >= days:
                    break
        except Exception:  # noqa: BLE001 - 单日筹码缺失则跳过该日，继续向前取满 days 天
            continue
    tdays = tdays[-days:]
    
    chip_data = {}
    for td in tdays:
        ch = pro.cyq_chips(ts_code=ts_code, trade_date=td)
        if len(ch) > 0:
            chip_data[td] = (ch['price'].values, ch['percent'].values)
    
    df = pro.daily(ts_code=ts_code, start_date=tdays[0], end_date=tdays[-1]).sort_values('trade_date')
    dates = df['trade_date'].tolist()
    closes = df['close'].tolist()
    opens = df['open'].tolist()
    highs = df['high'].tolist()
    lows = df['low'].tolist()
    vols = df['vol'].tolist()
    
    perf_data = {}
    for td in tdays:
        pf = pro.cyq_perf(ts_code=ts_code, start_date=td, end_date=td)
        if len(pf) > 0:
            perf_data[td] = (pf.iloc[0]['winner_rate'], pf.iloc[0]['weight_avg'])
    
    fig = plt.figure(figsize=(18, 10))
    gs = fig.add_gridspec(5, 1, hspace=0.2, height_ratios=[2.5, 1, 0.2, 0.1, 1.2])
    x = range(len(dates))
    y_range = max(highs) - min(lows)
    y_pad = y_range * 0.15
    
    ax = fig.add_subplot(gs[0, 0])
    ax.plot(x, closes, 'b-', lw=3, zorder=5)
    ax.fill_between(x, closes, alpha=0.08, color='#1a5276')
    up = [c >= o for c, o in zip(closes, opens)]
    dn = [c < o for c, o in zip(closes, opens)]
    ax.fill_between(x, opens, closes, where=up, color='#e74c3c', alpha=0.4)
    ax.fill_between(x, opens, closes, where=dn, color='#27ae60', alpha=0.4)
    
    wac_x = [i for i, td in enumerate(dates) if td in perf_data]
    wac_t = [perf_data[td][1] for td in dates if td in perf_data]
    ax.plot(wac_x, wac_t, color='darkviolet', lw=2.5, ls='--', alpha=0.85, label='均成本')
    peak_t = []
    for td in dates:
        if td in chip_data:
            pi = np.argmax(chip_data[td][1])
            peak_t.append(chip_data[td][0][pi])
    pk_x = [dates.index(td) for td in dates if td in chip_data]
    ax.plot(pk_x, peak_t, color='#e74c3c', lw=2.5, marker='^', ms=7, alpha=0.85, label='筹码峰位')
    
    ax.set_ylim(min(lows) - y_pad, max(highs) + y_pad)
    ax.set_xticks(range(len(dates)))
    ax.set_xticklabels([d[4:] for d in dates], fontsize=10)
    ax.grid(True, alpha=0.2, linestyle=':')
    ax.legend(fontsize=10, loc='upper right', ncol=3, framealpha=0.85)
    ax.set_ylabel('价格', fontsize=14, fontweight='bold')
    ax.set_title(f'{name} {ts_code} 价格量能趋势 | {tdays[-1]}', fontsize=14, fontweight='bold')
    
    ax2 = fig.add_subplot(gs[1, 0])
    vc = ['#e74c3c' if c >= o else '#27ae60' for c, o in zip(closes, opens)]
    ax2.bar(x, vols, color=vc, alpha=0.6, width=0.6, edgecolor='white', lw=0.3)
    if len(vols) >= 5:
        ma5 = np.convolve(vols, np.ones(5) / 5, mode='valid')
        ax2.plot(range(4, len(vols)), ma5, 'yellow', lw=2, alpha=0.8, label='量MA5')
    ax2.legend(fontsize=10, loc='upper left')
    ax2.set_xticks(range(len(dates)))
    ax2.set_xticklabels([d[4:] for d in dates], fontsize=10)
    ax2.set_ylabel('成交量', fontsize=14, fontweight='bold')
    ax2.grid(True, alpha=0.15, axis='y')
    
    ax3 = fig.add_subplot(gs[4, 0])
    ax3.axis('off')
    
    wr_v = perf_data[tdays[-1]][0] if tdays[-1] in perf_data else 0
    wac_v = perf_data[tdays[-1]][1] if tdays[-1] in perf_data else 0
    dp = (closes[-1] / wac_v - 1) * 100 if wac_v else 0
    p_l, pc_l = chip_data[tdays[-1]]
    tp = sum(pc_l[p_l > closes[-1] * 1.15]) if len(pc_l) > 0 else 0
    
    plat = {'drive_up':'拉升突破','accumulate':'主力建仓','distribute':'高位派发','wash':'浮筹清洗','swap':'横盘换手','none':'无信号'}
    
    lines = [
        f'【{name} {ts_code} 筹码动能洞察】',
        '',
        f'  市场环境: TODO | 星级: TODO | 模式: TODO',
        f'  峰位: TODO | 均成本:{wac_v:.2f} | 现价:{closes[-1]:.2f}(偏离{dp:+.1f}%) | wr:{wr_v:.0f}% | 高位套牢:{tp:.0f}%',
    ]
    t = '\n'.join(lines)
    ax3.text(0.5, 0.5, t, transform=ax3.transAxes, fontsize=13, ha='center', va='center',
             bbox=dict(boxstyle='round,pad=0.8', facecolor='#eafaf1', alpha=0.9, edgecolor='#27ae60', lw=2))
    
    plt.subplots_adjust(left=0.08, right=0.95, top=0.93, bottom=0.06)
    out = f'{ts_code.replace(".","_")}_trend.png'
    plt.savefig(out, dpi=150, bbox_inches='tight')
    plt.close()
    return out

if __name__ == '__main__':
    code = sys.argv[1] if len(sys.argv) > 1 else '600522.SH'
    days = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    f = chip_chart(code, days=days)
    print(f'Saved: {f}')

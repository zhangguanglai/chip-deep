"""price_trend_chart.py — 价格量能趋势图 (v1.0.0)"""
import sys, os, datetime, numpy as np, tushare as ts
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
plt.rcParams["font.sans-serif"] = ["SimHei"]
plt.rcParams["axes.unicode_minus"] = False

def draw_chart(ts_code, days=10):
    pro = ts.pro_api(os.environ["TUSHARE_TOKEN"])
    try:
        bdf = pro.stock_basic(ts_code=ts_code, fields="name")
        name = bdf.iloc[0]["name"] if len(bdf) > 0 else ts_code
    except Exception:
        name = ts_code
    cal = pro.trade_cal(exchange="SSE", start_date="20260101", end_date=datetime.date.today().strftime("%Y%m%d"))
    all_td = sorted(cal[cal["is_open"] == 1]["cal_date"].tolist())
    valid = [d for d in all_td if d <= all_td[-1]][-days:]
    # Full trade calendar for cgs computation
    cal_all = pro.trade_cal(exchange='SSE', start_date='20260101', end_date=datetime.date.today().strftime('%Y%m%d'))
    all_td = sorted(cal_all[cal_all['is_open'] == 1]['cal_date'].tolist())
    
    chip_data = {}
    for td in valid:
        ch = pro.cyq_chips(ts_code=ts_code, trade_date=td)
        if len(ch) > 0:
            chip_data[td] = (ch["price"].values, ch["percent"].values)
    tdays = sorted(chip_data.keys())[-days:]
    df = pro.daily(ts_code=ts_code, start_date=tdays[0], end_date=tdays[-1]).sort_values("trade_date")
    dates = df["trade_date"].tolist()
    closes = df["close"].tolist()
    opens = df["open"].tolist()
    highs = df["high"].tolist()
    lows = df["low"].tolist()
    vols = df["vol"].tolist()
    perf_data = {}
    for td in tdays:
        pf = pro.cyq_perf(ts_code=ts_code, start_date=td, end_date=td)
        if len(pf) > 0:
            perf_data[td] = (pf.iloc[0]["winner_rate"], pf.iloc[0]["weight_avg"])

    # Get star/pattern/regime from live analyze_one (not DB, avoids stale data)
    star_str, pattern_str, regime_str, star_level = "N/A", "N/A", "N/A", 0
    try:
        from chipdeep.engine.core import analyze_one
        from chipdeep.primitives.market_momentum import _market_momentum
        _mm = _market_momentum(target_date=tdays[-1])
        _regime = _mm[0] if _mm else 0
        _r = analyze_one(ts_code, 30, d_today_str=tdays[-1], _market_regime=_regime)
        if _r and not _r.get('error'):
            s = _r.get('stars', 0)
            star_level = s
            if s: star_str = str(s) + chr(9733)
            pm = {"drive_up": "拉升", "accumulate": "建仓", "distribute": "派发", "wash": "清洗", "swap": "换手"}
            pattern_str = pm.get(_r.get('D1_pattern'), _r.get('D1_pattern', 'N/A'))
            reg = _r.get('regime_5d', 0)
            if reg < 0: regime_str = "熊市 " + format(reg, ".2f") + "%"
            elif reg > 0: regime_str = "牛市 " + format(reg, ".2f") + "%"
            else: regime_str = "中性 0.00%"
    except Exception:  # noqa: BLE001 - 图上标注为附加信息，失败不影响出图
        pass

    fig = plt.figure(figsize=(18, 10), facecolor="#f0f0f0")
    gs = fig.add_gridspec(2, 2, hspace=0.12, wspace=0.25, height_ratios=[2.3, 1.4], width_ratios=[5.5, 4.5])
    x = range(len(dates))
    y_range = max(highs) - min(lows)
    y_pad = y_range * 0.15

    ax = fig.add_subplot(gs[0, :])
    ax.plot(x, closes, "b-", lw=3, zorder=5)
    ax.fill_between(x, closes, alpha=0.08, color="#1a5276")
    up = [c >= o for c, o in zip(closes, opens)]
    dn = [c < o for c, o in zip(closes, opens)]
    ax.fill_between(x, opens, closes, where=up, color="#e74c3c", alpha=0.4)
    ax.fill_between(x, opens, closes, where=dn, color="#27ae60", alpha=0.4)
    wac_x = [i for i, td in enumerate(dates) if td in perf_data]
    wac_t = [perf_data[td][1] for td in dates if td in perf_data]
    ax.plot(wac_x, wac_t, color="darkviolet", lw=2.5, ls="--", alpha=0.85, label="均成本")
    peak_t = []; peak_pct = []
    for td in dates:
        if td in chip_data:
            pi = np.argmax(chip_data[td][1])
            p_arr = chip_data[td][0]
            pc_arr = chip_data[td][1]
            peak_t.append(p_arr[pi])
            # 50% concentration zone: narrowest price window containing 50% of chips
            si = np.argsort(p_arr)
            ps = p_arr[si]; pcs = pc_arr[si]
            best_w = float('inf'); best_lo = best_hi = 0
            for ii in range(len(ps)):
                cum = 0
                for jj in range(ii, len(ps)):
                    cum += pcs[jj]
                    if cum >= 50:
                        w = ps[jj] - ps[ii]
                        if w < best_w: best_w = w; best_lo = ps[ii]; best_hi = ps[jj]
                        break
            peak_pct.append(round(best_lo, 2))  # reuse as [lo, hi] encoded
            peak_pct.append(round(best_hi, 2))
            peak_pct.append(round(best_w, 2))
    pk_x = [dates.index(td) for td in dates if td in chip_data]
    ax.plot(pk_x, peak_t, color="#e74c3c", lw=2.5, marker="^", ms=7, alpha=0.85, label="筹码峰位")
    ax.set_facecolor('#fafafa')
    # Annotate all peaks with price(percentage) - black, larger
    for _i in range(len(peak_t)):
        if _i < len(pk_x):
            fs = 11 if _i == len(peak_t)-1 else 10
            # Show 50%% concentration zone: [lo, hi]
            lo = peak_pct[_i*3]
            hi = peak_pct[_i*3+1]
            w = peak_pct[_i*3+2]
            if peak_t[_i] > hi: label = f'{peak_t[_i]:.0f}↑[{lo:.0f}-{hi:.0f}]'  # peak above zone = breakout
            elif peak_t[_i] < lo: label = f'{peak_t[_i]:.0f}↓[{lo:.0f}-{hi:.0f}]'  # peak below zone
            else: label = f'{peak_t[_i]:.0f}[{lo:.0f}-{hi:.0f}]'
            ax.annotate(label,
                        xy=(pk_x[_i], peak_t[_i]), fontsize=fs, color='black',
                        ha='center', va='bottom', alpha=0.8,
                        bbox=dict(boxstyle='round,pad=0.12', facecolor='white', edgecolor='#cccccc', alpha=0.7))
    ax.set_ylim(min(min(lows), min(peak_t)) - y_pad * 0.5, max(highs) + y_pad)
    ax.set_xticks(range(len(dates)))
    ax.set_xticklabels([d[4:] for d in dates], fontsize=10)
    ax.grid(True, alpha=0.35, linestyle="--", color="#888888")
    ax.legend(fontsize=10, loc="upper right", ncol=3, framealpha=0.85)
    ax.set_ylabel("价格", fontsize=14, fontweight="bold")
    ax.set_title(name + " " + ts_code + " 价格量能趋势 | " + tdays[-1] + " | " + regime_str, fontsize=14, fontweight="bold")

    # Compute cgs for each display date: (WAC[t] / WAC[t-10] - 1) * 100
    cgs_vals = []
    for i, td in enumerate(tdays):
        if td in all_td:
            idx = all_td.index(td)
            if idx >= 10:
                td10 = all_td[idx - 10]
                pf10 = pro.cyq_perf(ts_code=ts_code, start_date=td10, end_date=td10)
                if len(pf10) > 0 and td in perf_data:
                    cv = (perf_data[td][1] / pf10.iloc[0]['weight_avg'] - 1) * 100
                    cgs_vals.append(round(cv, 1))
                else:
                    cgs_vals.append(0)
            else:
                cgs_vals.append(0)
        else:
            cgs_vals.append(0)
    
    # cgs trend panel
    ax_cgs = fig.add_subplot(gs[1, 0])
    if any(v != 0 for v in cgs_vals):
        x = range(len(cgs_vals))
        
        # Stage background colors
        cgs_min = min(0, min(cgs_vals))
        cgs_max = max(cgs_vals)
        cgs_pad = (cgs_max - cgs_min) * 0.25 if cgs_max > cgs_min else 8
        ax_cgs.axhspan(20, cgs_max + cgs_pad, alpha=0.18, color='#ff6b6b')
        ax_cgs.axhspan(10, 20, alpha=0.15, color='#ffa94d')
        ax_cgs.axhspan(5, 10, alpha=0.12, color='#ffe066')
        ax_cgs.axhspan(cgs_min - cgs_pad * 1.5, 5, alpha=0.10, color='#69db7c')
        
        # Labels for stages (right side)
        # Stage labels using relative y-position (fraction of axes)
        y_top = cgs_max + cgs_pad
        y_bot = cgs_min - cgs_pad
        def _yloc(frac): return y_bot + (y_top - y_bot) * frac
        ax_cgs.text(len(cgs_vals)-0.3, _yloc(0.92), '爆发', fontsize=8, color='#c92a2a', ha='right', va='center', alpha=0.85, fontweight='bold')
        ax_cgs.text(len(cgs_vals)-0.3, _yloc(0.72), '加速', fontsize=8, color='#d9480f', ha='right', va='center', alpha=0.85, fontweight='bold')
        ax_cgs.text(len(cgs_vals)-0.3, _yloc(0.50), '潜伏', fontsize=8, color='#878787', ha='right', va='center', alpha=0.85)
        ax_cgs.text(len(cgs_vals)-0.3, _yloc(0.20), '休眠', fontsize=8, color='#2b8a3e', ha='right', va='center', alpha=0.85, fontweight='bold')
        
        colors_cgs = ['#e74c3c' if v >= 10 else ('#e67e22' if v >= 5 else '#27ae60') for v in cgs_vals]
        ax_cgs.bar(x, cgs_vals, color=colors_cgs, alpha=0.6, width=0.6)
        ax_cgs.axhline(y=10, color='red', lw=1.2, ls='--', alpha=0.6, label='cgs=10')
        ax_cgs.axhline(y=5, color='#868e96', lw=0.8, ls=':', alpha=0.5)
        ax_cgs.axhline(y=20, color='#c92a2a', lw=0.8, ls=':', alpha=0.5)
        ax_cgs.text(0.01, 10.3, '10', fontsize=6, color='red', alpha=0.5)
        ax_cgs.text(0.01, 5.3, '5', fontsize=6, color='#868e96', alpha=0.5)
        ax_cgs.text(0.01, 20.3, '20', fontsize=6, color='#c92a2a', alpha=0.5)
        ax_cgs.plot(x, cgs_vals, 'b-o', lw=2, ms=4, alpha=0.7)
        
        ax_cgs.set_ylim(cgs_min - cgs_pad, cgs_max + cgs_pad)
        ax_cgs.set_xticks(range(len(tdays)))
        ax_cgs.set_xticklabels([d[4:] for d in tdays], fontsize=8)
        ax_cgs.legend(fontsize=8, loc='upper left')
        ax_cgs.set_ylabel('cgs%', fontsize=11, fontweight='bold')
        ax_cgs.grid(True, alpha=0.15, axis='y')
        ax_cgs.axhline(y=0, color='black', lw=0.5)
    else:
        ax_cgs.axis('off')
    
    # Chip distribution chart for latest day
    ax3 = fig.add_subplot(gs[1, 1])
    p_l, pc_l = chip_data[tdays[-1]]
    if len(p_l) > 0 and len(pc_l) > 0:
        price_lo = min(lows) * 0.85
        price_hi = max(highs) * 1.15
        mask = (p_l >= price_lo) & (p_l <= price_hi)
        p_f = p_l[mask]
        pc_f = pc_l[mask]
        if len(p_f) > 0:
            bar_h = max(0.02 * (max(p_f) - min(p_f)), 0.05)
            ax3.barh(p_f, pc_f, height=bar_h, color="#3498db", alpha=0.7, edgecolor="#2980b9", linewidth=0.3)
            close = closes[-1]
            ax3.axhline(y=close, color="#e74c3c", lw=2, ls="--", alpha=0.8, label="现价 " + format(close, ".2f"))
            wac_v = perf_data[tdays[-1]][1] if tdays[-1] in perf_data else 0
            if wac_v and price_lo <= wac_v <= price_hi:
                ax3.axhline(y=wac_v, color="#f39c12", lw=1.5, ls=":", alpha=0.7, label="均成本 " + format(wac_v, ".2f"))
            cum_pct = np.cumsum(pc_f)
            total_pct = cum_pct[-1]
            if total_pct > 0:
                cum_norm = cum_pct / total_pct
                lo_idx = np.searchsorted(cum_norm, 0.25)
                hi_idx = np.searchsorted(cum_norm, 0.75)
                lo_price = p_f[min(lo_idx, len(p_f)-1)]
                hi_price = p_f[min(hi_idx, len(p_f)-1)]
                ax3.axhspan(lo_price, hi_price, alpha=0.12, color="#2ecc71")
                zone_label = "50%筹码 " + format(lo_price, ".1f") + "-" + format(hi_price, ".1f")
                ax3.text(0.98, (lo_price + hi_price) / 2, zone_label,
                        transform=ax3.get_yaxis_transform(), fontsize=7, ha="right", va="center", color="#27ae60", alpha=0.8)
            ax3.set_ylim(price_lo, price_hi)
            ax3.invert_xaxis()
            ax3.set_xlabel("筹码占比 %", fontsize=9)
            ax3.legend(fontsize=8, loc="upper left")
            ax3.set_title(tdays[-1] + " 筹码分布", fontsize=11, fontweight="bold")
            ax3.grid(True, alpha=0.2, axis="x")
            ax3.yaxis.tick_right()
            ax3.yaxis.set_label_position("right")
        else:
            ax3.axis("off")
    else:
        ax3.axis("off")
    plt.subplots_adjust(left=0.07, right=0.97, top=0.94, bottom=0.07)
    out = ts_code.replace(".", "_") + "_trend.png"
    plt.savefig(out, dpi=150, bbox_inches="tight")
    plt.close()
    return out

if __name__ == "__main__":
    code = sys.argv[1] if len(sys.argv) > 1 else "600522.SH"
    days = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    f = draw_chart(code, days)
    print("Saved: " + os.path.abspath(f))

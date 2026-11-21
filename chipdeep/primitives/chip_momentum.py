"""chip_momentum.py — 11帧/6帧筹码迁移分析 v1.0.0"""
import numpy as np

from chipdeep.config.params import TECH_CHIPS

# ── 模式枚举 ──
PATTERNS = {
    'accumulate':  'build',       # 主力建仓
    'drive_up':    'surge',       # 强势拉升
    'distribute':  'distribute',  # 高位派发
    'swap':        'swap',        # 横盘换手
    'wash':        'wash',        # 浮筹清除
    'none':        'none',        # 无信号
}
LABELS = {
    'accumulate': '主力建仓', 'drive_up': '强势拉升',
    'distribute': '高位派发', 'swap': '横盘换手',
    'wash': '浮筹清除', 'none': '无信号',
}

# ── 特征提取 ──
def extract_trajectory(bp_frames, bins, close_prices):
    """从多帧筹码分布提取轨迹特征.
    
    bp_frames: list of np.array, 每帧筹码分布直方图 [T-n, ..., T]
    bins: np.array, 价格网格
    close_prices: list of float, 每帧收盘价
    返回: dict of trajectory arrays
    """
    n = len(bp_frames)
    peak_price = np.zeros(n)
    peak_conc = np.zeros(n)
    wac = np.zeros(n)
    width = np.zeros(n)
    skew = np.zeros(n)
    
    for i, bp in enumerate(bp_frames):
        # argmax-neighborhood top-3 centroid (handles double-peak)
        n_bins = len(bp)
        pk = int(np.argmax(bp))
        lo = max(0, pk - 2)
        hi = min(n_bins, pk + 3)  # ±2 bins = 5-bin window
        neighbors = list(range(lo, hi))
        top3 = sorted(neighbors, key=lambda j: bp[j])[-3:]
        if bp[top3].sum() > 0:
            peak_price[i] = np.average(bins[top3], weights=bp[top3])
        else:
            peak_price[i] = bins[pk]
        peak_conc[i] = bp[top3].sum() / 3  # avg concentration of top 3 bins
        
        # 加权平均成本
        total_pct = np.sum(bp)
        if total_pct > 0:
            wac[i] = np.sum(bins[:len(bp)] * bp) / total_pct
        else:
            wac[i] = close_prices[i] if i < len(close_prices) else 0
            continue  # skip width/skew for empty frames
        
        # 90% 筹码宽度
        cum = np.cumsum(bp)
        p5 = bins[np.searchsorted(cum, 5)]
        p95 = bins[np.searchsorted(cum, 95)]
        width[i] = p95 - p5
        
        # 偏度
        _v = bins[:len(bp)]; _w = bp
        _m = np.average(_v, weights=_w) if _w.sum() > 0 else 0
        _var = np.average((_v - _m)**2, weights=_w) if _w.sum() > 0 else 0
        _std = np.sqrt(_var) if _var > 0 else 1
        skew[i] = (peak_price[i] - wac[i]) / _std if _std > 0 else 0
    
    return {
        'peak_price': peak_price,
        'peak_conc': peak_conc,
        'wac': wac,
        'width': width,
        'skew': skew,
    }

def _slope(arr):
    """线性回归斜率（2 点差值归一化）"""
    if len(arr) < 2: return 0
    return (arr[-1] - arr[0]) / max(abs(arr[0]), 0.01)

def _slope_window(arr):
    """近 N 天斜率"""
    if len(arr) < 2: return 0
    return arr[-1] / max(arr[0], 0.01) - 1

# ── 模式分类 ──
def classify_pattern(traj, horizon=10, thresholds=None):
    """基于轨迹特征识别主力操盘模式.

    traj: extract_trajectory() 返回的字典
    horizon: **不参与计算**，仅标注窗口（10=11 帧 / 5=6 帧）；分类由帧序列长度决定
    thresholds: 阈值覆盖映射；None 时使用唯一权威
        `chipdeep.config.params.TECH_CHIPS`。

    注（v3.0）：原实现在此函数内自带一份默认字典，又对同一参数用
    `.get("w_wide_acc", 1.3)` 兜底 —— 同一参数**两个默认值**（2.0 / 1.3）。
    现改为「单一权威 + 调用方局部覆盖」，部分键的 dict 也安全。
    返回: pattern_key
    """
    _t = TECH_CHIPS.as_dict()
    if thresholds:
        _t.update(thresholds)
    p_slope = _slope_window(traj['peak_price'])
    cgs = _slope_window(traj['wac'])  # 10日WAC变化率 = 成本移速
    w_wide = traj['width'][-1] / max(traj['width'][0], 0.01)

    _drv_slope = _t["drive_up_slope"]
    _peak_roc = _t["peak_roc"]
    _swap_slope = _t["swap_slope"]
    _w_drive = _t["w_wide_drive"]
    _w_acc = _t["w_wide_acc"]
    _w_wash = _t["w_wide_wash"]

    # 检测高位派发: 先涨后跌（阈值原先硬编码在此，现纳入 params 以便池级调参）
    mid = len(traj['peak_price']) // 2
    p_first_half = _slope(traj['peak_price'][:mid+1])
    p_second_half = _slope(traj['peak_price'][mid:])
    if (p_first_half > _t["dist_first_half_slope"]
            and p_second_half < _t["dist_second_half_slope"]
            and w_wide > _t["dist_w_wide"]):
        return 'distribute'
    
    # 浮筹清除: 成本不动 + 宽度收缩
    if w_wide < _w_wash:
        return 'wash'
    
    # 强势拉升: 峰快速上移 + 宽度扩大
    if p_slope > _drv_slope and (w_wide > _w_drive or (w_wide >= 0.85 and w_wide <= 1.15)):
        return 'drive_up'
    
    # 主力建仓: 峰上移 + 成本上移 + 宽度稳定
    if p_slope > _peak_roc and w_wide < _w_acc:
        return 'accumulate'
    
    # 横盘换手: 峰不动 + 宽度大扩
    if abs(p_slope) < _swap_slope and w_wide > _w_drive:
        return 'swap'
    
    return 'none'

# ── 强度计算 ──
def calc_intensity(traj):
    """计算主力动作强度 (0-4).
    
    intensity = f(peak_shift, width_change)
    两维各贡献 0-4，取较大者
    """
    p_shift = abs(traj['peak_price'][-1] / max(traj['peak_price'][0], 0.01) - 1)
    w_change = abs(traj['width'][-1] / max(traj['width'][0], 0.01) - 1)
    
    # 峰位移强度
    if p_shift > 0.10: pi = 4
    elif p_shift > 0.05: pi = 3
    elif p_shift > 0.03: pi = 2
    elif p_shift > 0.01: pi = 1
    else: pi = 0
    
    # 宽度变化强度
    if w_change > 1.0: wi = 4
    elif w_change > 0.5: wi = 3
    elif w_change > 0.3: wi = 2
    elif w_change > 0.1: wi = 1
    else: wi = 0
    
    return max(pi, wi)

# ── 置信度计算 ──
def calc_confidence(pattern, intensity):
    """计算模式匹配置信度."""
    if pattern == 'none': return '低'
    if intensity >= 3: return '高'
    if intensity >= 2: return '中'
    return '低'

# ── 方向判断 ──
def calc_direction(pattern, traj):
    """综合判断方向."""
    dir_map = {'accumulate': '↑向上', 'drive_up': '↑向上', 'distribute': '↓向下', 'swap': '—', 'wash': '↑向上', 'none': '—'}
    return dir_map.get(pattern, '—')

# ── 主入口 ──
def analyze_chip_momentum(bp_frames, bins, close_prices, horizon=10, thresholds=None):
    """11帧/6帧筹码迁移分析主入口.
    
    bp_frames: [bp[T-n], ..., bp[T]] 筹码分布直方图列表
    bins: 价格网格
    close_prices: 收盘价列表
    horizon: 10 或 5
    
    返回:
    {
        'pattern': str, 'label': str,
        'intensity': int, 'direction': str,
        'confidence': str,
        'trajectory': {...}  # 原始轨迹数据
    }
    """
    traj = extract_trajectory(bp_frames, bins, close_prices)
    pattern = classify_pattern(traj, horizon, thresholds)
    # Export trajectory metrics for threshold optimization
    _calc_p_slope = traj['peak_price'][-1] / max(traj['peak_price'][0], 0.01) - 1
    _calc_cgs = traj['wac'][-1] / max(traj['wac'][0], 0.01) - 1
    _calc_w_wide = traj['width'][-1] / max(traj['width'][0], 0.01)
    intensity = calc_intensity(traj)
    confidence = calc_confidence(pattern, intensity)
    direction = calc_direction(pattern, traj)
    
    return {
        'pattern': pattern,
        'label': LABELS.get(pattern, '无信号'),
        'intensity': intensity,
        'direction': direction,
        'confidence': confidence,
        'p_slope': round(_calc_p_slope, 4), 'w_wide': round(_calc_w_wide, 3), 'cgs_chip': round(_calc_cgs, 4),
        'trajectory': {
            'peak_price': [round(float(v), 2) for v in traj['peak_price']],
            'wac': [round(float(v), 2) for v in traj['wac']],
            'width': [round(float(v), 2) for v in traj['width']],
        }
    }


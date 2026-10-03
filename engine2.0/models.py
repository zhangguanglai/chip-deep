"""chip-deep 返回值契约（v2.9）

为什么用 TypedDict 而不是运行时 dataclass？
------------------------------------------
`analyze()/analyze_one()` 的返回值被多个下游模块以 **dict 接口**消费：
    report.py / gen_batch_report.py / intraday.py / price_trend_chart.py /
    db_writer.py / run_daily.py / core.verify()

且 `analyze_one()` 会**动态追加**键（fused_signal / fused_note / short_aux / engine_version）。

若改为运行时 dataclass：
  · 需同步改写全部下游的 `.get()` / `[]` 访问（破坏面大、回归风险高）
  · 会阻断动态追加（除非放开任意属性，失去 dataclass 的意义）

**TypedDict 提供等价的静态类型收益**（IDE 补全、mypy 校验字段名与类型），
而**运行时仍是普通 dict** —— 零破坏、零风险。这是渐进式类型化的标准做法。

字段全集来源
------------
`analyze()` 的返回 dict（86 个唯一键）+ `analyze_one()` 追加（4 键）= **90 键**，
由 tests/test_contract.py 在「静态（CI 可跑）」与「运行时（需 DB）」两个层面校验，
防止字段漂移。
"""
from typing import Any, Dict, List, Optional, TypedDict


class SignalResult(TypedDict, total=False):
    """analyze()/analyze_one() 的返回契约。

    total=False：异常路径（`{"ts_code":..., "error":...}`）不会包含全部字段。
    实际成功返回的必备字段见 REQUIRED_FIELDS。
    """

    # ── 标识 / 窗口 ──────────────────────────────────────────
    ts_code: str
    name: str
    data_date: str
    window_days: int
    engine_version: str

    # ── 价格 ────────────────────────────────────────────────
    price: float
    recent_high: float
    peak_now_price: float
    peak_10d_price: float
    weight_avg: float

    # ── 筹码动能核心 ────────────────────────────────────────
    stars: int
    stars_str: str
    cgs: float
    cgs_short: float
    cgs_direction: str
    cgs_tier: str
    cgs_peak: str
    cgs_price_divergence: bool
    wr: int
    wr_now: int
    wr_delta_3d: float
    wr_surge: str
    chip_divergence: float
    ci_w: float
    ci_note: str
    ci_handover: bool

    # ── D1 模式（短线） ─────────────────────────────────────
    D1: int
    D1_dir: str
    D1_pattern: str
    D1_label: str
    D1_intensity: int
    D1_confidence: str
    D1_1d: float
    D1_5d: int
    D1_5d_pattern: str
    D1_5d_label: str
    D1_5d_intensity: int
    D1_5d_confidence: str
    D1_5d_dir: str
    d1_p_slope: float
    d1_w_wide: float
    d1_cgs_chip: float

    # ── D2 / D3 / D7 分项 ───────────────────────────────────
    D2: float
    D3: float
    D3_label: str
    D7: float
    D7_label: str
    D7_override_note: str

    # ── 迁移 / BLR / 波段结构 ───────────────────────────────
    mig_str: float
    mig_str_5d: float
    mig_speed: float
    mig_up: bool
    mig_up_5d: bool
    mig_label: str
    BLR: int
    BLR_5d: int
    blr: int
    blrc: float
    blr_weak: str
    struct: str
    struct_short: str
    struct_warning: str
    cap_short: int
    fast_decline: bool

    # ── 主力信心 ────────────────────────────────────────────
    mf_confidence: float
    mf_level: str
    mf_hhi: float
    mf_blr_div: float
    mf_pv_ratio: float
    mf_evidence: List[str]

    # ── 市场环境 / 换手 / 量比 ──────────────────────────────
    regime_5d: float
    vol_ratio: float
    turnover_5d: float
    turnover_today: float
    turnover_chg: float
    price_chg_5d: float

    # ── 增强标签 ────────────────────────────────────────────
    fresh_5: bool
    crash_day: bool
    boost_tag: Optional[str]
    os: float
    os_tag: str
    V_detected: bool

    # ── 内部 / 诊断（下划线前缀，仅供调试与报告细节） ────────
    _volumes: List[float]
    _d_today: str
    _pool_id: str
    _peak_fracture: bool
    _peak_fracture_pct: float

    # ── analyze_one() 追加 ──────────────────────────────────
    fused_signal: str
    fused_note: str
    short_aux: Dict[str, Any]

    # ── 异常路径 ────────────────────────────────────────────
    error: str


# 成功返回时**必须存在**的字段（用于契约测试，防止关键字段被误删）
REQUIRED_FIELDS = frozenset({
    "ts_code", "data_date", "price", "stars", "cgs", "wr",
    "D1_pattern", "regime_5d",
})

# 允许为 None 的字段
NULLABLE_FIELDS = frozenset({"boost_tag", "error"})

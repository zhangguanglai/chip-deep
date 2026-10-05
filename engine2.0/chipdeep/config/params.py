"""chip-deep 命名参数唯一权威（v3.0 · 步3 配置收敛）

为什么需要本模块
----------------
重构前同一批参数散落在**三处**，且已出现"同一参数两个默认值"的实际冲突：

1. `engine/core.py` 的 `C` 字典（20 个在用参数 + 3 个死参数）
2. `primitives/chip_momentum.py::classify_pattern` 的默认阈值字典
   —— 该函数同时用 `thresholds.get("w_wide_acc", 1.3)` 兜底，
   于是 `w_wide_acc` 存在 **2.0（字典）与 1.3（兜底）两个默认值**；
   实测科技池走字典分支取 2.0，`1.3` 从未生效（死分支，已删除）。
3. `engine/core.py` 内联的医疗池阈值字典（6 个键）

依存方向
--------
本模块是**叶子层**：只依赖标准库，不导入项目内任何其它模块。
因此 primitives / engine / apps 均可安全导入它，不构成循环依赖。
"""
from dataclasses import asdict, dataclass, replace

__all__ = [
    "ChipThresholds", "TECH_CHIPS", "MEDICAL_CHIPS", "Params", "PARAMS",
    "chips_for_pool",
]


@dataclass(frozen=True)
class ChipThresholds:
    """`analyze_chip_momentum` 的模式分类阈值（可被池覆盖）。"""

    drive_up_slope: float = 0.10
    peak_roc: float = 0.03
    swap_slope: float = 0.02
    w_wide_drive: float = 1.5
    w_wide_acc: float = 2.0
    w_wide_wash: float = 0.85
    # 高位派发判定（原为 chip_momentum 内的硬编码，现纳入参数以便审计）
    dist_first_half_slope: float = 0.03
    dist_second_half_slope: float = -0.02
    dist_w_wide: float = 1.3

    def as_dict(self):
        """转成 `analyze_chip_momentum(thresholds=...)` 需要的映射。"""
        return asdict(self)


# 科技池：与重构前 `ChipThresholds()` 的字典默认值逐值一致（w_wide_acc=2.0）
TECH_CHIPS = ChipThresholds()

# 医疗池：与重构前 core.py:341 的内联字典逐值一致
MEDICAL_CHIPS = ChipThresholds(
    drive_up_slope=0.08, peak_roc=0.01, swap_slope=0.02,
    w_wide_drive=1.3, w_wide_acc=3.0, w_wide_wash=0.95,
)


@dataclass(frozen=True)
class Params:
    """引擎级标量参数（原 `core.py` 的 `C` 字典，键名改为小写下划线）。"""

    # 筹码迁移强度
    d1_migration_strong: float = 15
    d1_migration_mild: float = 5
    d1_down_strength: float = 10
    # 集中度分箱阈值（按股价高低两套）
    ci_k_high_low_price: float = 2
    ci_k_mid_low_price: float = 6
    ci_k_high: float = 3
    ci_k_mid: float = 8
    # 获利盘分档
    wr_warm: float = 60
    wr_balanced: float = 40
    wr_cold: float = 20
    # 筹码集中度变化率分档
    cgs_steep: float = 10
    cgs_moderate: float = 3
    cgs_crash: float = -5
    # 乖离率
    os_overheat: float = 15
    os_price_crash: float = -25
    # 量比
    vol_surge: float = 2.0
    vol_normal: float = 0.70
    # V 底反转检测
    v_divergence_pct: float = 5
    v_mig_str_5d: float = 15
    v_vol_ratio: float = 1.2

    chips: ChipThresholds = TECH_CHIPS

    def chips_dict(self):
        return self.chips.as_dict()


# 全池共用默认值（科技池分支）
PARAMS = Params()

# 医疗池：参数与阈值均按池覆盖
MEDICAL_PARAMS = replace(PARAMS, chips=MEDICAL_CHIPS)

_BY_POOL = {"tech": PARAMS, "medical": MEDICAL_PARAMS}


def chips_for_pool(pool_id):
    """池名 → 该池筹码阈值映射（未知池回退科技池）。"""
    return _BY_POOL.get(pool_id, PARAMS).chips_dict()


def params_for_pool(pool_id):
    """池名 → 该池 Params 实例（未知池回退科技池）。"""
    return _BY_POOL.get(pool_id, PARAMS)

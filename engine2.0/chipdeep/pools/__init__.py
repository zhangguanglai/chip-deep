"""
pools/ — 多股票池支持

v2.9.1: 池**配置**已全部统一到 configs/（configs/tech.py / configs/medical.py），
        本包只保留池专属**逻辑**（动量计算）。原先的 pools/config_medical.py
        与 config.toml 的 [pools.medical] 段已删除（双入口 + 死配置）。
"""
from chipdeep.pools import medical_momentum

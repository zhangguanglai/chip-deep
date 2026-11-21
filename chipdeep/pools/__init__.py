"""
pools/ — 多股票池支持

v2.9.1: 池**配置**已全部统一到 `chipdeep/config/`（tech.py / medical.py），
        本包只保留池专属**逻辑**（动量计算）。原先的 pools/config_medical.py
        与 config.toml 的 [pools.medical] 段已删除（双入口 + 死配置）。

v3.0.0: 修正导出 —— 原写法 `from chipdeep.pools import medical_momentum` 绑定的是
        **子模块**而非函数（实测 `callable(...) is False`），任何
        `from chipdeep.pools import medical_momentum` 都会拿到模块对象。
"""
from chipdeep.pools.medical_momentum import medical_momentum

__all__ = ["medical_momentum"]

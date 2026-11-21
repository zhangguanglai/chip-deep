"""单一版本号权威（v3.0）

背景：版本号此前在 6 处互不一致——
  README "v2.9.1" · architecture 头部 "v2.9" · architecture §〇 "v2.9.2" ·
  根 wrapper "v2.9.2" · `core.VERSION = "v1.0.0"` · `config.toml [engine].version = "v8.3.4"`。

本模块是**唯一**来源：任何需要展示版本的地方都从这里取。
本模块为叶子模块（无任何项目内导入），不构成循环依赖。
"""

__version__ = "3.0.0"

# 供 `chipdeep.engine.core.VERSION` 等历史引用点使用（同一对象）
VERSION = __version__

"""chip-deep 分析引擎包入口（**惰性门面**，v3.0 · 步2）

为什么是惰性门面
----------------
v2.9 的 `__init__.py` 在模块级 `from chipdeep.engine.core import ...`，而 core 又在
模块级构造 Tushare 客户端（`ts.pro_api(token)`，token 为空即抛异常）。
后果：**导入包内任何东西都要先初始化网络客户端**，于是

  * `import chipdeep.paths`（纯路径常量）也会失败；
  * 需要凭据才能跑测试（`test_star_rules` 20 项、`test_contract` 5 项直接收集失败），
    与 README"仅标准库、无需凭据"的声明矛盾。

现在：`import chipdeep` 不做任何 IO/网络/DB；属性访问时才按需导入（PEP 562）。
`_EXPORTS` 是显式映射表，供静态守卫断言"导出的符号真实存在"（tests/test_guards.py）。
"""
from chipdeep.version import VERSION, __version__          # noqa: F401  (lazy 地重导出)

# 导出名 -> (模块路径, 模块内符号名)
_EXPORTS = {
    "analyze": ("chipdeep.engine.core", "analyze"),
    "analyze_one": ("chipdeep.engine.core", "analyze_one"),
    "VERSION": ("chipdeep.version", "VERSION"),
    "verify": ("chipdeep.engine.core", "verify"),
    "format_full_report": ("chipdeep.apps.report", "format_full_report"),
    "market_momentum": ("chipdeep.primitives.market_momentum", "_market_momentum"),
}

__all__ = sorted(_EXPORTS)


def __getattr__(name):
    """PEP 562：按需导入导出符号（导入本包不产生任何副作用）。"""
    try:
        modname, attr = _EXPORTS[name]
    except KeyError:
        raise AttributeError(
            "module %r has no attribute %r" % (__name__, name)) from None
    import importlib
    return getattr(importlib.import_module(modname), attr)


def __dir__():
    return sorted(set(globals()) | set(__all__))

"""provider.py — 全局数据 Provider 单例（**惰性构造**，v2.0.0 · 步2）

修复的两个缺陷
--------------
1. **导入期副作用**：`core.py` 曾在模块级执行 `pro = get_provider()`，
   而 provider 构造会 `ts.pro_api(token)` —— token 为空时直接抛
   `Exception('api init error.')`。后果：`import chipdeep.anything` 都会失败，
   26/40 项测试在无凭据环境**无法运行**（README 声称"无需凭据"）。
   现在构造推迟到**首次真正调用**，导入零副作用。
2. **静默降级**：原兜底 `except Exception` 吞掉原因、用无 `timeout` 的
   `ts.pro_api` 永久缓存 —— 一次瞬时失败即静默关闭整个缓存层。
   现在记录原因、补 `timeout`，并提供 `reset_provider()` 供重试/测试。
"""
import logging
import os
import threading

__all__ = ["get_provider", "reset_provider", "DEFAULT_TIMEOUT"]

log = logging.getLogger(__name__)

_lock = threading.Lock()
_provider = None
DEFAULT_TIMEOUT = 15


def _build():
    """优先构造 cache-first 的本地 provider；失败则降级并**留痕**。"""
    try:
        from chipdeep.storage.raw_data import TushareLocalProvider
        return TushareLocalProvider()
    except Exception as exc:            # noqa: BLE001 - 需降级，但绝不静默
        log.warning("本地 Provider 不可用（%s: %s），降级为直连 tushare（无本地缓存）",
                    type(exc).__name__, exc)
        import tushare as ts
        return ts.pro_api(os.environ.get('TUSHARE_TOKEN', ''), timeout=DEFAULT_TIMEOUT)


def get_provider():
    """取 Provider 单例（首次调用时才构造）。"""
    global _provider
    with _lock:
        if _provider is None:
            _provider = _build()
        return _provider


def reset_provider():
    """丢弃单例（测试或需重试时使用）。返回是否丢弃了实例。"""
    global _provider
    with _lock:
        had = _provider is not None
        _provider = None
        return had

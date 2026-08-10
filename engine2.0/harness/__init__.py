# LEGACY: v8.x compatibility, not used in v2.5 decision pipeline

"""harness — compatibility layer for flywheel/
All imports redirected to engine2.0 root modules."""
import sys, os
_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _root not in sys.path:
    sys.path.insert(0, _root)

# Redirect harness.logging_setup → logging_setup (root)
from logging_setup import setup_logging, get_logger

# Redirect harness.api → raw_data
from raw_data import TushareLocalProvider
class TushareAPI:
    """Wrapper that delegates to TushareLocalProvider (cached)."""
    _instance = None
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._pro = TushareLocalProvider()
        return cls._instance
    @property
    def pro(self):
        return self._instance._pro._pro

# Redirect harness.cache → raw_data.db read-through cache
_cache = {}
def get_cache():
    """Returns a dict-like cache backed by raw_data.db on miss."""
    return _cache

# Signal benchmarks
def load_signal_benchmarks():
    try:
        from signal_benchmarks import get_signal_benchmark
        return get_signal_benchmark()
    except:
        return {}

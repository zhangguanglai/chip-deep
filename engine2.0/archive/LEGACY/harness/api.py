"""harness.api — TushareAPI wrapper using raw_data.py TushareLocalProvider"""
import sys, os
_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _root not in sys.path:
    sys.path.insert(0, _root)
from raw_data import TushareLocalProvider
class TushareAPI:
    _instance = None
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._pro = TushareLocalProvider()
        return cls._instance
    @property
    def pro(self):
        return self._instance._pro._pro

"""provider.py — 全局数据Provider单例 v1.0.0"""
_provider = None

def get_provider():
    global _provider
    if _provider is None:
        try:
            from chipdeep.storage.raw_data import TushareLocalProvider
            _provider = TushareLocalProvider()
        except Exception:
            import tushare as ts, os
            _provider = ts.pro_api(os.environ.get('TUSHARE_TOKEN', ''))
    return _provider

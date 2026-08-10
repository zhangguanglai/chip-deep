"""harness.cache — in-memory cache (raw_data.db handles persistence)"""
_cache = {}
def get_cache():
    return _cache

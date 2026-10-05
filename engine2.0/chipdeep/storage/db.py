"""数据库连接 / 事务 / 建库入口（v3.0 · 步1）

为什么需要
---------
1. **建库不可复现**：`predictions` 表全仓无人创建、`raw_turnover` 漏建，
   全新环境必然失败或静默降级（见 schema.py 说明）。
2. **每调用一次建一次连接并跑一遍 DDL**：`raw_data._get_db()` 每次连接都执行
   5×`CREATE TABLE` + 2×`PRAGMA` + `commit`。`analyze()` 每标的约调用 provider
   20 次 → 171 只/日 ≈ 3,400 次连接 / 16,800 条 DDL（O-1）。
3. **写入不原子**：`run_daily` 先 commit 删除整天、再每 50 条 commit，
   Ctrl+C 即留下已提交的半日数据（P1-16）。

本模块提供唯一入口，并明确两条纪律：
  * 一律用 `db.raw()` / `db.predictions(pool)` 取连接，**不要自己 sqlite3.connect**；
  * 写多行一律用 `with db.transaction(con):`，不要散落 `commit()`。

索引策略（重要）
----------------
`ensure_schema()` 默认只建**表**（幂等、廉价）。`CREATE INDEX` 单独由
`with_indexes=True` 控制——因为给 1.6 GB / 16.3M 行的 `raw_chips` 建索引
会真实耗时并增大文件，不能在"读一次数据"的路径上意外触发。
显式启用：`python -m chipdeep.tools.init_db --indexes`
"""
import logging
import os
import sqlite3
import threading
from contextlib import contextmanager

from chipdeep.paths import RAW_DB, pool_db
from chipdeep.storage import schema as _schema

__all__ = ["connect", "raw", "predictions", "transaction", "close_all",
           "init", "connection_info", "pool_db"]

log = logging.getLogger(__name__)

_LOCK = threading.RLock()
_CONNS = {}
_SCHEMA_READY = set()


def _kind_for(path):
    base = os.path.basename(path)
    if base == "raw_data.db":
        return "raw"
    if base in ("tech.db", "medical.db"):
        return "predictions"
    return None


def connect(path, kind=None, create=True, with_indexes=False):
    """取（并缓存）一个连接。同一路径在进程内只有一个连接。

    path     : 数据库绝对路径
    kind     : 'raw' / 'predictions'；None 则按文件名推断
    create   : False 时库文件不存在则抛 FileNotFoundError（读路径建议 False）
    """
    key = os.path.abspath(str(path))
    kind = kind or _kind_for(key)
    with _LOCK:
        con = _CONNS.get(key)
        if con is None:
            if not os.path.exists(key):
                if not create:
                    raise FileNotFoundError(
                        "数据库不存在: %s（先运行 python -m chipdeep.tools.init_db）" % key)
                os.makedirs(os.path.dirname(key), exist_ok=True)
                log.info("新建数据库 %s", key)
            con = sqlite3.connect(key, isolation_level=None, timeout=30)
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA busy_timeout=5000")
            con.execute("PRAGMA synchronous=NORMAL")
            _CONNS[key] = con
        if kind and (key, with_indexes) not in _SCHEMA_READY:
            _schema.ensure(con, kind, with_indexes=with_indexes)
            _SCHEMA_READY.add((key, with_indexes))
        return con


def raw(create=True):
    """raw_data.db（两池共用的 Tushare 缓存层）连接。"""
    return connect(RAW_DB, kind="raw", create=create)


def predictions(pool, create=True):
    """池名 → 该池 predictions 库连接（'tech' → data/tech.db）。"""
    return connect(pool_db(pool), kind="predictions", create=create)


@contextmanager
def transaction(con):
    """显式事务：BEGIN IMMEDIATE / COMMIT，异常则 ROLLBACK。

    用法::

        with db.transaction(con):
            con.execute(...)
            con.execute(...)
    """
    con.execute("BEGIN IMMEDIATE")
    try:
        yield con
    except BaseException:
        con.execute("ROLLBACK")
        raise
    else:
        con.execute("COMMIT")


def connection_info():
    """诊断用：当前缓存了哪些连接。"""
    return {k: {"open": True} for k in sorted(_CONNS)}


def close_all():
    """关闭所有缓存连接（进程退出/测试清理用）。"""
    with _LOCK:
        for con in _CONNS.values():
            try:
                con.close()
            except sqlite3.Error:
                pass
        _CONNS.clear()
        _SCHEMA_READY.clear()


def init(pools=("tech", "medical"), with_raw=True, with_indexes=False):
    """建库入口：确保所有库与其 schema 存在。返回 {库路径: 语句数}。

    这是"全新环境可复现"的唯一保证点：跑一次本函数，6 张 raw 表 +
    两池 predictions（52 列）就都在了。
    """
    report = {}
    if with_raw:
        con = raw(create=True)
        report[RAW_DB] = _schema.ensure(con, "raw", with_indexes=with_indexes)
    for p in pools:
        con = predictions(p, create=True)
        report[pool_db(p)] = _schema.ensure(con, "predictions", with_indexes=with_indexes)
    return report

"""统一路径解析 —— 单点定义，消除各模块重复的 dirname(__file__) 推导。

背景（为什么需要这个模块）
--------------------------
v2.9.2 重构前，**35+ 处**代码各自用 `os.path.dirname(__file__)` 推导 data/ 路径。
这套做法有两个致命问题：

1. **文件移动即失效**：目录深度一变，所有推导都算错；
2. **失效是静默的**：路径拼接只是字符串运算，不会报错 ——
   本项目曾因此让 `turnover_today` **长期为 0**，且被裸 except 掩盖，数月未被发现。

本模块是项目内**唯一的路径权威**。任何模块需要路径时，从这里导入，不要自己推导。

用法
----
    from chipdeep.paths import (
        DATA_DIR, RAW_DB, TECH_DB, MEDICAL_DB, CONFIG_TOML, pool_db,
    )

    con = sqlite3.connect(RAW_DB)
    con = sqlite3.connect(TECH_DB)       # 等价于 pool_db('tech')
    con = sqlite3.connect(MEDICAL_DB)    # 等价于 pool_db('medical')
"""
import os

# chipdeep/ 的父目录 = 项目根（仓库根）
PKG_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(PKG_DIR)

DATA_DIR = os.path.join(ROOT, 'data')
SCHEMA_DIR = os.path.join(ROOT, 'schema')
DOCS_DIR = os.path.join(ROOT, 'docs')
CONFIG_TOML = os.path.join(ROOT, 'config.toml')

RAW_DB = os.path.join(DATA_DIR, 'raw_data.db')


def pool_db(pool):
    """池名 → 该池 predictions 数据库路径（'tech' → data/tech.db）。"""
    return os.path.join(DATA_DIR, '%s.db' % pool)


# 两个池的 predictions 库路径常量。与 pool_db('tech') / pool_db('medical') 完全等价，
# 只是让调用方可以显式导入、而不必在每个模块里再写一次池名字符串（TASK-0003）。
TECH_DB = pool_db('tech')
MEDICAL_DB = pool_db('medical')

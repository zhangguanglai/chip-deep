"""DDL 单一权威执行器（v3.0 · 步1）

背景（为什么必须有这个模块）
--------------------------
重构前 DDL 存在**两份**且已漂移：

* `schema/raw_data.sql`、`schema/predictions.sql` —— 人工导出、**无任何代码执行**；
* `storage/raw_data.py::_get_db()` —— 内联 5 条 `CREATE TABLE`，**漏了 raw_turnover**。

后果：按代码重建的库里没有 `raw_turnover`，而 `core._read_turnover` 会查询它，
异常被 `except Exception: pass` 吞掉 → `turnover_today/5d/chg` 静默为 0
（即 paths.py 记载的历史事故）。同时 `predictions` 表**全仓无人创建**，
全新环境跑 `run_daily` 必然 "no such table"。

本模块把 `schema/*.sql` 变成**被执行**的唯一权威，并提供：
  * `ensure(con, kind)`  幂等建表；
  * `expected_columns(kind)` / `diff(con, kind)`  让"schema 漂移"可被断言（原先不可检测）；
  * `migrations()` 轻量迁移加载（按文件名记账，已应用则跳过）。

依存：仅 `chipdeep.paths`（叶子层）。
"""
import os
import re
import sqlite3

from chipdeep.paths import ROOT, SCHEMA_DIR

__all__ = [
    "KINDS", "schema_path", "statements", "expected_columns", "ensure",
    "actual_columns", "diff", "MIGRATIONS_DIR", "apply_migrations",
]

# kind -> schema 文件名
KINDS = {"raw": "raw_data.sql", "predictions": "predictions.sql"}

# 轻量迁移目录（不存在时 apply_migrations 返回空列表，安全）
MIGRATIONS_DIR = os.path.join(ROOT, "migrations")

_COMMENT_RE = re.compile(r"--[^\n]*")
# 兼容两种写法：单行 CREATE TABLE ...; 与多行 CREATE TABLE(\n ... \n);
# 注：body 内的 `PRIMARY KEY (a, b)` 含括号，用「最短匹配 + 必须紧跟分号」排除误截断。
_CREATE_RE = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)\s*\((.*?)\)\s*;",
    re.S | re.I,
)
_DDL_KEYWORDS = ("primary", "unique", "foreign", "check", "constraint")
# 本模块自身的基础设施表（不计入"多余表"）
_INFRA_TABLES = {"schema_migrations"}


def schema_path(kind):
    """kind -> schema/*.sql 绝对路径。"""
    try:
        return os.path.join(SCHEMA_DIR, KINDS[kind])
    except KeyError:
        raise ValueError("未知 schema 类型 %r（可选 %s）" % (kind, sorted(KINDS)))


def _read(kind):
    with open(schema_path(kind), encoding="utf-8") as fh:
        return fh.read()


def statements(kind):
    """把 schema 文件切成可执行语句（去注释、去空语句）。"""
    body = _COMMENT_RE.sub("", _read(kind))
    return [s.strip() for s in body.split(";") if s.strip()]


def _split_columns(body):
    """按顶层逗号切分 CREATE TABLE 体（括号内的逗号不切）。"""
    out, depth, cur = [], 0, ""
    for ch in body:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur)
    return [c.strip() for c in out if c.strip()]


def expected_columns(kind):
    """schema 文件声明的列名（**顺序即权威顺序**）。"""
    out = []
    for _, cols in _expected_tables(kind):
        out.extend(cols)
    return out


def _expected_tables(kind):
    """[(table, [column, ...]), ...]。"""
    body_all = _COMMENT_RE.sub("", _read(kind))
    tables = []
    for m in _CREATE_RE.finditer(body_all):
        table = m.group(1)
        cols = []
        for part in _split_columns(m.group(2)):
            first = part.split()[0].strip().strip('"[]`')
            if first.lower() in _DDL_KEYWORDS:
                continue
            cols.append(first)
        tables.append((table, cols))
    if not tables:
        raise ValueError("未从 %s 解析到任何 CREATE TABLE" % schema_path(kind))
    return tables


def expected_tables(kind):
    """kind -> {表名: [列名...]}。"""
    return dict(_expected_tables(kind))


def ensure(con, kind, with_indexes=False):
    """幂等执行 schema 文件中的 DDL。返回执行的语句数。

    with_indexes=False（默认）：只建**表**——幂等且廉价，可在每次连接时安全执行。
    with_indexes=True：连索引一起建。给 1.6 GB 的 raw_chips 建索引会真实耗时并
      增大文件，因此**只在显式建库时启用**（`python -m chipdeep.tools.init_db --indexes`）。
    """
    stmts = statements(kind)
    todo = [s for s in stmts
            if with_indexes or "CREATE INDEX" not in s.upper()]
    for s in todo:
        con.execute(s)
    return len(todo)


def actual_columns(con, table):
    return [r[1] for r in con.execute("PRAGMA table_info(%s)" % table)]


def table_exists(con, table):
    return con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone() is not None


def diff(con, kind):
    """schema 文件 vs 实际 DB 的差异（**双向**）。

    返回 dict: {'missing_tables': [...], 'extra_tables': [...],
                'missing_columns': {t: [...]}, 'extra_columns': {t: [...]},
                'order_mismatch': {t: (expected, actual)}}
    全空表示一致。

    `extra_tables`（v3.0.0 补）：原实现只看"声明了但库中没有"，因此
    `data/tech.db` 与 `data/medical.db` 里多出来的 `verification_history`
    表**永远不会被发现**（对抗性复核指出）。漂移检测必须是双向的。
    """
    out = {"missing_tables": [], "extra_tables": [], "missing_columns": {},
           "extra_columns": {}, "order_mismatch": {}}
    declared = set(expected_tables(kind))
    actual = {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    out["extra_tables"] = sorted(actual - declared - _INFRA_TABLES)
    for table, exp in expected_tables(kind).items():
        if not table_exists(con, table):
            out["missing_tables"].append(table)
            continue
        act = actual_columns(con, table)
        miss = [c for c in exp if c not in act]
        extra = [c for c in act if c not in exp]
        if miss:
            out["missing_columns"][table] = miss
        if extra:
            out["extra_columns"][table] = extra
        if not miss and not extra and act != exp:
            out["order_mismatch"][table] = (exp, act)
    return out


def is_consistent(con, kind):
    d = diff(con, kind)
    return not any(d.values())


def _ensure_migration_table(con):
    con.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations "
        "(name TEXT PRIMARY KEY, applied_at TEXT)"
    )


def apply_migrations(con, directory=None):
    """执行 migrations/*.sql（按文件名排序，已应用的跳过）。返回新应用的文件名列表。"""
    directory = directory or MIGRATIONS_DIR
    if not os.path.isdir(directory):
        return []
    _ensure_migration_table(con)
    applied = {r[0] for r in con.execute("SELECT name FROM schema_migrations")}
    done = []
    for fn in sorted(f for f in os.listdir(directory) if f.endswith(".sql")):
        if fn in applied:
            continue
        path = os.path.join(directory, fn)
        with open(path, encoding="utf-8") as fh:
            body = _COMMENT_RE.sub("", fh.read())
        for stmt in (s.strip() for s in body.split(";")):
            if stmt:
                con.execute(stmt)
        con.execute(
            "INSERT OR REPLACE INTO schema_migrations(name, applied_at) "
            "VALUES(?, datetime('now'))", (fn,))
        done.append(fn)
    return done

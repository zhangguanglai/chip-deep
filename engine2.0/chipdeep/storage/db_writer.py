"""predictions 表写入 —— 单一实现（v2.0.0 · 步1）

修复的核心缺陷（P0-1）
---------------------
v1.0.0 用 `INSERT OR REPLACE` 写 **38/52** 列。REPLACE 的语义是"冲突时先 DELETE
再 INSERT"，未列出的 14 列随即被置为 NULL —— 其中包括全部回测标签
（`correct5/chg5/correct10/chg10`）、`data_flag`、`fused_signal`、`short_aux_json` 等。
实测（临时副本复现）：对任一已有行执行一次 `insert_signal()`，
`correct5=1 / chg5=3.84 / correct10=1 / chg10=8.41` 全部变为 NULL。
再叠加 `run_daily` 扫描前先"删除整天"，**重扫任意历史日即摧毁该日标签**。
（v3.0.0 起标签可由 `chipdeep.storage.labels.refresh()` 重建；此前全仓无活跃实现，
仅 archive/LEGACY 有 T+5 版本 —— T+10 根本没有写入者。）

修复：改用 `ON CONFLICT(run_id) DO UPDATE SET col=excluded.col`，只更新本模块
**拥有的 38 列**，其余列保持原值不变。

列归属纪律（v2.0.0 新增）
------------------------
* 本模块**独占** `SIGNAL_COLUMNS`（38 列）；
* `chipdeep.storage.labels` **独占** `LABEL_COLUMNS`（4 列）。
任何一方都不得整行写入（REPLACE / 无列名 INSERT），否则会清空对方。

用法
----
    from chipdeep.storage.db_writer import insert_signal, sync_day
    insert_signal(db, code, day, result, regime, pool_name)
"""
import time

from chipdeep.primitives.models import SignalResult

__all__ = ["SIGNAL_COLUMNS", "COLUMNS", "insert_signal", "sync_day", "UPSERT_SQL"]

# 写入 predictions 的**信号列**清单（顺序即 VALUES 顺序）
SIGNAL_COLUMNS = [
    "run_id", "ts_code", "T_day", "price_T", "D1", "D1_dir", "D1_5d", "D1_1d", "D7_label",
    "wr", "cgs", "os", "vol_ratio", "stars", "grade", "grade_note", "D1_pattern", "D1_label",
    "D1_intensity", "D1_confidence", "weight_avg", "cgs_short", "wr_delta_3d", "created_at",
    "regime_5d", "d1_p_slope", "d1_w_wide", "d1_cgs_chip", "fresh_5", "D1_5d_pattern",
    "cgs_tier", "os_tag", "turnover_today", "turnover_5d", "turnover_chg", "boost_tag",
    "struct_short", "cap_short",
]

# 向后兼容别名（v2.9 及更早的代码以 COLUMNS 引用；本模块内一律用 SIGNAL_COLUMNS）
COLUMNS = SIGNAL_COLUMNS

_UPDATE_COLS = [c for c in SIGNAL_COLUMNS if c != "run_id"]

UPSERT_SQL = (
    "INSERT INTO predictions(%s) VALUES(%s) "
    "ON CONFLICT(run_id) DO UPDATE SET %s"
) % (
    ",".join(SIGNAL_COLUMNS),
    ",".join(["?"] * len(SIGNAL_COLUMNS)),
    ",".join("%s=excluded.%s" % (c, c) for c in _UPDATE_COLS),
)

def to_row(code, day, r: SignalResult, regime, pool_name):
    """把 analyze_one() 的返回 dict 映射为与 SIGNAL_COLUMNS 对齐的取值元组。"""
    return (
        "%s_%s" % (code, day), code, day,
        r.get("price", 0), r.get("D1", 0), r.get("D1_dir", ""), r.get("D1_5d", 0), r.get("D1_1d", 0),
        r.get("D7_label", ""), r.get("wr", 0), r.get("cgs", 0) or 0, r.get("os", 0),
        r.get("vol_ratio", 0), r.get("stars", 0), r.get("grade", "") or pool_name,
        r.get("grade_note", "") or "", r.get("D1_pattern", ""), r.get("D1_label", ""),
        r.get("D1_intensity", 0), r.get("D1_confidence", ""), r.get("weight_avg", 0) or 0,
        r.get("cgs_short", 0) or 0, r.get("wr_delta_3d", 0) or 0,
        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), regime,
        r.get("d1_p_slope", 0) or 0, r.get("d1_w_wide", 0) or 0, r.get("d1_cgs_chip", 0) or 0,
        1 if r.get("fresh_5") else 0, r.get("D1_5d_pattern", "") or "",
        r.get("cgs_tier", "") or "", r.get("os_tag", "") or "",
        r.get("turnover_today", 0) or 0, r.get("turnover_5d", 0) or 0, r.get("turnover_chg", 0) or 0,
        r.get("boost_tag") or "", r.get("struct_short", "") or "", r.get("cap_short", 0) or 0,
    )


def insert_signal(con, code, day, r: SignalResult, regime, pool_name):
    """写入/更新一条**信号**记录（幂等：按 run_id，且**不动**标签列）。

    注意：调用方负责事务（见 `sync_day` 或 `chipdeep.storage.db.transaction`）。
    """
    con.execute(UPSERT_SQL, to_row(code, day, r, regime, pool_name))


def sync_day(con, day, results, regime, pool_name, *, rebuild=False):
    """在**单个事务**内同步某一交易日的全部信号，并清理陈旧行。

    与旧实现的关键差别：
      * 不再"先删除整天、再逐条插入"（中途失败 = 已提交的半日数据）；
      * 陈旧行（同日、非本次结果）仅在**不带任何回测标签**时才删除——
        带标签的行一律保留，因为标签是项目最稀缺、且无法自动重建的资产。

    rebuild=True：整日重建，连标签一起删（仅用于显式重建，见 `--rebuild-day`）。

    返回 (写入数, 删除数)。
    """
    codes = [r.get("ts_code") or r.get("code") for r in results]
    codes = [c for c in codes if c]
    con.execute("BEGIN IMMEDIATE")
    try:
        if rebuild:
            cur = con.execute("DELETE FROM predictions WHERE T_day=?", (day,))
            deleted = cur.rowcount
        elif codes:
            ph = ",".join("?" * len(codes))
            cur = con.execute(
                "DELETE FROM predictions WHERE T_day=? AND correct5 IS NULL "
                "AND correct10 IS NULL AND ts_code NOT IN (%s)" % ph,
                [day] + codes)
            deleted = cur.rowcount
        else:
            cur = con.execute(
                "DELETE FROM predictions WHERE T_day=? AND correct5 IS NULL "
                "AND correct10 IS NULL", (day,))
            deleted = cur.rowcount

        written = 0
        for r in results:
            code = r.get("ts_code") or r.get("code")
            if not code:
                continue
            insert_signal(con, code, day, r, regime, pool_name)
            written += 1
    except BaseException:
        con.execute("ROLLBACK")
        raise
    con.execute("COMMIT")
    return written, deleted

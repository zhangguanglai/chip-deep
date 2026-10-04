"""predictions 表写入 —— 单一实现

背景
----
原本 `run_daily.scan_pool()` 与 `backfill_tech_gaps.backfill()` **各自维护一份**
38 列的 INSERT 列表与取值映射。"每次加字段都要改两处"，已实际造成过不同步
（例如新增 struct_short / cap_short 时）。

本模块是这两条写入路径的**唯一实现**。新增字段时只改这里。

用法
----
    from chipdeep.storage.db_writer import insert_signal
    insert_signal(db, code, day, result, regime, pool_name)
"""
import time

from chipdeep.primitives.models import SignalResult

# 写入 predictions 的列清单（顺序即 VALUES 顺序；与 schema 的 52 列相比，
# 其余列由其他路径/回填脚本维护，例如 correct5/chg5/correct10/chg10/data_flag）
COLUMNS = [
    "run_id", "ts_code", "T_day", "price_T", "D1", "D1_dir", "D1_5d", "D1_1d", "D7_label",
    "wr", "cgs", "os", "vol_ratio", "stars", "grade", "grade_note", "D1_pattern", "D1_label",
    "D1_intensity", "D1_confidence", "weight_avg", "cgs_short", "wr_delta_3d", "created_at",
    "regime_5d", "d1_p_slope", "d1_w_wide", "d1_cgs_chip", "fresh_5", "D1_5d_pattern",
    "cgs_tier", "os_tag", "turnover_today", "turnover_5d", "turnover_chg", "boost_tag",
    "struct_short", "cap_short",
]

SQL_INSERT_OR_REPLACE = "INSERT OR REPLACE INTO predictions(%s) VALUES(%s)" % (
    ",".join(COLUMNS), ",".join(["?"] * len(COLUMNS)))

def to_row(code, day, r: SignalResult, regime, pool_name):
    """把 analyze_one() 的返回 dict 映射为与 COLUMNS 对齐的取值元组。"""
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

def insert_signal(db, code, day, r: SignalResult, regime, pool_name):
    """写入一条信号记录（幂等：按 run_id 主键 REPLACE）。"""
    db.execute(SQL_INSERT_OR_REPLACE, to_row(code, day, r, regime, pool_name))

def delete_day(db, day):
    """清空某交易日的既有记录（重扫前调用）。"""
    db.execute("DELETE FROM predictions WHERE T_day=?", (day,))

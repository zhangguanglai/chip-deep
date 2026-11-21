"""T+5 / T+10 回测标签的**唯一**生产路径（v2.0.0 · 步1）

为什么必须独立成模块
--------------------
1. 标签列（`correct5/chg5/correct10/chg10`）此前**全仓无活跃写入者**：
   唯一实现是 `archive/LEGACY/rebuild_med_full.py:84-110`（且只有 T+5）。
   换言之，**T+10 标签在本项目里根本无法重建**——一旦被清空即永久丢失。
2. `db_writer` 的 `INSERT OR REPLACE` 曾在重扫时把标签清成 NULL（P0-1）。
   把标签写入**独立到一个模块独占**，使"误清空"在结构上不再可能。

语义（与 LEGACY 逐字一致，已用存量标签回归验证）
----------------------------------------------
    n 日后交易日  = raw_cal 中 is_open=1 且 cal_date > T_day 的第 n 个
    chg           = round((close(T+n) / price_T - 1) * 100, 2)
    correct       = 1 if chg > 0 else 0

本模块**只写**这 4 列，绝不触碰 `data_flag` 或任何信号列。
"""
import logging
import sqlite3
from dataclasses import dataclass, field

__all__ = ["HORIZONS", "LABEL_COLUMNS", "LabelReport", "load_calendar", "nth_forward_day",
           "compute", "refresh", "coverage", "validate_against_existing"]

log = logging.getLogger(__name__)

# horizon -> (correct 列, chg 列)
HORIZONS = {5: ("correct5", "chg5"), 10: ("correct10", "chg10")}
LABEL_COLUMNS = tuple(c for pair in HORIZONS.values() for c in pair)


@dataclass
class LabelReport:
    """一次标签刷新的结果（可打印/可断言）。"""
    pool: str = ""
    considered: int = 0
    filled: dict = field(default_factory=dict)      # horizon -> 写入行数
    already: dict = field(default_factory=dict)     # horizon -> 已有标签行数
    no_future_day: int = 0                          # 未来交易日不足（样本尾部，正常）
    no_price: int = 0                               # 缺 close / price_T（数据缺口，需关注）
    skipped_flagged: int = 0                        # 因 data_flag 被**故意**保持 NULL 的行
    refreshed: bool = False

    def as_dict(self):
        return {
            "pool": self.pool, "considered": self.considered,
            "filled": dict(self.filled), "already": dict(self.already),
            "no_future_day": self.no_future_day, "no_price": self.no_price,
            "skipped_flagged": self.skipped_flagged,
        }

    def summary(self):
        return ("%s: 扫描 %d 行 | 新写 T+5=%d T+10=%d | 已存在 T+5=%d T+10=%d | "
                "尾部未到期=%d | 缺价格=%d | 跳过污染标记=%d" % (
                    self.pool, self.considered,
                    self.filled.get(5, 0), self.filled.get(10, 0),
                    self.already.get(5, 0), self.already.get(10, 0),
                    self.no_future_day, self.no_price, self.skipped_flagged))


def load_calendar(con_raw):
    """返回 (升序交易日列表, 日期→下标)。"""
    days = [r[0] for r in con_raw.execute(
        "SELECT cal_date FROM raw_cal WHERE is_open=1 ORDER BY cal_date")]
    return days, {d: i for i, d in enumerate(days)}


def nth_forward_day(days, index, day, n):
    """T_day 之后第 n 个交易日（与 LEGACY 的 `cal_date > T_day LIMIT n` 等价）。"""
    i = index.get(day)
    if i is None:
        import bisect
        i = bisect.bisect_right(days, day) - 1
        if i < 0 or days[i] != day:
            i = bisect.bisect_left(days, day) - 1
    j = i + n
    return days[j] if 0 <= j < len(days) else None


def compute(con_raw, code, day, price_t, n, days=None, index=None):
    """计算单个 (code, day) 的 (correct, chg)；数据不足返回 None。"""
    if days is None or index is None:
        days, index = load_calendar(con_raw)
    t_n = nth_forward_day(days, index, day, n)
    if t_n is None:
        return None
    row = con_raw.execute(
        "SELECT close FROM raw_daily WHERE ts_code=? AND trade_date=?", (code, t_n)).fetchone()
    if not row or row[0] is None or not price_t or price_t <= 0:
        return None
    chg = round((row[0] / price_t - 1) * 100, 2)
    return (1 if chg > 0 else 0), chg


def refresh(con_pred, con_raw, pool, horizons=(5, 10), *, code=None, force=False,
            limit=None, batch=500, progress=False, dry_run=False):
    """补齐/重算标签。**唯一**写入 `correct5/chg5/correct10/chg10` 的函数。

    force=False（默认）：只填 NULL，绝不覆盖已有标签（安全）
    force=True        ：重算全部匹配行（用于校验或重建）
    code              ：仅处理该标的
    limit             ：最多处理多少行（冒烟/演练用）
    dry_run=True      ：只统计将要写入的行数，**不修改数据库**

    返回 LabelReport。写入**按批**提交（每批一个事务）。注意措辞：
    崩溃可能留下"某日部分已打标"，但本函数语义是**只填 NULL**，因此重跑即收敛
    （幂等、不会写错值）—— 但不能声称"失败后完全无痕迹"（对抗性复核已证伪该说法）。
    """
    rep = LabelReport(pool=pool, refreshed=force)
    days, index = load_calendar(con_raw)

    cols = [r[1] for r in con_pred.execute("PRAGMA table_info(predictions)")]
    has_flag = "data_flag" in cols

    n_cols = {h: HORIZONS[h] for h in horizons}
    where = []
    params = []
    if code:
        where.append("ts_code=?")
        params.append(code)
    if has_flag:
        # ⚠️ 关键：`data_flag` 非空 = 除权/异常跳变污染行，按 schema 约定其
        # chg/correct **必须保持 NULL** 以剔除出统计。第一版 refresh 会把这些行
        # 一并填上，等于把污染值重新灌回统计（本项目 248 行：tech 136 + medical 112）。
        where.append("data_flag IS NULL")
        fsql = "SELECT COUNT(*) FROM predictions WHERE data_flag IS NOT NULL"
        fparams = []
        if code:
            fsql += " AND ts_code=?"
            fparams.append(code)
        rep.skipped_flagged = con_pred.execute(fsql, fparams).fetchone()[0]
    if not force:
        # 只在对应列仍为 NULL 时才需要计算
        ors = " OR ".join("%s IS NULL" % n_cols[h][0] for h in horizons)
        where.append("(%s)" % ors)
    sql = ("SELECT ts_code, T_day, price_T, correct5, chg5, correct10, chg10 "
           "FROM predictions")
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY T_day, ts_code"
    if limit:
        sql += " LIMIT %d" % int(limit)

    rows = con_pred.execute(sql, params).fetchall()
    rep.considered = len(rows)

    updates = []          # (corr, chg, corr_col, chg_col, code, day)
    for ts_code, day, price_t, c5, g5, c10, g10 in rows:
        existing = {5: (c5, g5), 10: (c10, g10)}
        for h in horizons:
            corr_col, chg_col = n_cols[h]
            if existing[h][0] is not None and not force:
                rep.already[h] = rep.already.get(h, 0) + 1
                continue
            got = compute(con_raw, ts_code, day, price_t, h, days, index)
            if got is None:
                t_n = nth_forward_day(days, index, day, h)
                if t_n is None:
                    rep.no_future_day += 1
                else:
                    rep.no_price += 1
                continue
            corr, chg = got
            updates.append((corr, chg, corr_col, chg_col, ts_code, day))
            rep.filled[h] = rep.filled.get(h, 0) + 1

    written = 0
    if dry_run:
        return rep
    for i in range(0, len(updates), batch):
        chunk = updates[i:i + batch]
        con_pred.execute("BEGIN IMMEDIATE")
        try:
            for corr, chg, corr_col, chg_col, ts_code, day in chunk:
                con_pred.execute(
                    "UPDATE predictions SET %s=?, %s=? WHERE ts_code=? AND T_day=?" % (corr_col, chg_col),
                    (corr, chg, ts_code, day))
            con_pred.execute("COMMIT")
        except BaseException:
            con_pred.execute("ROLLBACK")
            raise
        written += len(chunk)
        if progress:
            print("  labels: %d/%d" % (written, len(updates)))
    return rep


def coverage(con_pred):
    """标签填充率（%）。**分母与判定均排除 data_flag 污染行**。

    这些行按约定必须保持 NULL，若计入分母则永远无法达到 100%，会给出误导信号。
    """
    cols = [r[1] for r in con_pred.execute("PRAGMA table_info(predictions)")]
    cond = " WHERE data_flag IS NULL" if "data_flag" in cols else ""
    n = con_pred.execute("SELECT COUNT(*) FROM predictions" + cond).fetchone()[0] or 0
    out = {"rows": n}
    for h, (corr_col, _) in HORIZONS.items():
        filled = con_pred.execute(
            "SELECT COUNT(%s) FROM predictions%s" % (corr_col, cond)).fetchone()[0] or 0
        days = con_pred.execute(
            "SELECT COUNT(DISTINCT T_day) FROM predictions WHERE %s IS NOT NULL" % corr_col
        ).fetchone()[0] or 0
        total_days = con_pred.execute(
            "SELECT COUNT(DISTINCT T_day) FROM predictions" + cond).fetchone()[0] or 0
        out["T+%d" % h] = {
            "rows_filled": filled,
            "row_rate": round(100.0 * filled / n, 1) if n else 0.0,
            "days_filled": days,
            "days_total": total_days,
        }
    return out


def validate_against_existing(con_pred, con_raw, pool, horizon=10, limit=None):
    """用**已有标签**反向校验本模块的语义（无需外部真值）。

    对每个已有标签的行重算一遍，若与库中值不符则说明语义不一致。
    返回 (checked, mismatches[:20])。
    """
    corr_col, chg_col = HORIZONS[horizon]
    days, index = load_calendar(con_raw)
    sql = ("SELECT ts_code, T_day, price_T, %s, %s FROM predictions "
           "WHERE %s IS NOT NULL" % (corr_col, chg_col, corr_col))
    if limit:
        sql += " LIMIT %d" % int(limit)
    checked = 0
    bad = []
    for ts_code, day, price_t, corr, chg in con_pred.execute(sql):
        got = compute(con_raw, ts_code, day, price_t, horizon, days, index)
        checked += 1
        if got is None:
            bad.append((ts_code, day, "recompute=None", corr, chg))
            continue
        if got[0] != corr or abs(got[1] - (chg or 0)) > 0.011:
            bad.append((ts_code, day, "got=%r stored=%r" % (got, (corr, chg)), corr, chg))
    return checked, bad[:20]

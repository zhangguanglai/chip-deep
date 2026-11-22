"""数据安全回归（v3.0 · 步0/步1）

这些测试**不需要 TUSHARE_TOKEN、不接触 data/**：全部在 %TEMP% 下自建小库。
它们把本次修复的"不可逆数据损失"缺陷固化为可执行断言。

覆盖：
  1. `INSERT OR REPLACE` → upsert：写入信号**不得清空**回测标签（P0-1 回归）
  2. 单事务写入：中途异常必须整体回滚（不留半日数据，P1-16）
  3. 建库可复现：空目录能建出 6 张 raw 表（含 raw_turnover）+ 52 列 predictions（P0-3）
  4. schema 漂移可检测（原先不可检测）
  5. 标签语义：T+n 计算与 LEGACY 一致；可重建被清空的标签
  6. 列归属不重叠：信号列 ∩ 标签列 = ∅
"""
import os
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from chipdeep.storage import db, labels, schema                     # noqa: E402
from chipdeep.storage.db_writer import (SIGNAL_COLUMNS, insert_signal,  # noqa: E402
                                        sync_day)

# 测试库放在临时目录**下的一层平铺文件**（不建子目录）：某些受限环境/沙箱
# 只授予临时目录本身的写权限，新建子目录会 EACCES。可用
# CHIPDEEP_TEST_TMPDIR 覆盖（CI 或沙箱用）。
TMP_ROOT = os.environ.get("CHIPDEEP_TEST_TMPDIR") or tempfile.gettempdir()
_SIDECARS = ("", "-wal", "-shm")


def _rm(path):
    for suf in _SIDECARS:
        try:
            os.remove(path + suf)
        except OSError:
            pass


class StorageTestCase(unittest.TestCase):
    def setUp(self):
        tag = "%s_%d" % (self._testMethodName[:28], os.getpid())
        self.raw_path = os.path.join(TMP_ROOT, "cdtest_%s_raw_data.db" % tag)
        self.pred_path = os.path.join(TMP_ROOT, "cdtest_%s_tech.db" % tag)
        _rm(self.raw_path)
        _rm(self.pred_path)

    def tearDown(self):
        db.close_all()              # Windows: 必须先关闭连接才能删除文件
        _rm(self.raw_path)
        _rm(self.pred_path)

    def _pred(self):
        return db.connect(self.pred_path, kind="predictions", create=True)

    def _raw(self):
        return db.connect(self.raw_path, kind="raw", create=True)


# ── 1. P0-1 回归：upsert 不得清空标签 ────────────────────────
class TestUpsertPreservesLabels(StorageTestCase):
    def test_insert_signal_does_not_wipe_label_columns(self):
        con = self._pred()
        day, code = "20260918", "600584.SH"
        # 先写入一行，并手工补上标签与其它非本模块列
        insert_signal(con, code, day, {"price": 10.0, "stars": 3}, 1.0, "tech")
        con.execute(
            "UPDATE predictions SET correct5=1, chg5=3.84, correct10=1, chg10=8.41, "
            "data_flag='adj_break', fused_signal='x', synergy='y' "
            "WHERE ts_code=? AND T_day=?", (code, day))
        before = con.execute(
            "SELECT correct5, chg5, correct10, chg10, data_flag, fused_signal, synergy "
            "FROM predictions WHERE ts_code=? AND T_day=?", (code, day)).fetchone()

        # 再次写入同一行（模拟"重扫历史日"）
        insert_signal(con, code, day, {"price": 11.0, "stars": 4}, 2.0, "tech")
        after = con.execute(
            "SELECT correct5, chg5, correct10, chg10, data_flag, fused_signal, synergy "
            "FROM predictions WHERE ts_code=? AND T_day=?", (code, day)).fetchone()

        self.assertEqual(before, after,
                         "insert_signal 清空了非本模块列（P0-1 复发）: %r -> %r" % (before, after))
        self.assertEqual(con.execute(
            "SELECT COUNT(*) FROM predictions WHERE ts_code=? AND T_day=?", (code, day)
        ).fetchone()[0], 1, "upsert 应更新而非新增行")

    def test_sync_day_keeps_labeled_rows_of_dropped_codes(self):
        """某标的本次无信号（不再落库），但其历史标签行**不得被删**。"""
        con = self._pred()
        day = "20260918"
        insert_signal(con, day=day, code="KEEP.SH", r={"price": 1, "stars": 2}, regime=0, pool_name="tech")
        con.execute("UPDATE predictions SET correct10=1, chg10=5 WHERE ts_code='KEEP.SH'")
        insert_signal(con, day=day, code="STALE.SH", r={"price": 1, "stars": 2}, regime=0, pool_name="tech")
        # 本次结果只有 NEW.SH
        sync_day(con, day, [{"ts_code": "NEW.SH", "price": 1, "stars": 3}], 0, "tech")
        codes = {r[0] for r in con.execute(
            "SELECT ts_code FROM predictions WHERE T_day=?", (day,))}
        self.assertIn("KEEP.SH", codes, "带标签的行被误删（标签不可恢复）")
        self.assertIn("NEW.SH", codes)
        self.assertNotIn("STALE.SH", codes, "无标签的陈旧行应被清理")


# ── 2. 单事务写入：中途异常整体回滚 ──────────────────────────
class TestSyncDayAtomicity(StorageTestCase):
    def test_failure_rolls_back_whole_day(self):
        con = self._pred()
        day = "20260918"
        good = [{"ts_code": "A.SH", "price": 1, "stars": 3}]
        bad = [{"ts_code": "B.SH", "price": 1, "stars": 3}, object()]   # object() 无 .get → 抛错
        with self.assertRaises(Exception):
            sync_day(con, day, bad, 0, "tech")
        n = con.execute("SELECT COUNT(*) FROM predictions WHERE T_day=?", (day,)).fetchone()[0]
        self.assertEqual(n, 0, "异常时仍写入了部分数据（非原子）：%d 行" % n)

        written, deleted = sync_day(con, day, good, 0, "tech")
        self.assertEqual((written, deleted), (1, 0))
        self.assertEqual(con.execute(
            "SELECT COUNT(*) FROM predictions WHERE T_day=?", (day,)).fetchone()[0], 1)


# ── 3/4. 建库可复现 + schema 漂移可检测 ──────────────────────
def _seed_calendar(con, n_days=45, start="20260101"):
    """写入 n_days 个连续"交易日"（YYYYMMDD 递增即字典序递增）。"""
    base = int(start)
    days = []
    for i in range(n_days):
        d = str(base + i)
        days.append(d)
        con.execute("INSERT OR REPLACE INTO raw_cal VALUES(?,?)", (d, 1))
    return days


class TestSchemaBootstrap(StorageTestCase):
    def test_empty_dir_creates_all_raw_tables(self):
        con = self._raw()
        tabs = {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertEqual(tabs, {"raw_basic", "raw_cal", "raw_chips", "raw_daily",
                                "raw_perf", "raw_turnover"},
                         "raw 表不齐（raw_turnover 曾漏建，导致 turnover 静默为 0）")

    def test_predictions_has_52_authoritative_columns(self):
        con = self._pred()
        expected = schema.expected_columns("predictions")
        self.assertEqual(len(expected), 52)
        self.assertEqual(schema.actual_columns(con, "predictions"), expected,
                         "实际列与 schema/*.sql 不一致")
        self.assertFalse(any(schema.diff(con, "predictions").values()))

    def test_drift_is_detected(self):
        con = self._pred()
        con.execute("ALTER TABLE predictions RENAME TO predictions_old")
        con.execute("CREATE TABLE predictions(run_id TEXT PRIMARY KEY)")
        d = schema.diff(con, "predictions")
        self.assertTrue(d["missing_columns"], "缺列未被检测到: %r" % d)

    def test_signal_and_label_columns_are_disjoint_and_declared(self):
        """列归属纪律 + schema 契约：两个模块的列都必须真实存在于 DDL 中。"""
        declared = set(schema.expected_columns("predictions"))
        self.assertEqual(set(SIGNAL_COLUMNS) - declared, set(),
                         "SIGNAL_COLUMNS 含 schema 未声明的列")
        self.assertEqual(set(labels.LABEL_COLUMNS) - declared, set(),
                         "LABEL_COLUMNS 含 schema 未声明的列")
        self.assertEqual(set(SIGNAL_COLUMNS) & set(labels.LABEL_COLUMNS), set(),
                         "信号列与标签列重叠 → 结构性误删风险")


# ── 5. 标签语义与重建 ────────────────────────────────────────
class TestLabelSemantics(StorageTestCase):
    def test_refresh_computes_legacy_semantics_and_skips_unripe(self):
        raw = self._raw()
        days = _seed_calendar(raw, 45)
        # 三个标的：可打标、T+10 未到期、以及价格缺失
        prices = {"A.SH": 100.0, "B.SH": 200.0, "C.SH": 300.0}
        for code, p0 in prices.items():
            for i, d in enumerate(days):
                raw.execute("INSERT OR REPLACE INTO raw_daily VALUES(?,?,?,?,?,?,?,?)",
                            (code, d, p0 + i, p0 + i, p0 + i, p0 + i, 1000.0, 1.0))

        pred = self._pred()
        rows = [("r1", "A.SH", days[0]), ("r2", "B.SH", days[1]), ("r3", "C.SH", days[44])]
        for run_id, code, day in rows:
            pred.execute(
                "INSERT INTO predictions(run_id, ts_code, T_day, price_T, stars) VALUES(?,?,?,?,?)",
                (run_id, code, day, prices[code], 3))

        rep = labels.refresh(pred, raw, pool="tech")
        # A：T+5 应为 days[5]（105 / 100 - 1 = +5.00），T+10 应为 days[10]（110 → +10.00）
        self.assertEqual(pred.execute(
            "SELECT chg5, correct5, chg10, correct10 FROM predictions WHERE run_id='r1'"
        ).fetchone(), (5.0, 1, 10.0, 1))
        # B：T+5 = days[6]（206/200-1 = +3.00）；T+10 = days[11]（211/200-1 = +5.50）
        self.assertEqual(pred.execute(
            "SELECT chg5, correct5 FROM predictions WHERE run_id='r2'").fetchone(), (3.0, 1))
        self.assertEqual(pred.execute(
            "SELECT chg10, correct10 FROM predictions WHERE run_id='r2'").fetchone(), (5.5, 1))
        # C：T+10 超出日历 → 不写入，且计入 no_future_day
        self.assertIsNone(pred.execute(
            "SELECT chg10 FROM predictions WHERE run_id='r3'").fetchone()[0])
        self.assertGreaterEqual(rep.no_future_day, 2)
        self.assertEqual(rep.filled.get(5), 2)
        self.assertEqual(rep.filled.get(10), 2)

    def test_refresh_does_not_clobber_without_force(self):
        raw = self._raw()
        days = _seed_calendar(raw, 45)
        for i, d in enumerate(days):
            raw.execute("INSERT OR REPLACE INTO raw_daily VALUES(?,?,?,?,?,?,?,?)",
                        ("A.SH", d, 100.0 + i, 100.0 + i, 100.0 + i, 100.0 + i, 1.0, 1.0))
        pred = self._pred()
        pred.execute("INSERT INTO predictions(run_id, ts_code, T_day, price_T, stars, "
                     "chg10, correct10) VALUES('r1','A.SH',?,'100',3,'999.0',0)", (days[0],))
        labels.refresh(pred, raw, pool="tech")
        self.assertEqual(pred.execute(
            "SELECT chg10, correct10 FROM predictions WHERE run_id='r1'").fetchone(),
            (999.0, 0), "未加 force 时覆盖了已有标签（危险）")

    def test_flagged_rows_are_never_labelled(self):
        """`data_flag` 非空 = 除权/异常跳变污染行，按 schema 约定必须保持 NULL。

        第一版 `refresh` 会把这些行一起填上，等于把污染值重新灌回统计
        （本项目 248 行：tech 136 + medical 112）。在写生产库之前必须先守住。
        """
        raw = self._raw()
        days = _seed_calendar(raw, 45)
        for code in ("CLEAN.SH", "DIRTY.SH"):
            for i, d in enumerate(days):
                raw.execute("INSERT OR REPLACE INTO raw_daily VALUES(?,?,?,?,?,?,?,?)",
                            (code, d, 100.0 + i, 100.0 + i, 100.0 + i, 100.0 + i, 1.0, 1.0))
        pred = self._pred()
        # 注：必须是**不同的 (ts_code, T_day)** —— refresh 与 LEGACY 一样按该组合
        # 定位行（run_id = ts_code_T_day，表内该组合唯一）。
        pred.execute("INSERT INTO predictions(run_id, ts_code, T_day, price_T, stars, data_flag) "
                     "VALUES(?,?,?,?,?,?)", ("clean", "CLEAN.SH", days[0], 100.0, 3, None))
        pred.execute("INSERT INTO predictions(run_id, ts_code, T_day, price_T, stars, data_flag) "
                     "VALUES(?,?,?,?,?,?)", ("dirty", "DIRTY.SH", days[0], 100.0, 3, "adj_break"))

        rep = labels.refresh(pred, raw, pool="tech")
        self.assertIsNone(pred.execute(
            "SELECT chg10 FROM predictions WHERE run_id='dirty'").fetchone()[0],
            "污染标记行的标签被填上了（会把除权跳变灌回统计）")
        self.assertIsNotNone(pred.execute(
            "SELECT chg10 FROM predictions WHERE run_id='clean'").fetchone()[0],
            "正常行的标签未被填充")
        self.assertEqual(rep.skipped_flagged, 1)

    def test_dry_run_writes_nothing(self):
        raw = self._raw()
        days = _seed_calendar(raw, 45)
        for i, d in enumerate(days):
            raw.execute("INSERT OR REPLACE INTO raw_daily VALUES(?,?,?,?,?,?,?,?)",
                        ("A.SH", d, 100.0 + i, 100.0 + i, 100.0 + i, 100.0 + i, 1.0, 1.0))
        pred = self._pred()
        pred.execute("INSERT INTO predictions(run_id, ts_code, T_day, price_T, stars) "
                     "VALUES('r1','A.SH',?,'100',3)", (days[0],))
        rep = labels.refresh(pred, raw, pool="tech", dry_run=True)
        self.assertGreater(rep.filled.get(10, 0), 0, "dry-run 应报告将要写入的行数")
        self.assertIsNone(pred.execute(
            "SELECT chg10 FROM predictions WHERE run_id='r1'").fetchone()[0],
            "dry-run 修改了数据库")


# ── 6. 数据质量门禁的新能力 ──────────────────────────────────
class TestQualityGateCapabilities(StorageTestCase):
    def test_label_coverage_uses_ripe_denominator(self):
        """可打标分母：T+10 未到期的行不该被算作"缺失"。"""
        from chipdeep.tools.verify_data_quality import check_label_coverage, results
        raw = self._raw()
        days = _seed_calendar(raw, 45)
        for i, d in enumerate(days):
            raw.execute("INSERT OR REPLACE INTO raw_daily VALUES(?,?,?,?,?,?,?,?)",
                        ("A.SH", d, 100.0 + i, 100.0 + i, 100.0 + i, 100.0 + i, 1.0, 1.0))
        pred = self._pred()
        for k, idx in enumerate((0, 1, 44)):
            pred.execute("INSERT INTO predictions(run_id, ts_code, T_day, price_T, stars) "
                         "VALUES(?,'A.SH',?,'100',3)", ("r%d" % k, days[idx]))
        results.clear()
        check_label_coverage("t", pred, raw)
        msg = results[-1][2]
        # 只有 2 行"可打标"（第 44 天 + T+10 超出日历），因此分母为 2
        self.assertIn("2 可打标行", msg, msg)
        self.assertEqual(results[-1][0], "FAIL", "0%% 覆盖率应判 FAIL: %s" % msg)

    def test_coverage_cliff_is_caught(self):
        """[10] 覆盖瀑布：**故意**造出"每天都有数据、但覆盖率塌陷"的场面。

        这正是 2026-10-10 真实发生的事 —— 下载管道损坏后，2026-09-21~09-30 的
        `raw_daily` 只剩 1~2/434、`raw_perf` 只剩 1、`raw_turnover` 为 0，
        而按"该日期是否有行"看是**完整**的，于是**所有既有检查都放过**（含 [2] 完整性，
        因为它只看最新一天的列非空笔数，而那天恰好有 2 行）。
        若本检查写成恒真条件，或阈值定得抓不到塌陷，此测试必须失败。
        """
        from chipdeep.config.medical import CODES as MED
        from chipdeep.config.tech import CODES as TECH
        from chipdeep.tools.verify_data_quality import check_coverage_cliff, results

        ref = sorted(set(TECH) | set(MED))
        self.assertGreater(len(ref), 100, "参考标的集过小，检查将失去意义")
        raw = self._raw()
        days = _seed_calendar(raw, 20)
        row = "INSERT OR REPLACE INTO raw_daily VALUES(?,?,?,?,?,?,?,?)"

        # 阶段 1：每天只有 2 只 → "日期级完整"，但覆盖率 2/386
        for d in days:
            for code in ref[:2]:
                raw.execute(row, (code, d, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0))
        raw.commit()
        results.clear()
        check_coverage_cliff(raw, recent=20)
        msgs = [(lv, m) for lv, _sec, m in results]
        self.assertTrue(
            any(lv == "FAIL" and "raw_daily" in m and "覆盖 <50%" in m for lv, m in msgs),
            "覆盖率塌陷未被抓出（检查可能是恒真的）: %s" % msgs)

        # 阶段 2：把 raw_daily 补满 → 该表必须转 PASS（证明不是"永远 FAIL"的假防线）
        raw.executemany(row, [(c, d, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0)
                              for d in days for c in ref])
        raw.commit()
        results.clear()
        check_coverage_cliff(raw, recent=20)
        daily = [lv for lv, _s, m in results if "raw_daily" in m]
        self.assertTrue(daily, "raw_daily 未产生 [10] 结果: %s" % results)
        self.assertNotEqual(daily[0], "FAIL", "补满后 raw_daily 仍判 FAIL: %s" % results)


if __name__ == "__main__":
    unittest.main(verbosity=2)

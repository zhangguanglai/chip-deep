"""数据时效哨兵测试（TASK-0008 / GitHub Issue #8）。

锁定四类新检查（`calendar_freshness` / `signal_freshness` / `label_coverage` /
`backup_age`）与 `--json` 契约，同时守住两条红线：

1. `check()` 既有 8 个检查的 name/顺序不变；
2. `--post-deploy` 下**不追加**新检查（否则数据停更会让部署回滚 / 容器 unhealthy）。

完全离线、不依赖真实 `data/`：每个用例在临时目录里用仓库 schema 建库并构造数据，
只 patch 模块级路径与"今天"，被测逻辑本身不 mock。

运行：
    python tests/test_health_check.py -v
    python -m pytest tests/test_health_check.py -q
"""
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
import uuid
from contextlib import ExitStack, redirect_stdout
from datetime import datetime, timedelta
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from chipdeep.ops import health_check as hc  # noqa: E402

# 固定"今天"为工作日（2026-12-09 周三），避免测试随墙钟日期漂移。
TODAY = "20261209"

# check() 既有检查基线：-post-deploy 之外完整检查下的 name 与顺序（红线 1）。
BASELINE_NAMES = [
    "disk", "raw_integrity", "raw_freshness",
    "tech_integrity", "tech_scan", "medical_integrity", "medical_scan", "import",
]
NEW_NAMES = ["calendar_freshness", "signal_freshness", "label_coverage", "backup_age"]


def _trading_days(end: str, n: int) -> list:
    """返回以 end 结尾的 n 个工作日（升序）；只排除周末，不查节假日。"""
    day = datetime.strptime(end, "%Y%m%d")
    out = []
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day.strftime("%Y%m%d"))
        day -= timedelta(days=1)
    return list(reversed(out))


def _schema(name: str) -> str:
    with open(os.path.join(ROOT, "schema", name), encoding="utf-8") as f:
        return f.read()


def _init_raw(path: str) -> None:
    con = sqlite3.connect(path)
    try:
        con.executescript(_schema("raw_data.sql"))
        con.commit()
    finally:
        con.close()


def _init_pred(path: str) -> None:
    con = sqlite3.connect(path)
    try:
        con.executescript(_schema("predictions.sql"))
        con.commit()
    finally:
        con.close()


def _insert_cal(path: str, days) -> None:
    con = sqlite3.connect(path)
    try:
        con.executemany("INSERT OR IGNORE INTO raw_cal(cal_date, is_open) VALUES(?, 1)",
                        [(d,) for d in days])
        con.commit()
    finally:
        con.close()


def _insert_daily(path: str, day: str) -> None:
    con = sqlite3.connect(path)
    try:
        con.execute("INSERT OR IGNORE INTO raw_daily(ts_code, trade_date, close) "
                    "VALUES('600000.SH', ?, 10.0)", (day,))
        con.commit()
    finally:
        con.close()


def _insert_preds(path: str, rows) -> None:
    """rows: [(T_day, correct10), ...]；run_id 唯一，data_flag 保持 NULL。"""
    con = sqlite3.connect(path)
    try:
        con.executemany(
            "INSERT INTO predictions(run_id, ts_code, T_day, correct10) VALUES(?,?,?,?)",
            [(uuid.uuid4().hex, "600000.SH", t_day, c10) for (t_day, c10) in rows])
        con.commit()
    finally:
        con.close()


class HealthCheckTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name
        self.raw = os.path.join(self.tmp, "raw_data.db")
        self.tech = os.path.join(self.tmp, "tech.db")
        self.medical = os.path.join(self.tmp, "medical.db")
        self.backup_root = os.path.join(self.tmp, "backups")
        env = mock.patch.dict(os.environ, {"BACKUP_DIR": self.backup_root})
        env.start()
        self.addCleanup(env.stop)

    def _pool_db(self, pool):
        return os.path.join(self.tmp, "%s.db" % pool)

    def _patches(self, today: str = TODAY):
        return [
            mock.patch.object(hc, "DATA_DIR", self.tmp),
            mock.patch.object(hc, "RAW_DB", self.raw),
            mock.patch.object(hc, "pool_db", self._pool_db),
            mock.patch.object(hc, "_today_str", lambda: today),
            # 池规模压到 1，避免为满足 *_scan 下限而造上百行数据。
            mock.patch.object(hc, "_pool_sizes", lambda: {"tech": 2, "medical": 2}),
        ]

    def run_check(self, **kwargs):
        with ExitStack() as stack:
            for p in self._patches():
                stack.enter_context(p)
            return hc.check(**kwargs)

    def _make_fresh_backup(self):
        os.makedirs(os.path.join(
            self.backup_root, datetime.now().strftime("%Y%m%d_%H%M%S")), exist_ok=True)

    def build_fresh(self, days=12):
        """全新鲜基线：日历到"今天"、raw_daily 同步、两池 T_day 到位、标签已填、备份刚做。"""
        cal = _trading_days(TODAY, days)
        _init_raw(self.raw)
        _insert_cal(self.raw, cal)
        _insert_daily(self.raw, cal[-1])
        for db in (self.tech, self.medical):
            _init_pred(db)
            # 一条已到期且已打标（进标签分母），一条最新日未到期（不进分母）。
            _insert_preds(db, [(cal[1], 1), (cal[-1], None)])
        self._make_fresh_backup()
        return cal

    def status_of(self, result, name):
        for c in result["checks"]:
            if c["name"] == name:
                return c["status"], c["detail"]
        self.fail("缺少检查项: %s（实际 %s）" % (name, [c["name"] for c in result["checks"]]))


class TestExistingBehaviorPreserved(HealthCheckTestBase):
    def test_existing_check_names_and_order_unchanged(self):
        self.build_fresh()
        result = self.run_check()
        names = [c["name"] for c in result["checks"]]
        self.assertEqual(names[:len(BASELINE_NAMES)], BASELINE_NAMES)
        self.assertEqual(names[len(BASELINE_NAMES):], NEW_NAMES)

    def test_post_deploy_does_not_add_new_checks(self):
        # 红线 2：--post-deploy 的 checks 列表必须与改造前一致。
        self.build_fresh()
        result = self.run_check(post_deploy=True)
        self.assertEqual([c["name"] for c in result["checks"]], BASELINE_NAMES)


class TestCalendarFreshness(HealthCheckTestBase):
    def _check_with_latest(self, latest):
        con = sqlite3.connect(":memory:")
        try:
            con.execute("CREATE TABLE raw_cal(cal_date TEXT, is_open INTEGER)")
            con.execute("INSERT INTO raw_cal VALUES(?, 1)", (latest,))
            return hc._calendar_freshness_check(con, TODAY)
        finally:
            con.close()

    def _day(self, behind_days):
        return (datetime.strptime(TODAY, "%Y%m%d")
                - timedelta(days=behind_days)).strftime("%Y%m%d")

    def test_thresholds(self):
        for behind, expected in [(0, "ok"), (2, "ok"), (3, "warn"), (7, "warn"),
                                 (8, "crit"), (20, "crit")]:
            with self.subTest(behind=behind):
                self.assertEqual(self._check_with_latest(self._day(behind))["status"],
                                 expected)

    def test_raw_cal_stale_is_crit_via_check(self):
        stale = self._day(20)
        _init_raw(self.raw)
        _insert_cal(self.raw, [stale])
        _insert_daily(self.raw, stale)
        for db in (self.tech, self.medical):
            _init_pred(db)
            _insert_preds(db, [(stale, 1)])
        self._make_fresh_backup()
        result = self.run_check()
        status, detail = self.status_of(result, "calendar_freshness")
        self.assertEqual(status, "crit")
        self.assertIn("落后 20 天", detail)


class TestSignalFreshness(HealthCheckTestBase):
    def test_predictions_behind_two_trading_days_is_crit(self):
        cal = self.build_fresh()
        # 两池最新 T_day 回退到倒数第 3 个交易日 → 落后 2 个交易日。
        for db in (self.tech, self.medical):
            con = sqlite3.connect(db)
            try:
                con.execute("DELETE FROM predictions")
                con.commit()
            finally:
                con.close()
            _insert_preds(db, [(cal[1], 1), (cal[-3], None)])
        result = self.run_check()
        status, detail = self.status_of(result, "signal_freshness")
        self.assertEqual(status, "crit")
        self.assertIn("落后 2 个交易日", detail)
        self.assertIn("tech", detail)
        self.assertIn("medical", detail)

    def test_one_trading_day_lag_is_ok(self):
        cal = self.build_fresh()
        for db in (self.tech, self.medical):
            con = sqlite3.connect(db)
            try:
                con.execute("DELETE FROM predictions")
                con.commit()
            finally:
                con.close()
            # 一条已到期已打标，一条最新为 ref 的前一交易日（滞后 1）。
            _insert_preds(db, [(cal[1], 1), (cal[-2], None)])
        result = self.run_check()
        self.assertEqual(self.status_of(result, "signal_freshness")[0], "ok")


class TestLabelCoverage(HealthCheckTestBase):
    def _with_rates(self, filled, total):
        cal = self.build_fresh()
        for db in (self.tech, self.medical):
            con = sqlite3.connect(db)
            try:
                con.execute("DELETE FROM predictions")
                con.commit()
            finally:
                con.close()
        _insert_preds(self.tech, [(cal[1], 1 if i < filled else None)
                                  for i in range(total)])
        _insert_preds(self.medical, [(cal[1], 1), (cal[-1], None)])
        # 让 tech_scan 有目标日数据，避免无关的 crit 干扰断言。
        _insert_preds(self.tech, [(cal[-1], None)])
        return self.run_check()

    def test_below_95_is_warn(self):
        result = self._with_rates(filled=90, total=100)
        self.assertEqual(self.status_of(result, "label_coverage")[0], "warn")

    def test_below_80_is_crit(self):
        result = self._with_rates(filled=50, total=100)
        self.assertEqual(self.status_of(result, "label_coverage")[0], "crit")

    def test_no_matured_rows_is_warn(self):
        self.build_fresh(days=5)  # 5 个交易日 > T+10 窗口不足
        result = self.run_check()
        status, detail = self.status_of(result, "label_coverage")
        self.assertEqual(status, "warn")
        self.assertIn("窗口不足", detail)


class TestBackupAge(HealthCheckTestBase):
    def _dir_with_age(self, hours):
        stamp = datetime(2026, 12, 9, 9, 0, 0) - timedelta(hours=hours)
        path = os.path.join(self.backup_root, stamp.strftime("%Y%m%d_%H%M%S"))
        os.makedirs(path, exist_ok=True)

    def _check(self):
        with mock.patch.dict(os.environ, {"BACKUP_DIR": self.backup_root}):
            return hc._backup_age_check(now=datetime(2026, 12, 9, 9, 0, 0))

    def test_missing_is_warn(self):
        self.assertEqual(hc._backup_age_check()["status"], "warn")

    def test_age_thresholds(self):
        for hours, expected in [(1, "ok"), (48, "ok"), (49, "warn"),
                                (24 * 7, "warn"), (24 * 7 + 1, "crit")]:
            with self.subTest(hours=hours):
                with tempfile.TemporaryDirectory() as tmp:
                    self.backup_root = tmp
                    self._dir_with_age(hours)
                    self.assertEqual(self._check()["status"], expected)

    def test_expired_backup_is_crit_in_check(self):
        self.build_fresh()
        for name in os.listdir(self.backup_root):
            self.assertTrue(os.path.isdir(os.path.join(self.backup_root, name)))
            os.rmdir(os.path.join(self.backup_root, name))
        self._dir_with_age(24 * 8)
        result = self.run_check()
        self.assertEqual(self.status_of(result, "backup_age")[0], "crit")


class TestAllFresh(HealthCheckTestBase):
    def test_all_fresh_is_healthy(self):
        self.build_fresh()
        result = self.run_check()
        self.assertTrue(result["healthy"],
                        "非 ok 检查: %s" % [(c["name"], c["status"], c["detail"])
                                           for c in result["checks"] if c["status"] != "ok"])
        self.assertEqual([c["status"] for c in result["checks"]], ["ok"] * len(result["checks"]))


class TestDocumentedProductionShape(HealthCheckTestBase):
    """AC-3 在无 data/ 的机器上不可执行；用合成库验证同样的数据形态必报 crit。"""

    def test_stale_calendar_and_signals_both_crit(self):
        # 文档记载作者机 raw_cal 停在 20261009、两池 T_day 停在 20260918。
        cal = _trading_days("20261009", 20)
        self.assertIn("20260918", cal)
        _init_raw(self.raw)
        _insert_cal(self.raw, cal)
        _insert_daily(self.raw, "20261009")
        for db in (self.tech, self.medical):
            _init_pred(db)
            _insert_preds(db, [("20260918", None)])
        self._make_fresh_backup()
        result = self.run_check()
        cal_status, cal_detail = self.status_of(result, "calendar_freshness")
        self.assertEqual(cal_status, "crit")
        self.assertIn("20261009", cal_detail)
        sig_status, sig_detail = self.status_of(result, "signal_freshness")
        self.assertEqual(sig_status, "crit")
        self.assertIn("20260918", sig_detail)


class TestEmptyAndNoData(HealthCheckTestBase):
    def test_empty_dbs_are_explainable(self):
        _init_raw(self.raw)
        _init_pred(self.tech)
        _init_pred(self.medical)
        result = self.run_check()
        self.assertFalse(result["healthy"])
        self.assertIsNone(result["target_date"])
        for name in NEW_NAMES:
            status, detail = self.status_of(result, name)
            self.assertIn(status, ("warn", "crit"))
            self.assertTrue(detail)

    def test_no_data_dir_does_not_crash(self):
        # 不创建任何库：模拟无 data/ 环境。
        result = self.run_check()
        self.assertFalse(result["healthy"])
        for name in ("calendar_freshness", "signal_freshness", "label_coverage"):
            status, detail = self.status_of(result, name)
            self.assertIn(status, ("warn", "crit"))
            self.assertIn("raw 库不可用", detail)
        status, detail = self.status_of(result, "backup_age")
        self.assertEqual(status, "warn")
        self.assertIn("备份目录不存在", detail)


class TestJsonContract(HealthCheckTestBase):
    def _run_main(self):
        buf = io.StringIO()
        with ExitStack() as stack:
            for p in self._patches():
                stack.enter_context(p)
            stack.enter_context(redirect_stdout(buf))
            rc = hc.main(["--json"])
        out = buf.getvalue()
        self.assertEqual(len(out.strip().splitlines()), 1, "stdout 必须单行 JSON")
        return rc, out

    def test_json_healthy_exit_zero(self):
        self.build_fresh()
        rc, out = self._run_main()
        data = json.loads(out)
        self.assertEqual(sorted(data), ["checks", "generated_at", "healthy", "target_date"])
        self.assertTrue(data["healthy"])
        self.assertEqual(rc, 0)
        for c in data["checks"]:
            self.assertEqual(sorted(c), ["detail", "name", "status"])

    def test_json_unhealthy_exit_one(self):
        _init_raw(self.raw)
        _init_pred(self.tech)
        _init_pred(self.medical)
        rc, out = self._run_main()
        data = json.loads(out)
        self.assertFalse(data["healthy"])
        self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)

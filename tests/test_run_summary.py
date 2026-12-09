"""TASK-0009 run summary manifest 测试。

覆盖验收口径：

* AC-1：`--summary-json` 的机器可读 manifest 结构与字段（计数 / 错误归因 /
  regime 降级 / 原始数据覆盖），单池=对象、`--pool all`=`{pool: summary}`。
* AC-2/退出码：stdout 兼容 + 新增 `SUMMARY_JSON:` 一行；退出码仍是 0/2。
* AC-3：`ops/daily` 优先消费 summary、缺失回退旧正则（一条 warning）、
  告警发送返回 False 时写 error 日志。
* AC-5：`unittest.mock` 替换 `_analyze_with_retry`，临时 sqlite 经
  `chipdeep.storage.schema.ensure` 建表；不联网、不读 `data/`、不依赖 pytest。

设计说明
--------
仓库既有测试约定是 `unittest` 直跑（`python tests/test_run_summary.py -v`），
全仓无 `import pytest` / `monkeypatch`；本文件沿用该约定，`mock.patch` 即等价替身。
`run_daily` 中的 `engine.core` 为函数内惰性导入，因此本测试在缺 numpy 的环境
也能导入被测模块（被测路径不触发真实计算）。
"""
import json
import os
import sqlite3
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from chipdeep import version                                # noqa: E402
from chipdeep.apps import run_daily                         # noqa: E402
from chipdeep.ops import daily as ops_daily                 # noqa: E402
from chipdeep.storage import schema                         # noqa: E402

DATE = "20261204"


class _FakeCfg:
    NAME = "tech"
    CODES = ["600000.SH", "000001.SZ", "600519.SH"]
    CGS_STRONG = 10


def _ok(code, stars=5):
    return {"ts_code": code, "stars": stars, "cgs": 90, "price": 10.0}


def _raw(data_missing=False, downloaded=False):
    return {"need_daily": 3, "need_perf": 3, "floor": 2,
            "downloaded": downloaded, "data_missing": data_missing}


def _regime(degraded=False, value=1.5, reason=""):
    return {"value": value, "degraded": degraded, "reason": reason}


def _counts(written=3, skipped=0, errors=0, total=3):
    return {"total": total, "written": written,
            "skipped_zero_star": skipped, "errors": errors}


def _temp_predictions_db(testcase):
    """临时 sqlite，经 storage/schema 建表（不读 data/、不联网）。"""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    con = sqlite3.connect(path)
    schema.ensure(con, "predictions")
    con.commit()
    testcase.addCleanup(con.close)
    testcase.addCleanup(lambda: os.path.exists(path) and os.remove(path))
    return con


class BuildSummaryTest(unittest.TestCase):
    """AC-1 的纯函数部分：字段、状态归并、优先级。"""

    def test_summary_fields(self):
        summary = run_daily.build_summary(
            "tech", DATE, _counts(), [], _regime(), _raw())
        self.assertEqual(summary["schema_version"], run_daily.SUMMARY_SCHEMA_VERSION)
        self.assertEqual(summary["pool"], "tech")
        self.assertEqual(summary["target_date"], DATE)
        self.assertEqual(summary["engine_version"], version.VERSION)
        self.assertTrue(summary["generated_at"])
        self.assertEqual(summary["counts"],
                         {"total": 3, "written": 3, "skipped_zero_star": 0, "errors": 0})
        self.assertEqual(summary["regime"], _regime())
        self.assertEqual(summary["raw"], _raw())
        self.assertEqual(summary["status"], "ok")
        json.dumps(summary)      # 必须可 JSON 序列化

    def test_status_precedence(self):
        err = [{"code": "x", "type": "E", "message": "m", "stage": "analyze"}]
        self.assertEqual(run_daily._summary_status(_counts(errors=1), _regime(), _raw()), "errors")
        self.assertEqual(
            run_daily._summary_status(_counts(), _regime(), _raw(data_missing=True)),
            "data_missing")
        self.assertEqual(
            run_daily._summary_status(_counts(), _regime(degraded=True), _raw()),
            "regime_degraded")
        self.assertEqual(
            run_daily._summary_status(_counts(written=0), _regime(), _raw()),
            "zero_signal")


class AnalyzeRetryErrorTest(unittest.TestCase):
    """`_analyze_with_retry` 的结构化错误必须透传 error_type/stage。"""

    @staticmethod
    def _fake_core(analyze_one):
        mod = types.ModuleType("chipdeep.engine.core")
        mod.analyze_one = analyze_one
        mod.auto_detect_today = lambda: DATE
        return mod

    def test_error_payload_passthrough(self):
        def fake(code, *a, **kw):
            return {"ts_code": code, "error": "bad data", "stars": 0,
                    "error_type": "RuntimeError", "stage": "postprocess"}

        with mock.patch.dict(sys.modules,
                             {"chipdeep.engine.core": self._fake_core(fake)}):
            result, err = run_daily._analyze_with_retry(
                "600000.SH", DATE, 0, _FakeCfg(), "tech", retries=1)
        self.assertIsNone(result)
        self.assertEqual(err, {"type": "RuntimeError", "message": "bad data",
                               "stage": "postprocess"})

    def test_exception_is_structured(self):
        def boom(*a, **kw):
            raise ValueError("no data")

        with mock.patch.dict(sys.modules,
                             {"chipdeep.engine.core": self._fake_core(boom)}):
            result, err = run_daily._analyze_with_retry(
                "600000.SH", DATE, 0, _FakeCfg(), "tech", retries=1)
        self.assertIsNone(result)
        self.assertEqual(err["type"], "ValueError")
        self.assertEqual(err["message"], "no data")
        self.assertEqual(err["stage"], "run_daily._analyze_with_retry")

    def test_success_has_no_error(self):
        def fake(code, *a, **kw):
            return {"ts_code": code, "stars": 4}

        with mock.patch.dict(sys.modules,
                             {"chipdeep.engine.core": self._fake_core(fake)}):
            result, err = run_daily._analyze_with_retry(
                "600000.SH", DATE, 0, _FakeCfg(), "tech", retries=1)
        self.assertEqual(result["stars"], 4)
        self.assertIsNone(err)


class ScanPoolSummaryTest(unittest.TestCase):
    """AC-1/AC-5：替换 `_analyze_with_retry` + 临时 sqlite 跑通 scan_pool。"""

    def setUp(self):
        self.con = _temp_predictions_db(self)

    def _scan(self, side_effect, raw=None, regime=None):
        with mock.patch.object(run_daily, "load_pool", return_value=_FakeCfg()), \
                mock.patch.object(run_daily, "ensure_raw_data",
                                  return_value=raw or _raw()), \
                mock.patch.object(run_daily, "get_regime",
                                  return_value=regime or _regime()), \
                mock.patch.object(run_daily, "_analyze_with_retry",
                                  side_effect=side_effect), \
                mock.patch.object(run_daily._db, "predictions",
                                  return_value=self.con), \
                redirect_stdout(StringIO()):
            return run_daily.scan_pool("tech", DATE)

    def test_all_success(self):
        codes = _FakeCfg.CODES
        summary = self._scan([(_ok(c), None) for c in codes])
        self.assertEqual(summary["counts"],
                         {"total": 3, "written": 3, "skipped_zero_star": 0, "errors": 0})
        self.assertEqual(summary["errors"], [])
        self.assertEqual(summary["status"], "ok")
        self.assertEqual(summary["pool"], "tech")
        self.assertEqual(summary["target_date"], DATE)

    def test_partial_analysis_failure(self):
        err = {"type": "ValueError", "message": "boom", "stage": "analyze"}
        summary = self._scan([(_ok("600000.SH"), None),
                              (None, err),
                              (_ok("600519.SH"), None)])
        self.assertEqual(summary["counts"]["written"], 2)
        self.assertEqual(summary["counts"]["errors"], 1)
        self.assertEqual(summary["errors"], [
            {"code": "000001.SZ", "type": "ValueError",
             "message": "boom", "stage": "analyze"}])
        self.assertEqual(summary["status"], "errors")

    def test_all_pool_zero_star(self):
        codes = _FakeCfg.CODES
        summary = self._scan([(_ok(c, stars=0), None) for c in codes])
        self.assertEqual(summary["counts"],
                         {"total": 3, "written": 0, "skipped_zero_star": 3, "errors": 0})
        self.assertEqual(summary["status"], "zero_signal")

    def test_regime_degraded(self):
        codes = _FakeCfg.CODES
        degraded = _regime(degraded=True, value=0, reason="raw 数据不足")
        summary = self._scan([(_ok(c), None) for c in codes], regime=degraded)
        self.assertTrue(summary["regime"]["degraded"])
        self.assertEqual(summary["regime"]["value"], 0)
        self.assertTrue(summary["regime"]["reason"])
        self.assertEqual(summary["status"], "regime_degraded")

    def test_data_missing(self):
        codes = _FakeCfg.CODES
        raw = _raw(data_missing=True, downloaded=True)
        summary = self._scan([(_ok(c), None) for c in codes], raw=raw)
        self.assertTrue(summary["raw"]["data_missing"])
        self.assertTrue(summary["raw"]["downloaded"])
        self.assertEqual(summary["status"], "data_missing")


class RunDailyCliTest(unittest.TestCase):
    """AC-1/AC-2：--summary-json 写出形状、SUMMARY_JSON 行、退出码不变。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _summary(self, pool="tech", written=2, errors=0):
        errs = [{"code": "x", "type": "E", "message": "m", "stage": "analyze"}] * errors
        return run_daily.build_summary(
            pool, DATE, _counts(written=written, errors=errors), errs,
            _regime(), _raw())

    def test_exit_code_success(self):
        with mock.patch.object(run_daily, "scan_pool", return_value=self._summary()):
            self.assertEqual(run_daily.main(["--pool", "tech"]), 0)

    def test_exit_code_analysis_errors(self):
        bad = self._summary(written=1, errors=1)
        with mock.patch.object(run_daily, "scan_pool", return_value=bad):
            self.assertEqual(run_daily.main(["--pool", "tech"]), 2)

    def test_exit_code_zero_signal(self):
        empty = self._summary(written=0)
        with mock.patch.object(run_daily, "scan_pool", return_value=empty):
            self.assertEqual(run_daily.main(["--pool", "tech"]), 2)

    def test_writes_single_pool_object(self):
        path = os.path.join(self.tmp.name, "nested", "summary.json")
        summary = self._summary()
        buf = StringIO()
        with mock.patch.object(run_daily, "scan_pool", return_value=summary), \
                redirect_stdout(buf):
            rc = run_daily.main(["--pool", "tech", "--summary-json", path])
        self.assertEqual(rc, 0)
        with open(path, encoding="utf-8") as f:
            loaded = json.load(f)
        self.assertEqual(loaded, summary)
        self.assertIn("SUMMARY_JSON: %s" % path, buf.getvalue())

    def test_writes_all_pool_mapping(self):
        path = os.path.join(self.tmp.name, "summary_all.json")
        tech, medical = self._summary("tech"), self._summary("medical", written=4)
        with mock.patch.object(run_daily, "scan_pool",
                               side_effect=[tech, medical]), redirect_stdout(StringIO()):
            rc = run_daily.main(["--pool", "all", "--summary-json", path])
        self.assertEqual(rc, 0)
        with open(path, encoding="utf-8") as f:
            loaded = json.load(f)
        self.assertEqual(set(loaded), {"tech", "medical"})
        self.assertEqual(loaded["tech"]["pool"], "tech")
        self.assertEqual(loaded["medical"]["pool"], "medical")

    def test_write_failure_does_not_change_exit_code(self):
        path = os.path.join(self.tmp.name, "summary.json")
        summary = self._summary()
        with mock.patch.object(run_daily, "scan_pool", return_value=summary), \
                mock.patch("builtins.open", side_effect=OSError("disk full")), \
                self.assertLogs("chipdeep.run_daily", level="ERROR") as logs, \
                redirect_stdout(StringIO()) as buf:
            rc = run_daily.main(["--pool", "tech", "--summary-json", path])
        self.assertEqual(rc, 0)
        self.assertNotIn("SUMMARY_JSON", buf.getvalue())
        self.assertTrue(any("run summary 写入失败" in line for line in logs.output))


class OpsDailySummaryTest(unittest.TestCase):
    """AC-3：ops/daily 优先 summary、缺失回退 + 一条 warn、告警失败写 error。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log_dir = self.tmp.name
        self.summary_path = os.path.join(self.log_dir,
                                         ops_daily.SUMMARY_FILENAME % DATE)
        self.env = mock.patch.dict(os.environ, {
            "LOG_DIR": self.log_dir,
            "CHIPDEEP_SUMMARY_JSON": "",
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def _write_summary(self, payload):
        with open(self.summary_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)

    @staticmethod
    def _pool_summary(written, errors=0, skipped=0):
        return {"schema_version": 1, "pool": "tech", "target_date": DATE,
                "counts": _counts(written=written, errors=errors, skipped=skipped)}

    def test_load_summary_valid(self):
        payload = self._pool_summary(5)
        self._write_summary(payload)
        self.assertEqual(ops_daily._load_summary(self.summary_path), payload)

    def test_load_summary_missing_warns_once(self):
        with self.assertLogs("chipdeep.ops.daily", level="WARNING") as logs:
            self.assertIsNone(ops_daily._load_summary(self.summary_path))
        self.assertEqual(len(logs.output), 1)
        self.assertIn("回退旧正则", logs.output[0])

    def test_load_summary_bad_shape_warns(self):
        self._write_summary({"unexpected": 1})
        with self.assertLogs("chipdeep.ops.daily", level="WARNING") as logs:
            self.assertIsNone(ops_daily._load_summary(self.summary_path))
        self.assertEqual(len(logs.output), 1)

    def test_summary_counts_single(self):
        self.assertEqual(ops_daily._summary_counts(self._pool_summary(5, 1, 2)),
                         (5, 1, 2))

    def test_summary_counts_multi(self):
        payload = {"tech": self._pool_summary(5, 1, 2),
                   "medical": self._pool_summary(3, 0, 4)}
        self.assertEqual(ops_daily._summary_counts(payload), (8, 1, 6))

    def test_parse_scan_legacy_fallback(self):
        output = ("tech pool: 171 stocks, 20261204, Bull +1.20%\n"
                  "Saved: 5 signals in 2s | 0★跳过 30 | 清理陈旧行 1\n"
                  "3 只标的最终失败\n"
                  "  5*: 2\n  4*: 3\n")
        self.assertEqual(ops_daily._parse_scan(output), (5, 3, 30, "5*: 2\n4*: 3"))

    def _run_main(self, run_side_effect, healthy=True, send_scan=True, send_alert=True):
        hc = {"healthy": healthy,
              "checks": [] if healthy else [{"status": "crit", "name": "disk",
                                             "detail": "92%"}]}
        with mock.patch("subprocess.run", side_effect=run_side_effect), \
                mock.patch("chipdeep.ops.health_check.check", return_value=hc), \
                mock.patch("chipdeep.ops.health_check._format_human",
                           return_value="health ok"), \
                mock.patch("chipdeep.ops.alerts.send_scan_result",
                           return_value=send_scan) as scan_alert, \
                mock.patch("chipdeep.ops.alerts.send_alert",
                           return_value=send_alert) as health_alert:
            rc = ops_daily.main(["--date", DATE])
        return rc, scan_alert, health_alert

    def test_main_prefers_summary_counts(self):
        payload = {"tech": self._pool_summary(7, 1, 9),
                   "medical": self._pool_summary(3, 0, 0)}

        def fake_run(cmd, **kwargs):
            self._write_summary(payload)
            return types.SimpleNamespace(
                returncode=0,
                stdout="Saved: 999 signals in 1s | 0★跳过 0 | 清理陈旧行 0\n",
                stderr="")

        rc, scan_alert, _ = self._run_main(fake_run)
        self.assertEqual(rc, 0)
        args = scan_alert.call_args.args
        self.assertEqual(args[:5], ("all", DATE, 10, 1, 9))

    def test_main_falls_back_when_summary_missing(self):
        def fake_run(cmd, **kwargs):
            return types.SimpleNamespace(
                returncode=0,
                stdout=("Saved: 5 signals in 2s | 0★跳过 30 | 清理陈旧行 0\n"
                        "3 只标的最终失败\n  4*: 2\n"),
                stderr="")

        with self.assertLogs("chipdeep.ops.daily", level="WARNING") as logs:
            rc, scan_alert, _ = self._run_main(fake_run)
        self.assertEqual(rc, 0)
        self.assertTrue(any("回退旧正则" in line for line in logs.output))
        self.assertEqual(scan_alert.call_args.args[:5], ("all", DATE, 5, 3, 30))

    def test_main_logs_scan_alert_failure(self):
        def fake_run(cmd, **kwargs):
            self._write_summary({"tech": self._pool_summary(2)})
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

        with self.assertLogs("chipdeep.ops.daily", level="ERROR") as logs:
            rc, _, _ = self._run_main(fake_run, send_scan=False)
        self.assertEqual(rc, 0)
        self.assertTrue(any("send_scan_result 返回 False" in line
                            for line in logs.output))

    def test_main_logs_health_alert_failure(self):
        def fake_run(cmd, **kwargs):
            self._write_summary({"tech": self._pool_summary(2)})
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

        with self.assertLogs("chipdeep.ops.daily", level="ERROR") as logs:
            rc, _, health_alert = self._run_main(fake_run, healthy=False,
                                                 send_alert=False)
        self.assertEqual(rc, 1)          # scan_exit=0 但健康检查异常 → overall=1
        health_alert.assert_called_once()
        self.assertTrue(any("send_alert 返回 False" in line for line in logs.output))


if __name__ == "__main__":
    unittest.main(verbosity=2)

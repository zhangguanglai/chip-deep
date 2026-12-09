"""format_full_report() 展示层回归测试（TASK-0010）

覆盖
----
* 5★ / 4★ / 0★ 三组黄金样本的快照（逐字对比 `tests/fixtures/report_*.txt`）；
* 崩溃回归：`D1_pattern != "distribute"` + `weight_avg=0`（或缺失）+ `peak_now_price>0`
  曾抛 `UnboundLocalError`（report.py 的 `price_now` 只在 `if wac_now:` 内绑定）；
* `D1_pattern="distribute"` + `weight_avg=0` + `peak_now_price>0` 的正向用例
  （该路径本就短路，不应因本次修复而回归）；
* 告警卡片：`_peak_fracture=True`、`cgs_price_divergence=True`；
* 空 dict `{}` / 缺字段输入不抛 `KeyError`。

DB-free 说明（AC-5）
--------------------
`format_full_report()` 原实现每次调用都会 `sqlite3.connect(data/tech.db)`。本测试把
`chipdeep.apps.report._get_stats` 换成恒返回 0 样本的桩，并把 `sqlite3.connect`
换成会直接失败的哨兵——因此测试**不读 data/、不建库、不联网、不依赖 token**。
0 样本桩与“无库时真实降级”的输出一致，快照因此可与无库基线逐字对比。

运行: python tests/test_report_format.py -v
"""
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    from chipdeep.apps import report
except ModuleNotFoundError as _exc:      # 缺 numpy 时与仓库其它测试一致：skip 而非失败
    if _exc.name not in ("numpy",):
        raise
    report = None

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
ZERO_STATS = {"n": 0, "acc": 0, "avg": 0, "ok": 0, "bad": 0}
_skip = unittest.skipUnless(report is not None, "需要 numpy（CI 已安装）")


def _golden():
    with open(os.path.join(ROOT, "tests", "golden_baseline.json"), encoding="utf-8") as fh:
        return json.load(fh)


def _sample_by_stars(stars):
    """取黄金基线中第一条指定星级的真实 analyze() 快照。"""
    for entry in _golden():
        expect = dict(entry["expect"])
        if expect.get("stars") == stars:
            return expect
    raise AssertionError("golden_baseline.json 中没有 %d★ 样本" % stars)


def _read_fixture(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as fh:
        return fh.read()


@_skip
class TestReportFormat(unittest.TestCase):
    """所有用例共享 DB 哨兵：任何 data/ 访问都会立刻失败。"""

    def setUp(self):
        self._db_sentinel = mock.patch.object(
            report.sqlite3, "connect",
            side_effect=AssertionError("测试禁止访问 data/ 数据库"))
        self._db_sentinel.start()
        self.addCleanup(self._db_sentinel.stop)
        self._stats = mock.patch.object(report, "_get_stats", return_value=dict(ZERO_STATS))
        self._stats.start()
        self.addCleanup(self._stats.stop)

    def _format(self, record):
        return report.format_full_report(dict(record))

    # ── 快照：5★ / 4★ / 0★（AC-1、AC-3） ───────────────────────
    def test_snapshot_5star(self):
        sample = _sample_by_stars(4)
        sample.update({"stars": 5, "stars_str": "\u2b50\u2b50\u2b50\u2b50\u2b50"})
        self.assertEqual(self._format(sample), _read_fixture("report_5star.txt"))

    def test_snapshot_4star(self):
        self.assertEqual(self._format(_sample_by_stars(4)),
                         _read_fixture("report_4star.txt"))

    def test_snapshot_0star(self):
        self.assertEqual(self._format(_sample_by_stars(0)),
                         _read_fixture("report_0star.txt"))

    # ── 崩溃回归（AC-2） ────────────────────────────────────────
    def test_unbound_local_crash_regression(self):
        """修复前: report.py:251 UnboundLocalError（price_now 未绑定）。"""
        out = self._format({
            "D1_pattern": "accumulate",   # 非 distribute 才进入 WAC/三线代码块
            "weight_avg": 0,
            "peak_now_price": 40,
        })
        self.assertIsInstance(out, str)
        self.assertIn("筹码动能报告", out)
        self.assertIn("引擎:", out)      # 报告必须完整生成到末行

    def test_distribute_with_zero_wac_and_peak_stays_ok(self):
        """AC-2 原文条件：该路径本就短路，修复后必须仍然完整输出。"""
        out = self._format({
            "D1_pattern": "distribute",
            "weight_avg": 0,
            "peak_now_price": 40,
        })
        self.assertIn("派发", out)
        self.assertIn("引擎:", out)

    # ── 告警卡片 ───────────────────────────────────────────────
    def test_peak_fracture_alert(self):
        sample = _sample_by_stars(4)
        sample.update({"_peak_fracture": True, "_peak_fracture_pct": 8})
        out = self._format(sample)
        self.assertIn("峰位断裂", out)
        self.assertIn("8%", out)

    def test_cgs_price_divergence_alert(self):
        sample = _sample_by_stars(4)
        sample.update({"cgs_price_divergence": True})
        out = self._format(sample)
        self.assertIn("cgs价格背离", out)

    # ── 空 dict / 缺字段（AC-4） ───────────────────────────────
    def test_empty_dict_does_not_raise(self):
        out = self._format({})
        self.assertIsInstance(out, str)
        self.assertIn("筹码动能报告", out)
        self.assertNotIn("None", out)

    def test_missing_fields_default_to_zero(self):
        """缺字段按 0/空串处理；尤其缺 weight_avg + peak>0 修复前必崩。"""
        for record in (
            {"peak_now_price": 40},
            {"D1_pattern": "accumulate", "peak_now_price": 40},
            {"name": "x"},
        ):
            with self.subTest(record=record):
                out = self._format(record)   # 不得抛 KeyError / UnboundLocalError
                self.assertIsInstance(out, str)
                self.assertNotIn("None", out)

    def test_no_database_access(self):
        """AC-5：整组用例都不得触发 sqlite3.connect（由 setUp 哨兵兜底）。"""
        for record in ({}, _sample_by_stars(4), _sample_by_stars(0)):
            self._format(record)
        report.sqlite3.connect.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)

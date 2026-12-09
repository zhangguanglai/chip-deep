"""数据质量门禁的离线验收测试（TASK-0007）。

锁定 `chipdeep/tools/verify_data_quality.py` 的两条新契约：

  1. `--json` 输出**单行合法 JSON**，含 `pass/warn/fail` 计数、
     `checks[]`（`level`/`section`/`message`）、`generated_at`、`exit_code`，
     且 `exit_code` 与函数返回值一致；
  2. 人类文本模式（默认与 `--quiet`）**输出格式不变**。

全部在临时目录自建 sqlite fixture，通过 monkeypatch 模块级 `RAW_DB` / `pool_db`
注入，**不读 `data/`、不联网、不写仓库**：

    python tests/test_data_quality_tool.py -v

关于 `toml` 垫片：`chipdeep/config/tech.py` 在模块顶层 `import toml`，
而 `main()` 的检查会惰性导入该配置。CI 会 `pip install numpy toml`，但最小
本地环境可能没有 `toml`，于是本测试在**仅在 `toml` 不可导入时**用标准库
`tomllib` 提供最小 `load()` 垫片，避免测试因与门禁无关的第三方依赖而无法执行。
真实环境已安装 `toml` 时不启用垫片，不做任何替换。
"""
import datetime
import io
import json
import os
import sqlite3
import sys
import tempfile
import time
import types
import unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


# ── 仅在缺少 toml 时提供最小垫片（stdlib tomllib；不得覆盖已安装的 toml） ──
def _install_toml_fallback():
    try:
        import toml  # noqa: F401
        return False
    except ImportError:
        pass
    import tomllib

    shim = types.ModuleType("toml")

    def load(path):
        with open(path, "rb") as fh:
            return tomllib.load(fh)

    shim.load = load
    sys.modules["toml"] = shim
    return True


_install_toml_fallback()

from chipdeep.storage import schema                                 # noqa: E402
import chipdeep.tools.verify_data_quality as gate                  # noqa: E402

# 临时库平铺在临时目录下（与 test_data_safety 一致）：受限沙箱可能只授予
# 临时目录本身的写权限；可用 CHIPDEEP_TEST_TMPDIR 覆盖。
TMP_ROOT = os.environ.get("CHIPDEEP_TEST_TMPDIR") or tempfile.gettempdir()
_SIDECARS = ("", "-wal", "-shm")
N_DAYS = 12                    # 12 天日历 → 前 2 天可打标（i+10 < 12）
GAP_DAY_INDEX = 5              # FAIL 场景：故意缺这一天


def _ref_codes():
    """两池标的并集 —— 与 check_coverage_cliff 的参考集口径一致。"""
    from chipdeep.config.medical import CODES as MED
    from chipdeep.config.tech import CODES as TECH
    return sorted(set(TECH) | set(MED))


def _remove(path):
    for suffix in _SIDECARS:
        try:
            os.remove(path + suffix)
        except OSError:
            pass


class QualityGateToolTest(unittest.TestCase):
    def setUp(self):
        tag = "%s_%d" % (self._testMethodName[:24], os.getpid())
        self.raw_path = os.path.join(TMP_ROOT, "cdvq_%s_raw_data.db" % tag)
        self.tech_path = os.path.join(TMP_ROOT, "cdvq_%s_tech.db" % tag)
        self.medical_path = os.path.join(TMP_ROOT, "cdvq_%s_medical.db" % tag)
        for path in (self.raw_path, self.tech_path, self.medical_path):
            _remove(path)

    def tearDown(self):
        for path in (self.raw_path, self.tech_path, self.medical_path):
            _remove(path)

    # ── fixture ────────────────────────────────────────────────
    def _build_fixture(self, skip_day_index=None):
        """建 raw + 两池 predictions 的临时库；return 有序交易日列表。

        日期取"今天及之前 N_DAYS 个自然日"，使 [10] 覆盖瀑布只考察今天之前的
        交易日，且 [9] 标签覆盖有可打标窗口。所有表用 `schema.ensure()` 建，
        否则 [8] schema 漂移会误判 FAIL，构造不出全 PASS 场景。
        """
        today = datetime.date.today()
        days = [(today - datetime.timedelta(days=N_DAYS - 1 - i)).strftime("%Y%m%d")
                for i in range(N_DAYS)]
        ref = _ref_codes()
        self.assertGreater(len(ref), 100, "参考标的集过小，fixture 失去意义")
        # 可重复构建：清掉上一次的同名临时库（含 -wal/-shm）。
        for path in (self.raw_path, self.tech_path, self.medical_path):
            _remove(path)

        raw = sqlite3.connect(self.raw_path)
        try:
            schema.ensure(raw, "raw")
            raw.executemany("INSERT OR REPLACE INTO raw_cal VALUES(?,1)",
                            [(d,) for d in days])
            raw.executemany(
                "INSERT OR REPLACE INTO raw_daily VALUES(?,?,?,?,?,?,?,?)",
                [(c, d, 10.0, 10.0, 10.0, 10.0, 1.0, 1.0) for d in days for c in ref])
            raw.executemany(
                "INSERT OR REPLACE INTO raw_chips VALUES(?,?,?,?)",
                [(c, d, 10.0, 1.0) for d in days for c in ref])
            raw.executemany(
                "INSERT OR REPLACE INTO raw_perf VALUES(?,?,?,?)",
                [(c, d, 10.0, 50.0) for d in days for c in ref])
            raw.executemany(
                "INSERT OR REPLACE INTO raw_turnover VALUES(?,?,?)",
                [(c, d, 1.0) for d in days for c in ref])
            raw.commit()
        finally:
            raw.close()

        for path in (self.tech_path, self.medical_path):
            con = sqlite3.connect(path)
            try:
                schema.ensure(con, "predictions")
                rows = []
                for i, day in enumerate(days):
                    if i == skip_day_index:
                        continue
                    filled = i < N_DAYS - 10      # 仅 T+10 已在日历内的行可打标
                    rows.extend(
                        (c + "_" + day, c, day, 10.0, 3, 0.0, 50, "D1", 0.0,
                         None, None,
                         1 if filled else None, 1.0 if filled else None,
                         "短线强势", 3)
                        for c in ref)
                con.executemany(
                    "INSERT INTO predictions(run_id, ts_code, T_day, price_T, stars, "
                    "cgs, wr, D1_pattern, regime_5d, correct5, chg5, correct10, chg10, "
                    "struct_short, cap_short) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
                con.commit()
            finally:
                con.close()
        return days

    # ── 被测入口 ───────────────────────────────────────────────
    def _run_main(self, *argv):
        """monkeypatch 模块级 RAW_DB / pool_db 后调用 main()，捕获 stdout。"""
        def fake_pool_db(name):
            return {"tech": self.tech_path, "medical": self.medical_path}[name]

        out = io.StringIO()
        with mock.patch.object(gate, "RAW_DB", self.raw_path), \
                mock.patch.object(gate, "pool_db", fake_pool_db), \
                mock.patch.object(sys, "argv", ["verify_data_quality.py"] + list(argv)), \
                redirect_stdout(out):
            rc = gate.main()
        return rc, out.getvalue()

    @staticmethod
    def _parse_single_json_line(out):
        text = out.strip()
        lines = text.splitlines()
        if len(lines) != 1:
            raise AssertionError(
                "JSON 模式必须只输出一行，实际 %d 行: %r" % (len(lines), out))
        return json.loads(lines[0])

    def _assert_json_contract(self, payload, rc):
        for key in ("pass", "warn", "fail", "checks", "generated_at", "exit_code"):
            self.assertIn(key, payload, "JSON 缺少字段 %r: %r" % (key, payload))
        self.assertIsInstance(payload["checks"], list)
        self.assertEqual(payload["exit_code"], rc,
                         "exit_code 字段必须与进程退出码一致")
        counts = {"PASS": 0, "WARN": 0, "FAIL": 0}
        for item in payload["checks"]:
            self.assertEqual(set(item), {"level", "section", "message"},
                             "check 项字段应为 level/section/message: %r" % (item,))
            self.assertIn(item["level"], counts)
            self.assertTrue(item["section"])
            self.assertTrue(item["message"])
            counts[item["level"]] += 1
        self.assertEqual(payload["pass"], counts["PASS"])
        self.assertEqual(payload["warn"], counts["WARN"])
        self.assertEqual(payload["fail"], counts["FAIL"])
        self.assertIsInstance(payload["generated_at"], str)
        self.assertTrue(payload["generated_at"])

    # ── AC-3 / AC-2：FAIL 场景 ─────────────────────────────────
    def test_json_fail_scenario_exit_code_one_and_parseable(self):
        self._build_fixture(skip_day_index=GAP_DAY_INDEX)
        rc, out = self._run_main("--json")

        self.assertEqual(rc, 1, "存在覆盖缺口时应返回退出码 1")
        payload = self._parse_single_json_line(out)
        self._assert_json_contract(payload, rc)
        self.assertGreater(payload["fail"], 0)

        fails = [c for c in payload["checks"] if c["level"] == "FAIL"]
        self.assertTrue(any(c["section"] == "[1] 覆盖度" for c in fails),
                        "覆盖缺口未被判 FAIL: %r" % fails)
        self.assertTrue(any("缺" in c["message"] for c in fails),
                        "FAIL 项 message 应可读: %r" % fails)

    # ── AC-3 / AC-2：全 PASS 场景 ──────────────────────────────
    def test_json_all_pass_scenario_exit_code_zero(self):
        self._build_fixture()
        rc, out = self._run_main("--json")

        self.assertEqual(rc, 0, "全 PASS 场景应返回退出码 0")
        payload = self._parse_single_json_line(out)
        self._assert_json_contract(payload, rc)
        self.assertEqual(payload["fail"], 0)
        self.assertEqual(payload["warn"], 0, "PASS 场景不应有 WARN: %r" % payload["checks"])
        self.assertGreater(payload["pass"], 0)

    def test_fail_then_pass_same_process_does_not_leak_results(self):
        """同一进程先 FAIL 后 PASS：`main()` 必须清空上一轮 results。"""
        self._build_fixture(skip_day_index=GAP_DAY_INDEX)
        rc_fail, out_fail = self._run_main("--json")
        self.assertEqual(rc_fail, 1)
        self.assertGreater(json.loads(out_fail.strip())["fail"], 0)

        # 复用同一对临时库路径：重建为全 PASS fixture（覆盖写）。
        self._build_fixture()
        rc_pass, out_pass = self._run_main("--json")
        payload = json.loads(out_pass.strip())
        self.assertEqual(rc_pass, 0,
                         "第二轮仍受上一轮 FAIL 污染: %r" % payload["checks"])
        self.assertEqual(payload["fail"], 0)
        self.assertEqual(payload["exit_code"], 0)

    # ── AC-2：人类文本模式不变 ─────────────────────────────────
    def test_human_readable_output_is_unchanged(self):
        self._build_fixture()
        rc, out = self._run_main()
        self.assertEqual(rc, 0)

        self.assertIn("=== chip-deep 数据质量门禁 v3.0 ===", out)
        self.assertIn("--- tech 池 (", out)
        self.assertIn("--- medical 池 (", out)
        self.assertIn("=== 检查明细 ===", out)
        self.assertIn("=== 总结 ===", out)
        self.assertIn("PASS=", out)
        self.assertNotIn('"checks"', out, "默认人类文本模式不得输出 JSON")
        with self.assertRaises(ValueError):
            json.loads(out)

    def test_quiet_mode_still_prints_summary_only(self):
        self._build_fixture()
        rc, out = self._run_main("--quiet")
        self.assertEqual(rc, 0)

        self.assertIn("=== 总结 ===", out)
        self.assertNotIn("=== 检查明细 ===", out, "--quiet 不应输出检查明细")
        self.assertNotIn("--- tech 池 (", out, "--quiet 不应输出池标题")

    def test_json_and_human_modes_agree_on_fail_count(self):
        """同一 fixture 下，JSON 的 FAIL 计数与人类文本总结行一致。"""
        self._build_fixture(skip_day_index=GAP_DAY_INDEX)
        rc_json, out_json = self._run_main("--json")
        rc_text, out_text = self._run_main()

        payload = json.loads(out_json.strip())
        self.assertEqual((rc_json, rc_text), (1, 1))
        self.assertIn("FAIL=%d" % payload["fail"], out_text)
        self.assertIn("PASS=%d" % payload["pass"], out_text)


if __name__ == "__main__":
    unittest.main(verbosity=2)

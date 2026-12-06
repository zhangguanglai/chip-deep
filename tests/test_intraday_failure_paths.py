"""盘中失败路径测试（TASK-0004）—— 锁定"降级必须可见"。

`chipdeep/apps/intraday.py` 原有 5 处静默降级（`except Exception: pass` /
`chips_ready = False`）：数据源异常时输出看起来和正常结果一样。现在每处降级都必须
① `logging.warning`（带股票代码与异常摘要）② 在返回结构里写 `degraded` / `data_quality`，
二者缺一不可。

离线可运行：本机/CI 没有 numpy、tushare 时，注入最小替身后加载被测模块，从而**真实执行**
`analyze_intraday()` 的降级分支（而不是 skip）；依赖齐备的环境走真实导入。被测逻辑本身
不 mock，只替换数据源与 T-1 分析入口。

运行：
    python -m pytest tests/test_intraday_failure_paths.py -q
    python tests/test_intraday_failure_paths.py -v
"""
import ast
import importlib.util
import os
import sys
import types
import unittest
from contextlib import contextmanager
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

INTRADAY_PATH = os.path.join(ROOT, "chipdeep", "apps", "intraday.py")
MODULE_NAME = "chipdeep.apps.intraday"
MM_NAME = "chipdeep.primitives.market_momentum"
TS_CODE = "600000.SH"


# ── 被测模块加载：缺第三方依赖时注入替身，让失败路径真实执行 ──────────────
def _real_deps_importable():
    try:
        import numpy  # noqa: F401
        import tushare  # noqa: F401
        import chipdeep.engine.core  # noqa: F401
    except Exception:  # noqa: BLE001 - 这里只探测依赖是否齐备
        return False
    return True


@contextmanager
def _patched_module(name, module):
    saved = sys.modules.get(name)
    sys.modules[name] = module
    try:
        yield
    finally:
        if saved is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = saved


def _load_intraday_under_test():
    if _real_deps_importable():
        import chipdeep.apps.intraday as real_module
        return real_module
    core = types.ModuleType("chipdeep.engine.core")
    core.VERSION = "test-stub"
    core.analyze = core.analyze_one = lambda *a, **k: {}
    with _patched_module("numpy", types.ModuleType("numpy")), \
            _patched_module("tushare", types.ModuleType("tushare")), \
            _patched_module("chipdeep.engine.core", core):
        spec = importlib.util.spec_from_file_location(MODULE_NAME, INTRADAY_PATH)
        module = importlib.util.module_from_spec(spec)
        sys.modules[MODULE_NAME] = module
        try:
            spec.loader.exec_module(module)
        finally:
            sys.modules.pop(MODULE_NAME, None)   # 不把替身支撑的模块留给同进程其它测试
    return module


INTRADAY = _load_intraday_under_test()
_OPEN_DAYS = sorted("2026%02d%02d" % (m, d) for m in range(1, 3) for d in range(1, 26))


# ── 极小 DataFrame / Provider 替身（只实现 intraday.py 实际用到的操作） ────
class _Mask(object):
    def __init__(self, column, value):
        self.column, self.value = column, value


class _Series(object):
    def __init__(self, column, values):
        self.column, self.values = column, list(values)

    def __eq__(self, other):
        return _Mask(self.column, other)

    def tolist(self):
        return list(self.values)


class _ILoc(object):
    def __init__(self, rows):
        self.rows = rows

    def __getitem__(self, index):
        return self.rows[index]


class _Frame(object):
    """支撑 `df[df['is_open'] == 1]['cal_date'].tolist()` / `len(df)` / `df.iloc[0][col]`。"""

    def __init__(self, rows):
        self.rows = list(rows)

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, key):
        if isinstance(key, _Mask):
            return _Frame([r for r in self.rows if r.get(key.column) == key.value])
        return _Series(key, [r.get(key) for r in self.rows])

    @property
    def iloc(self):
        return _ILoc(self.rows)


def _t1_result():
    """`analyze()`（T-1 全量分析）的稳定替身返回值。"""
    return {
        'ts_code': TS_CODE, 'price': 10.0, 'price_prev': 9.8, 'wr': 50.0,
        'stars': 4, 'struct': '锁仓拉升', 'struct_short': '短线强势↑↑',
        'D1': 3.0, 'D2': 0.4, 'D3': 1.0, 'D7': 0.3, 'cgs': 10.0,
        'peak_now_price': 10.2, 'mig_up': True, 'D7_label': '',
    }


class _FakeProvider(object):
    """按字段编排的 provider：正常返回 / 返回空数据 / 抛异常。"""

    def __init__(self, fail=(), empty=()):
        self.fail, self.empty = set(fail), set(empty)

    def _reply(self, field, rows):
        if field in self.fail:
            raise RuntimeError("%s 模拟数据源失败" % field)
        return _Frame([] if field in self.empty else rows)

    def cyq_chips(self, **_kw):
        return self._reply('cyq_chips', [{'ts_code': TS_CODE, 'trade_date': '20261204'}])

    def trade_cal(self, **_kw):
        rows = [{'cal_date': d, 'is_open': 1} for d in _OPEN_DAYS]
        rows.append({'cal_date': '20260131', 'is_open': 0})   # 非交易日，验证日历过滤
        return _Frame(rows)

    def daily(self, **_kw):
        return self._reply('daily', [{'close': 10.5, 'high': 10.8, 'low': 10.1, 'vol': 120000.0}])

    def daily_basic(self, **_kw):
        return self._reply('daily_basic', [{'turnover_rate': 7.5}])

    def cyq_perf(self, **_kw):
        return self._reply('cyq_perf', [{'winner_rate': 62.0, 'weight_avg': 10.3}])

    def moneyflow(self, **_kw):
        return self._reply('moneyflow', [{
            'buy_elg_amount': 3000.0, 'buy_lg_amount': 2000.0,
            'sell_elg_amount': 1000.0, 'sell_lg_amount': 500.0,
        }])


_MM_STUB = types.ModuleType(MM_NAME)
_MM_STUB._market_momentum = lambda *a, **k: (0, None, None, None)


# ── 静态契约：源码里不允许再出现静默降级 ──────────────────────────────────
class TestNoSilentDegradationInSource(unittest.TestCase):
    """AC-4 的测试级锁定：不得出现"只有 pass"的异常处理器。"""

    @classmethod
    def setUpClass(cls):
        with open(INTRADAY_PATH, encoding="utf-8") as fh:
            cls.source = fh.read()
        cls.tree = ast.parse(cls.source, INTRADAY_PATH)

    def test_no_handler_body_is_only_pass(self):
        offenders = [n.lineno for n in ast.walk(self.tree)
                     if isinstance(n, ast.ExceptHandler)
                     and all(isinstance(s, (ast.Pass, ast.Continue, ast.Break)) for s in n.body)]
        self.assertEqual(offenders, [], "仍是静默异常处理器（行号）: %s" % offenders)

    def test_five_degradation_sites_log_and_mark(self):
        for field in ('chips', 'turnover', 'winner_rate', 'moneyflow', 'fused_signal'):
            self.assertIn("_log_degraded('%s'" % field, self.source,
                          "%s 降级未记录 warning" % field)
            self.assertIn("_record_degraded(degraded, data_quality, '%s'" % field,
                          self.source, "%s 降级未登记到返回结构" % field)


# ── 运行时失败路径：真实执行 analyze_intraday()，只替换数据源与分析入口 ────
class IntradayFailurePathCase(unittest.TestCase):
    def setUp(self):
        for patcher in (
            mock.patch.object(INTRADAY, 'analyze', return_value=_t1_result()),
            mock.patch.object(INTRADAY, 'intraday_fused_signal', return_value='🟢 强共振'),
            mock.patch.object(INTRADAY, '_sina_realtime', return_value=None),
            mock.patch.dict(sys.modules, {MM_NAME: _MM_STUB}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_analysis(self, provider, **kwargs):
        with mock.patch.object(INTRADAY, 'get_provider', return_value=provider):
            return INTRADAY.analyze_intraday(TS_CODE, **kwargs)

    def warnings_for(self, logs, field):
        return [line for line in logs.output if 'field=%s' % field in line]


class TestChipsDegradation(IntradayFailurePathCase):
    """AC-2：筹码接口异常 → 走 estimated，且异常与空数据可区分。"""

    def test_cyq_chips_exception_marks_unavailable(self):
        provider = _FakeProvider(fail=['cyq_chips'])
        with self.assertLogs(MODULE_NAME, level='WARNING') as logs:
            r = self.run_analysis(provider)

        self.assertEqual(r['mode'], 'estimated')
        self.assertTrue(r['chip_estimated'])
        self.assertEqual(r['data_quality']['chips'], 'unavailable')
        self.assertIn('chips', r['degraded'])
        chips_warnings = self.warnings_for(logs, 'chips')
        self.assertTrue(chips_warnings, "筹码异常未产生 warning: %s" % logs.output)
        self.assertIn(TS_CODE, chips_warnings[0], "warning 未带股票代码")
        self.assertIn('RuntimeError', chips_warnings[0], "warning 未带异常摘要")

    def test_cyq_chips_empty_data_is_distinguishable_from_exception(self):
        r = self.run_analysis(_FakeProvider(empty=['cyq_chips']))

        self.assertEqual(r['mode'], 'estimated')
        # 空数据是"今日未发布"的正常状态，不能记成 unavailable/降级
        self.assertEqual(r['data_quality']['chips'], 'empty')
        self.assertNotIn('chips', r.get('degraded', []))


class TestOptionalFieldDegradation(IntradayFailurePathCase):
    """AC-3：可选字段异常 → 逐字段标注，且默认值仍生效。"""

    def test_all_optional_sources_failing_marks_each_field(self):
        provider = _FakeProvider(fail=['daily_basic', 'cyq_perf', 'moneyflow'],
                                 empty=['cyq_chips'])
        with self.assertLogs(MODULE_NAME, level='WARNING') as logs:
            r = self.run_analysis(provider)

        self.assertEqual(set(r['degraded']), {'turnover', 'winner_rate', 'moneyflow'})
        self.assertEqual(r['data_quality']['turnover'], 'default')
        self.assertEqual(r['data_quality']['winner_rate'], 'stale')
        self.assertEqual(r['data_quality']['moneyflow'], 'default')
        # 回退行为本身不变：换手率 5.0、胜率沿用 T-1、资金流 0.0
        self.assertEqual(r['turnover'], 5.0)
        self.assertEqual(r['wr'], 50.0)
        self.assertEqual(r['mf_net'], 0.0)
        for field in ('turnover', 'winner_rate', 'moneyflow'):
            self.assertTrue(self.warnings_for(logs, field), "%s 降级未产生 warning" % field)

    def test_single_field_failure_does_not_taint_others(self):
        provider = _FakeProvider(fail=['moneyflow'], empty=['cyq_chips'])
        r = self.run_analysis(provider)

        self.assertEqual(r['degraded'], ['moneyflow'])
        self.assertEqual(r['data_quality']['moneyflow'], 'default')
        self.assertEqual(r['turnover'], 7.5)   # 其它可选字段仍取真实值
        self.assertEqual(r['wr'], 62.0)


class TestFusedSignalDegradation(IntradayFailurePathCase):
    """展示性融合标签异常：不阻断结果，但要留痕。"""

    def test_fused_signal_exception_is_marked(self):
        with mock.patch.object(INTRADAY, 'intraday_fused_signal',
                               side_effect=RuntimeError('label boom')):
            with self.assertLogs(MODULE_NAME, level='WARNING') as logs:
                r = self.run_analysis(_FakeProvider(empty=['cyq_chips']))

        self.assertEqual(r['data_quality']['fused_signal'], 'unavailable')
        self.assertIn('fused_signal', r['degraded'])
        self.assertNotIn('fused_signal', r)     # 保持原有"缺失"语义
        self.assertEqual(r['turnover'], 7.5)    # 且不影响其它字段
        self.assertTrue(self.warnings_for(logs, 'fused_signal'))


class TestUnrecoverablePath(IntradayFailurePathCase):
    """不可恢复（今日行情完全缺失）：明确标注，而不是抛异常或给正常数字。"""

    def test_today_quote_unavailable_returns_explicit_not_ready(self):
        r = self.run_analysis(_FakeProvider(empty=['cyq_chips', 'daily']))

        self.assertEqual(r['mode'], 'estimated')
        self.assertEqual(r['chip_quality'], '今日数据未就绪')
        self.assertEqual(len(r['alerts']), 1)
        self.assertIn('今日行情数据尚未就绪', r['alerts'][0])
        self.assertEqual(r['data_quality']['chips'], 'empty')


if __name__ == "__main__":
    unittest.main(verbosity=2)

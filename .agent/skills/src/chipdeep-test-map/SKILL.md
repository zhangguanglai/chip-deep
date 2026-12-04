---
name: chipdeep-test-map
description: 把 chip-deep 的改动映射到正确的测试命令、skip 理由和验收证据。
---

# 测试地图与验收命令

## 何时使用

开发自测、独立验证、CI 失败定位时使用。

## 8 个测试文件

| 文件 | 覆盖 |
|:--|:--|
| `tests/test_guards.py` | 语义守卫、静默异常、路径权威 |
| `tests/test_data_safety.py` | 数据安全、schema、写入列 |
| `tests/test_static.py` | 静态编译、常量、模块边界 |
| `tests/test_star_rules.py` | `base_stars()` 规则 |
| `tests/test_contract.py` | 返回值契约、字段完整性 |
| `tests/test_golden.py` | 黄金基线逐字段 |
| `tests/test_struct_direction.py` | 结构方向映射 + 源码漂移守卫 |
| `tests/test_intraday_static.py` | intraday 惰性 provider + 融合标签 |

## 命令

```powershell
python -m ruff check . --no-cache
python tests/test_guards.py
python tests/test_data_safety.py
python tests/test_static.py
python tests/test_star_rules.py
python tests/test_contract.py
python tests/test_golden.py
python tests/test_struct_direction.py
python tests/test_intraday_static.py
```

## skip 规则

- `test_contract` / `test_golden` 缺 DB 或 `TUSHARE_TOKEN` 时 skip 合法。
- 新增测试不得依赖网络；缺依赖时只允许 `ModuleNotFoundError` 且仅放过 `numpy/tushare/pandas`。
- CI 必须至少执行无依赖的静态/纯函数断言；0 tests 仍绿视为失败。

## 输出

`test-report.md`：命令、退出码、通过/失败/跳过数、关键输出、结论。

# Spec: 医药医疗股票池筹码动能策略

## Goal
在不影响现有科技池（170只）的前提下，新增医药医疗股票池（50只），实现池独立的 regime_5d 计算、cgs 阈值校准、星级评分，并写入独立数据库。

## Design Decisions
| 决策 | 选择 | 理由 |
|:--|:--|:--|
| 数据库 | **独立 medical.db** | 现有 18,885 行零变更 |
| 引擎修改 | core.py 加 `_cgs_strong` 参数 | 最小侵入，默认值保证兼容 |
| 动量计算 | 独立 medical_momentum.py | 不混入科技股 regime |
| 配置 | config.toml 加 `[pools.medical]` | 不破坏现有 `[batch]` |
| 目录 | `pools/` 独立目录 | 不干扰核心文件 |

## Files to Modify
1. `core.py` — 新增 `_cgs_strong` 参数（默认 10），替换 3 处 cgs≥10 硬编码
2. `config.toml` — 新增 `[pools.medical]` 配置

## Files to Create
3. `pools/__init__.py` — 统一入口
4. `pools/config_medical.py` — 医药池配置
5. `pools/medical_momentum.py` — 医药池动量
6. `pools/run_medical.py` — 每日扫描 + 报告

## Acceptance Criteria
| # | Criterion | Verification |
|:--|:--|:--|
| 1 | 科技池分析结果不变 | 对比改动前后 600522.SH 的 stars/pattern |
| 2 | 医药池可独立扫描 | `python -m pools.run_medical` 输出报告 |
| 3 | 医药池 regime 与科技池不同 | 同一交易日两池 regime 值不同 |
| 4 | medical.db 行数 > 0 | 医药股分析后写入 |

## Tasks
| # | Task | Verification |
|:--|:--|:--|
| 1 | core.py: 加 `_cgs_strong` 参数 + 替换硬编码 | 科技池分析结果不变 |
| 2 | config.toml: 加 `[pools.medical]` | `toml.load` 可读 |
| 3 | pools/config_medical.py | 导入不报错 |
| 4 | pools/medical_momentum.py | 返回 50 只池均 |
| 5 | pools/__init__.py | `analyze_for_pool()` 工作 |
| 6 | pools/run_medical.py | 输出星级报告 |
| 7 | 验证科技池不受影响 | core.py 改动前 vs 后 |

## Execution
Execute tasks in order. After each: verify, mark complete, continue.

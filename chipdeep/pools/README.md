# pools/ — 池专属逻辑

> ⚠️ **v2.9.1 起：池「配置」已全部迁至 `configs/`。本包只保留池专属「逻辑」。**

## 现状

| 文件 | 职责 |
|:--|:--|
| `medical_momentum.py` | 医疗池专属 regime_5d 计算（独立于科技池，不混入科技股） |
| `__init__.py` | 包入口 |

## 配置去哪了

| 池 | 权威配置 | 内容 |
|:--|:--|:--|
| 科技 | `configs/tech.py` | `CODES`（读 `config.toml[batch].stocks`）、`DB`、`CGS_STRONG=10`、`NAME` |
| 医疗 | `configs/medical.py` | `CODES`（215 只，硬编码）、`DB`、`CGS_STRONG=10`、`REGIME_BASE=0`、`NAME` |

**每个参数只有一处权威。** `core.py` 的医疗池星级分支不使用 `_cgs_strong`（仅科技池分支使用）。

## 历史沿革（含教训）

本包最初（v2.0）设计为医疗池的**独立目录**，含 `config_medical.py`（配置）+ `run_medical.py`（扫描）。

这带来了**三处配置口径不一致**：

| 位置 | 曾写的 `cgs_strong` | 曾持有的 codes |
|:--|:--|:--|
| `configs/medical.py` | 5 | — |
| `pools/config_medical.py` | **10**（实际生效） | **215 只**（实际生效） |
| `config.toml` `[pools.medical]` | 5 | 50 只（**已死**，无人读取） |

其中 `config.toml` 那份是 v2.9.1 前一直存在的**死配置**：代码从不读它，但它看起来像一份正常的池配置——
**一旦有人「整理配置」让代码去读它，医疗池会从 215 只塌成 50 只**。

**v2.9.1 已删除后两个入口**（`pools/config_medical.py` 与 `config.toml` 的 `[pools.medical]` 段），
配置只留 `configs/medical.py` 一处，并在 `tests/test_static.py` 加了 4 项**正向防线**：

- `test_cgs_strong_defined_only_in_configs` — `CGS_STRONG` 只允许在 `configs/` 定义
- `test_medical_pool_config_is_authoritative` — `configs/medical.py` 五项齐备
- `test_no_legacy_pool_config_entry` — `pools/config_medical.py` 不得复活
- `test_config_toml_has_no_medical_pool_section` — `config.toml` 不得再有 `[pools.medical]`

原始 v2.0 设计与实施记录见 `docs/analysis/20260629-medical-pool-design.md` 与
`docs/analysis/20260629-medical-pool-implementation.md`（历史文档，未随重构更新）。

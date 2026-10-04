# chip-deep · engine2.0

A股**筹码动能**监控引擎：基于 Tushare 的筹码分布（cyq_chips / cyq_perf）计算主力吸筹/派发动能，按**星级**输出每日信号，并保留完整回测飞轮。

当前为 **v2.9.1**（科技 / 医疗双池）。

> ### ⚠️ 有效性声明（必读）
> 本引擎的**信号有效性未被证实**。经 4 切分点 × 14 策略的稳健性复核，
> **没有任何策略通过全部切分点**，且存在**结构性可执行性死结**
> （有微弱优势的桶每天筛 76 只，可执行的桶又无优势）。
> **请把它当作"筹码形态观察工具"，不要作为交易依据。**
> 详见 `docs/methodology/negative_results.md`。

---

## 快速开始

```bash
cd engine2.0

# 1) 配置 Tushare token（环境变量，勿写入文件）
export TUSHARE_TOKEN=xxxxxxxx        # PowerShell: $env:TUSHARE_TOKEN="xxxx"

# 2) 每日全量扫描（含缺数据自动下载）
python run_daily.py --pool tech       # 科技池 171 只 -> data/tech.db
python run_daily.py --pool medical    # 医疗池 215 只 -> data/medical.db
python run_daily.py --pool all        # 两池

# 3) 生成批量报告
python gen_batch_report.py 20260918                       # 科技池
python -c "from gen_batch_report import generate; generate('20260918','medical')"

# 4) 个股深度报告
python -c "from report import format_full_report; from core import analyze_one; print(format_full_report(analyze_one('688143.SH')))"

# 5) 走势图
python price_trend_chart.py 688143.SH 10
```

## 质量与防伪工具（**重要，勿跳过**）

| 工具 | 用途 |
|:--|:--|
| `capacity_check.py` | **可执行性筛查**（秒级·只读）：每个信号桶每日筛出几只？先跑这个，再跑回测 |
| `verify_data_quality.py` | 数据质量门禁：覆盖度 / NULL / 一致性 / 越界 / 血缘 / schema。退出码 0=通过 |
| `backtest_guard.py` | **回测防伪门禁**：多开工日 + 随机对照 + 多切分点（`--splits`）稳健性矩阵 |

```bash
python capacity_check.py --pool tech          # 容量/可执行性（先跑，最便宜）
python verify_data_quality.py                 # 两池数据体检
python backtest_guard.py --pool tech          # 全部内置策略的防伪检验（默认跨周期两段）
python backtest_guard.py --pool tech --splits auto    # 多切分点稳健性矩阵
python backtest_guard.py --pool tech --strategy sig_4 --offsets 20 --sims 2000
```

> ### ⚠️ 回测纪律（血的教训）
> 本项目曾用**单一调仓日历**评估组合表现，得出过 `+70%`、`+94%` 等结论 —— 事后发现同一策略只把调仓起点挪几天，结果能从 **−24.71% 变到 +70.08%**（标准差 33.6）。
> **因此：任何组合层面的"累计收益/回撤"结论，必须先用 `backtest_guard.py` 过 20 个开工日 + 随机对照。** 未通过门禁的数字不得作为策略依据。

## 方法论与负结论（**本项目最有价值的产出**）

| 文档 | 内容 |
|:--|:--|
| [`docs/methodology/falsification_playbook.md`](docs/methodology/falsification_playbook.md) | **策略证伪手册**：8 条防自欺检查（多切分点 / 随机对照 / 容量 / golden 基线 / 证据先于结论…），每条都附本项目真实抓到的案例 + 应用场景矩阵 |
| [`docs/methodology/negative_results.md`](docs/methodology/negative_results.md) | **负结论登记册**：8 条已被严格检验的否定结论（含"什么情况下可推翻"），用于排除法，避免重复踩坑 |
| [`docs/methodology/new_factor_guide.md`](docs/methodology/new_factor_guide.md) | **新因子接入指南**：验证一个新想法要改哪里、改几行、有哪些坑（含前视偏差 / 位置元组陷阱 / 改造建议） |

> **为什么这两个文档比引擎重要**：散户亏损的主因不是"没有策略"，而是**无法判断策略是真的还是运气**。
> 这套方法论能在**数小时内**回答"这个想法值不值得投入"，且**不绑定筹码数据** —— 可用于验证任何新策略。

## 测试与 CI

```bash
python engine2.0/tests/test_static.py       # 静态回归（14 项，仅标准库，<2s）
python engine2.0/tests/test_star_rules.py   # 星级规则矩阵（20 项，纯函数）
python engine2.0/tests/test_contract.py     # 返回值契约（5 项，静态部分 CI 可跑）
python engine2.0/tests/test_golden.py       # 端到端黄金回归（需 data/*.db）
```

| 项 | 说明 |
|:--|:--|
| `tests/test_static.py` | 静态回归：符号存在性 / 裸 except / 配置单一来源 / schema / **相对路径禁令** / **密钥禁令** |
| `tests/test_star_rules.py` | `core.base_stars()` 规则矩阵 —— 策略核心规则可被独立测试 |
| `tests/test_contract.py` | **返回值契约**：返回字段 ⊆ `models.SignalResult` 声明（双向），必备字段齐全 |
| `tests/test_golden.py` | `analyze_one` 输出必须与 `tests/golden_baseline.json` 逐字段一致 —— **重构安全网** |
| `models.py` | `SignalResult` 契约（90 字段 TypedDict）+ `REQUIRED_FIELDS` |
| `requirements.txt` | 运行依赖声明 |
| `.github/workflows/ci.yml` | push / PR 自动跑 `compileall` + 静态测试 |

**已建立的回归防线**：

| 编号 | 防线 | 背景 |
|:--|:--|:--|
| P0-A | 包级导出符号必须真实存在（AST 校验） | 原 `__init__.py` 引用了 4 个不存在的符号 |
| P0-B | 全项目禁止裸 `except`；`run_daily` 必须收集分析错误 | `except: pass` 曾使 5 个交易日的信号**静默消失** |
| P0-C | 池配置单一来源（`CGS_STRONG` 不得本地重复定义） | 同一参数曾在两处取不同值（5 vs 10） |
| P1 | 禁止相对路径访问 `data/`（须 `os.path.join(__file__, ...)`） | 相对路径使 `turnover_today` 从非项目目录运行时**静默变 0** |
| P1 | 禁止配置中出现明文密钥 | `config.toml` 曾含明文 Tushare token（且从未被读取） |
| P1 | 返回值字段必须与 `SignalResult` 契约一致 | 90 字段巨型 dict 曾无任何契约约束 |
| P1 | 所有组合层结论必须过 `backtest_guard.py` | 单一调仓日历曾产出从 −24.7% 到 +70.1% 的"结论" |

---

## 目录结构

> v2.9.2 起代码已收纳进 **`chipdeep/` 包**（按分层组织），根目录只留入口与配置。

```
engine2.0/
├── chipdeep/                  ★ Python 包（分 6 层）
│   ├── paths.py               ★ 唯一路径权威（ROOT/DATA_DIR/RAW_DB/CONFIG_TOML）
│   ├── primitives/            原语层：chip_momentum · market_momentum · models
│   ├── storage/               数据层：raw_data · provider · db_writer · log_setup
│   ├── engine/                引擎层：core（analyze + base_stars）
│   ├── apps/                  应用层：run_daily · report · gen_batch_report · intraday
│   │                                  price_trend_chart · chip_chart · add_stock
│   ├── tools/                 工具层：backtest_guard · capacity_check · verify_data_quality
│   │                                  download_today · backfill_tech_gaps · compute_grade
│   ├── config/                配置层（唯一权威）：tech.py · medical.py
│   └── pools/                 池专属逻辑：medical_momentum
│
├── run_daily.py               ┐
├── backtest_guard.py          │ 兼容入口（薄 wrapper）
├── capacity_check.py          │ 保持 `python run_daily.py --pool tech` 可用
├── verify_data_quality.py     ┘
│
├── tests/                     ★ 40 项测试（static 14 / star_rules 20 / contract 5 / golden 1）
├── schema/                    DDL 落盘（predictions 52 列 / raw_data 6 表）
├── docs/
│   ├── methodology/           ★ 方法论资产（证伪手册 / 负结论 / 接入指南）
│   ├── analysis/              策略分析报告（含证伪记录）
│   └── reports/               批量报告归档
├── 项目交付/                   PRD / 技术方案 / 测试报告 / 结案报告
├── archive/                   历史归档（v2.7 文档 · LEGACY · reasonix 产物）
├── data/                      ★ 运行时数据（.gitignore，不入库；1.6 GB）
├── config.toml                池标的列表等
├── architecture.md            架构设计（v2.9）
├── chip_deep_ops_manual.md    运维手册
└── requirements.txt
```

**调用方式**（两种等价）：

```bash
# ① 兼容入口（推荐，与重构前一致）
python run_daily.py --pool tech
python capacity_check.py --pool tech
python backtest_guard.py --pool tech --splits auto

# ② 包内直接调用（python -m）
python -m chipdeep.apps.run_daily --pool tech
python -m chipdeep.tools.capacity_check --pool tech
```

## 数据层

| DB | 内容 | 说明 |
|:--|:--|:--|
| `data/raw_data.db` | `raw_daily` / `raw_perf` / `raw_chips` / `raw_turnover` / `raw_basic` / `raw_cal` | Tushare 缓存层，两池共用（~1.6 GB） |
| `data/tech.db` | `predictions`（52 列） | 科技池信号 + 回测字段 |
| `data/medical.db` | `predictions`（52 列） | 医疗池信号 + 回测字段 |

> 三个 DB 均在 `.gitignore` 中，**不入库**；由 `run_daily.py` / `download_today.py` 运行时生成。

`predictions` 关键列：`stars`(1-5) / `D1_pattern`(accumulate|drive_up|wash|distribute) / `cgs` / `wr` / `correct5|chg5` / `correct10|chg10` / `regime_5d` / `struct_short` / `cap_short` / `data_flag`。
详见 `schema/predictions.sql`。

## 关键设计

- **星级**由 `D1_pattern` + 池级 `regime` 决定；**科技池 5★ 只在熊市（池均跌）出现**，**医疗池牛市日最高 1★**（设计使然，非 bug）。
- **T+10 为主窗口**回测（`correct10` / `chg10`）。
- **系统风险熔断**：池均跌幅 > 2% 时 5★ 降为 4★。
- 分析历史日期必须显式传 `d_today_str`，否则会静默使用当日（见 `docs/` 与 LEGACY 记录）。

## 已知结论（经防伪门禁检验）

| 结论 | 状态 |
|:--|:--|
| "当日有信号 vs 无信号" 有真实区分度 | ✅ 通过（随机对照 99.8%） |
| `distribute` 模式应剔除 | ✅ 通过（随机对照 99.9%） |
| 星级排序（≥4★）在组合层面更优 | ❌ **未通过**（85.8%，且开工日敏感） |
| top-N / cgs 区间 / pattern 过滤 | ❌ 未通过 |
| 医疗池策略有效 | ❌ 无效 |
| 筹码信号可用于择时 | ❌ 个股内 alpha 系统性为负 |

详见 `docs/analysis/`（含 `backtest_guard_report_20260918.md` 可信度分级表）。

---

*本 README 由项目整理时生成；数据与结论以代码及 `docs/analysis/` 为准。*

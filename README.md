# chip-deep

A股**筹码动能**监控引擎：基于 Tushare 的筹码分布（cyq_chips / cyq_perf）计算主力吸筹/派发动能，按**星级**输出每日信号，并保留完整回测飞轮。

当前为 **v3.0.0**（科技 / 医疗双池）。v3.0.0 是"**方案 A：止血 + 冻结**"重构——
数据安全（标签不再被重扫清空）、导入纯度（无凭据也能跑测试）、路径与配置收敛。
实现说明与验收证据见 [`docs/analysis/refactor_impl_20261004.md`](docs/analysis/refactor_impl_20261004.md)，
代码评审见 [`docs/analysis/code_review_20261004.md`](docs/analysis/code_review_20261004.md)。

> 🤖 **Agent 研发小队**：组织/流程/部署见 [`docs/agent-squad/README.md`](docs/agent-squad/README.md)，
> Agent 进入仓库的硬约束与任务契约见 [`AGENTS.md`](AGENTS.md)。

> ### ⚠️ 有效性声明（必读）
> 本引擎的**信号有效性未被证实**。经 4 切分点 × 14 策略的稳健性复核，
> **没有任何策略通过全部切分点**，且存在**结构性可执行性死结**
> （有微弱优势的桶每天筛 76 只，可执行的桶又无优势）。
> **请把它当作"筹码形态观察工具"，不要作为交易依据。**
> 详见 `docs/methodology/negative_results.md`。

> ### 🧊 冻结声明（2026-10-05）
> **项目已冻结为观察工具，不再新增因子/字段。** 触发条件是项目自己定的止损线
> （"所有策略都过不了多切分点 → 冻结"），三条依据：
>
> 1. **样本恢复后梯度消失**：把回测标签从 43.7% 补到 **97.2%** 后，星级命中率
>    5★ **52.9%** ↔ 1★ **51.6%**（极差 1.4pp 且非单调）。此前"10pp 梯度"是
>    小样本 + 单一 2026 行情窗口的假象。
> 2. **唯一像 alpha 的东西是尾部现象**：≥4★ 相对 ≤3★ 每 10 日 +1.92%
>    （CI [+0.43%, +3.66%]，15/15 重采样稳健），但**剔除最好的 10% 交易日后 → −0.26%**。
> 3. **样本量硬约束**：全样本仅约 **37 个独立 T+10 持有期**；要可靠判定"每 10 日 +1%"
>    量级的真优势需约 **8 年**数据 —— 再多的工程优化都增加不了独立持有期。
>
> 15 个策略 × 3 个切分点 = **0/3 全部 FAIL**。复盘与"什么情况下可重启"见
> [`docs/analysis/retrospective_20261005.md`](docs/analysis/retrospective_20261005.md)。

---

## 快速开始

```bash
# 在仓库根目录执行（README 所在目录）

# 1) 配置 Tushare token（环境变量，勿写入文件）
export TUSHARE_TOKEN=xxxxxxxx        # PowerShell: $env:TUSHARE_TOKEN="xxxx"

# 2) 每日全量扫描（含缺数据自动下载）
python run_daily.py --pool tech       # 科技池 171 只 -> data/tech.db
python run_daily.py --pool medical    # 医疗池 215 只 -> data/medical.db
python run_daily.py --pool all        # 两池

# 3) 生成批量报告（v3.0.0 起 --report 真正生效）
python run_daily.py --pool tech --report

# 4) 个股深度报告
python -c "from chipdeep import analyze_one, format_full_report; print(format_full_report(analyze_one('688143.SH')))"

# 5) 走势图
python -m chipdeep.apps.price_trend_chart 688143.SH 10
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
# 全部 93 项；无需 TUSHARE_TOKEN，也无需第三方依赖（缺失时相关用例自动跳过）
python tests/test_guards.py        # 语义守卫 + mutation 自检（21 项，仅标准库）
python tests/test_data_safety.py   # 数据安全回归（13 项，临时小库，不碰 data/）
python tests/test_static.py        # 静态回归（13 项，仅标准库）
python tests/test_star_rules.py    # 星级规则矩阵（20 项，纯函数）
python tests/test_contract.py      # 返回值契约：键 + 类型 + schema（6 项，2 项需 DB/token）
python tests/test_golden.py        # 黄金基线覆盖 + 端到端回归（2 项，需 data/*.db + token）
python tests/test_struct_direction.py  # 结构方向映射（9 项，纯函数 + 源码守卫）
python tests/test_intraday_static.py   # 盘中模块静态契约 + 融合标签（9 项，AST/纯函数）

# 改动 core.py 之前：强制黄金回归**不可跳过**（否则它会静默 skip，安全网形同不存在）
CHIPDEEP_REQUIRE_GOLDEN=1 python tests/test_golden.py
python tests/regen_golden.py --dry-run   # 查看行为差异（不写文件）
```

| 项 | 说明 |
|:--|:--|
| `tests/test_guards.py` | **语义守卫**：静默吞异常（AST，非字符串匹配）/ 路径权威（禁止 `__file__` 推导）/ 重复 dict 键 / 惰性门面；每条守卫都带 **mutation 自检**（故意写坏必须报警） |
| `tests/test_data_safety.py` | 把"不可逆数据损失"固化为断言：upsert 不得清空标签、单事务写入、空目录建库可复现、标签语义 |
| `tests/test_static.py` | 符号存在性 / 裸 except / 配置单一来源 / schema 列名与列数 |
| `tests/test_star_rules.py` | `core.base_stars()` 规则矩阵 |
| `tests/test_contract.py` | 返回字段 ⊆ `models.SignalResult`（双向）**＋ 类型一致** ＋ 写入列 ⊆ schema |
| `tests/test_golden.py` | `analyze_one` 与基线**逐字段（89/例）**一致 + **基线覆盖全部产出字段**的断言 |
| `models.py` | `SignalResult` 契约（91 字段 TypedDict）+ `REQUIRED_FIELDS` |
| `.github/workflows/ci.yml` | push / PR 自动跑 `compileall` + **全部 8 个测试文件** |

**已建立的回归防线**（v3.0.0 起每条都经过"能否被绕过"的实测）：

| 编号 | 防线 | 背景 / v3.0.0 修正 |
|:--|:--|:--|
| P0-A | 包级导出符号必须真实存在（AST，只查**顶层**定义，并校验 `__all__`） | 原防线不查 `__all__`，且递归进嵌套作用域（函数内局部名即可满足） |
| P0-B | **静默吞异常**必须显式标注理由（`# noqa: BLE001 - <≥8 字说明>`），且有**数量棘轮** | ⚠️ 原防线只查裸 `except:`（全项目 0 处，**恒真**），18 处 `except Exception: pass` 全部放行 —— 这正是"turnover 静默为 0"能存活数月的原因。v3.0.0 起：识别 `pass`/`continue`/`return None`/`...` 四种"无可观测动作"形态、拒绝占位理由（`- x`/`- TODO`）、并设上限常数 `MAX_ANNOTATED_SILENT`，新增必须主动上调 |
| P0-C | 池配置单一来源（`CGS_STRONG` 不得本地重复定义） | 保持 |
| P1 | **路径权威**：`chipdeep/` 内除 `paths.py` 外禁止使用 `__file__`（含 `globals()['__file__']` 字符串形式） | ⚠️ 原防线用正则扫 `'data/`，并 `if "os.path.join" in line: continue` —— **恰好豁免**了 `core.py:816`/`report.py:28` 两个真缺陷（包化重构后静默失效）。根因是允许"自推位置"，现已从源头禁止 |
| P1 | 禁止配置中出现明文密钥 | 保持（扫描范围待扩展到 `.py`/`.yaml`/`.env`） |
| P1 | 返回值字段与**类型**必须与 `SignalResult` 一致 | v3.0.0 新增类型校验；原实现只比键名（`blr_weak: str` 实为 `bool` 也测不出） |
| P1 | 写入列必须 ⊆ `schema/*.sql`，且信号列 ∩ 标签列 = ∅ | v3.0.0 新增。**唯一写库路径 `db_writer` 此前 0 测试** |
| P1 | 所有组合层结论必须过 `backtest_guard.py` | 保持（工具未变；其方法学问题见评审报告 §3.1） |

> **v3.0.0 关于"防线"的一条教训**：`docs/methodology/falsification_playbook.md` 的 8 条检查
> 全部针对**策略结论**，没有一条针对**代码结论**。本次实测发现三条"看起来在守"的防线是恒真的
> （见上表 ⚠️ 行）。建议补充**规则 9**：任何"防线已建立"的声明，必须伴随一次
> **故意破坏该防线**的验证 —— 这正是 `tests/test_guards.py` 里 mutation 自检的由来。

---

## 目录结构

> v2.9.2 起代码已收纳进 **`chipdeep/` 包**（按分层组织），根目录只留入口与配置。

```
chip-deep/ (仓库根)
├── chipdeep/                  ★ Python 包（分 6 层 + 2 个叶子模块）
│   ├── __init__.py            ★ 惰性门面（导入零副作用，PEP 562）
│   ├── paths.py               ★ 唯一路径权威（ROOT/DATA_DIR/RAW_DB/CONFIG_TOML/pool_db）
│   ├── version.py             ★ 唯一版本号权威
│   ├── primitives/            原语层：chip_momentum · market_momentum · models
│   ├── storage/               数据层：schema（DDL 权威）· db（连接/事务）
│   │                                  raw_data · provider · db_writer（信号列）
│   │                                  labels（标签列）· log_setup
│   ├── engine/                引擎层：core（analyze + base_stars）
│   ├── apps/                  应用层：run_daily · report · gen_batch_report · intraday
│   │                                  price_trend_chart · chip_chart · add_stock
│   ├── tools/                 工具层：backtest_guard · capacity_check · verify_data_quality
│   │                                  download_today · backfill_tech_gaps
│   │                                  init_db（建库）· rebuild_labels（标签重建）· compute_grade
│   ├── config/                配置层（唯一权威）：params.py · tech.py · medical.py
│   └── pools/                 池专属逻辑：medical_momentum

> **列归属纪律（v3.0.0）**：`db_writer.SIGNAL_COLUMNS`（38 列）与
> `labels.LABEL_COLUMNS`（4 列）由**两个模块分别独占**，且由测试断言二者不相交。
> 此前 `INSERT OR REPLACE` 只写 38 列，会把其余 14 列（含全部回测标签）清成 NULL。
│
├── run_daily.py               ┐
├── backtest_guard.py          │ 兼容入口（薄 wrapper）
├── capacity_check.py          │ 保持 `python run_daily.py --pool tech` 可用
├── verify_data_quality.py     ┘
│
├── tests/                     ★ 93 项测试（guards 21 / data_safety 13 / static 13 / star_rules 20 / contract 6 / golden 2 / struct_direction 9 / intraday_static 9）
├── schema/                    DDL 落盘（predictions 52 列 / raw_data 6 表）
├── docs/
│   ├── agent-squad/           ★ Agent 研发小队：方案 / Runbook / 任务池 / AgentTeams 清单
│   ├── devops/                ★ CI/CD / 部署 / 运维 Runbook / 用户指引
│   ├── methodology/           ★ 方法论资产（证伪手册 / 负结论 / 接入指南）
│   ├── analysis/              策略分析报告（含证伪记录）
│   └── reports/               批量报告归档
├── docs/delivery/              冻结的交付包（PRD / 技术方案 / 测试报告 / 结案报告）
├── scripts/                   运维脚本（VM 引导 / 部署 / 数据迁移 / cron）+ analysis/
├── archive/                   历史归档（v2.7 文档 · LEGACY · reasonix · 已废弃手册）
├── data/                      ★ 运行时数据（.gitignore，不入库；1.6 GB）
├── pyproject.toml             ruff 等工具配置
├── config.toml                池标的列表等
├── architecture.md            架构设计（v2.9）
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

> **2026-10-05 更新**：标签样本恢复（tech T+10 43.7%→97.2%、medical 54.3%→98.2%）后重新核算，
> 前两条"✅"**未能复现**。详见 [`docs/analysis/star_ranking_20261005.md`](docs/analysis/star_ranking_20261005.md)。

| 结论 | 状态 |
|:--|:--|
| "当日有信号 vs 无信号" 有真实区分度 | ⚠️ **未能复现** —— 仅在全样本/`auto` 单一切分点下成立；`--splits 25%/50%/75%` 下三条切分点**全部 FAIL**（原 99.8% 出自另一次不可复现的运行） |
| `distribute` 模式应剔除 | ⚠️ **未能复现** —— 同上 0/3；且 `排除 distribute` 与 `全部信号≥1★` 实质是**同一条规则**（tech 池 28,542 行中仅差 341 行，238/381 天选股完全相同），原表把它们算成了两条独立结论 |
| 星级排序（≥4★）在组合层面更优 | ❌ **未通过** —— 恢复样本后 acc 曲线**近乎平坦**（5★ 52.9% ↔ 1★ 51.5%，极差 1.4pp，且非单调）；日级 ≥4★ 超额 +1.72pp 但胜率仅 54%，在约 37 个独立持有期下不显著 |
| ≥4★ 是否存在 beta 中性化的真 alpha | ❌ **否** —— 剥离 beta（各档 beta 平坦 1.1–1.2）与行业（解释约一半）后仍有 +1.9%/10日的池超额，且 block bootstrap CI 排除 0，**但剔除最好的 10% 交易日即转为 −0.26%** → 尾部现象，非可重复的 alpha。详见 [`docs/analysis/alpha_vs_beta_20261005.md`](docs/analysis/alpha_vs_beta_20261005.md) |
| top-N / cgs 区间 / pattern 过滤 | ❌ 未通过（15 策略 × 3 切分点 = **0/3 全部 FAIL**） |
| 医疗池策略有效 | ❌ 无效（1–4★ 各档 acc 44.1–46.7%，无排序；但 **0★ 42.2% 为最低档**） |
| 筹码信号可用于择时 | ❌ 个股内 alpha 系统性为负 |

**当前立场**：在恢复后的完整样本上，**没有任何策略通过任一多切分点稳健性检验**（15 策略 × 3 切分点，
全部 0/3）。本引擎应继续按 README 顶部声明使用——**筹码形态观察工具，不是交易依据**。

详见 `docs/analysis/`（含 `backtest_guard_report_20260918.md` 可信度分级表与 `cross_period_validation_20261003.md`）。

---

*本 README 由项目整理时生成；数据与结论以代码及 `docs/analysis/` 为准。*

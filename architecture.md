# chip-deep engine2.0 — 架构设计文档 (v2.9)

> ## ⚠️ 本文档已过期（v3.0.0 起）
>
> 本文描述的是 **v2.9 时期**的架构。2026-10-04 的 v3.0.0 "方案 A" 重构已改变以下事实，
> **请以代码与下列文档为准**：
>
> | 本文档中的说法 | v3.0.0 实际 |
> |:--|:--|
> | `configs/tech.py`、`configs/medical.py` | 实际路径为 `chipdeep/config/*.py`（本文档从未存在过 `configs/`） |
> | 数值参数在 `core.py` 的 `C` 字典 | 已统一到 `chipdeep/config/params.py`（唯一权威） |
> | DDL 在 `schema/*.sql`（人工维护） | `schema/*.sql` 现在是**被执行**的唯一 DDL 权威（`storage/schema.py`） |
> | `raw_data.py` 内联建表 | 已删除；连接/事务/建库统一到 `storage/db.py` + `tools/init_db.py` |
> | `db_writer` 用 `INSERT OR REPLACE` | 改为 `ON CONFLICT DO UPDATE`（原写法会清空 14 列，含全部回测标签） |
> | §二 的 21 个模块行数 | **19 个错误**（重新用 `ast` 量测：`core.py` 949 行、`analyze()` 621 行、`backtest_guard.py` 394 行、非 `__init__` 模块 25 个 / 4,365 行） |
> | §一/§七 "tests 38 项"、`test_static` 12 项 | TASK-0001 前为 **75 项**（static 13 / star_rules 20 / contract 6 / golden 2 / guards 21 / data_safety 13）；TASK-0001 后 93 项，见下行 |
> | §八 ADR-3"禁止裸 except" | 该防线实测**恒真**（只查 `except:`，18 处 `except Exception: pass` 全部放行）；语义守卫见 `tests/test_guards.py` |
> | §一/§七 测试数（历史） | **2026-12 TASK-0001 后为 93 项 / 8 个文件**；以 `README.md` 与 CI 为准 |
> | "回测输出与重构前逐字段一致" | 当时**无法验证**：基线只覆盖 18/86 字段，而失效字段恰在未覆盖的 69 个之中（见评审 §6.3） |
>
> **权威文档**：
> * 代码评审（6 个 P0 / 20 个 P1 + 防线实测台账）→ [`docs/analysis/code_review_20261004.md`](docs/analysis/code_review_20261004.md)
> * 重构架构方案（步 0–6、目标架构、验收标准）→ [`docs/analysis/refactor_plan_20261004.md`](docs/analysis/refactor_plan_20261004.md)
> * 本次实施报告（行为变更台账 + 验收证据）→ [`docs/analysis/refactor_impl_20261004.md`](docs/analysis/refactor_impl_20261004.md)

**更新**: 2026-10-04 | **代码规模**: 22 个模块 / 约 3,900 行 | **数据**: raw 1.6 GB + 两池各 381 天
**上一版**: v2.7 架构文档（见 `archive/v2.7/` 与 git 历史）

---

## 〇、v2.9.2 代码包化（目录结构）

**背景**：此前 22 个模块平铺在根目录，文档、配置、归档、入口混在一起，且
**35+ 处代码各自用 `os.path.dirname(__file__)` 推导路径** —— 文件一移动就失效，且**静默失败**
（历史上 `turnover_today` 长期为 0 正是此故）。

**重构后**：代码收纳进 `chipdeep/` 包，按 6 层组织；引入 **`paths.py` 作为唯一路径权威**。

```
chip-deep/ (仓库根)
├── chipdeep/
│   ├── paths.py         ★ 唯一路径权威（ROOT / DATA_DIR / RAW_DB / CONFIG_TOML / pool_db()）
│   ├── primitives/      原语层：chip_momentum · market_momentum · models
│   ├── storage/         数据层：raw_data · provider · db_writer · log_setup
│   ├── engine/          引擎层：core
│   ├── apps/            应用层：run_daily · report · gen_batch_report · intraday
│   │                             price_trend_chart · chip_chart · add_stock
│   ├── tools/           工具层：backtest_guard · capacity_check · verify_data_quality
│   │                             download_today · backfill_tech_gaps · compute_grade
│   ├── config/          配置层（唯一权威）：tech · medical
│   └── pools/           池逻辑：medical_momentum
├── <4 个兼容入口>.py      run_daily / backtest_guard / capacity_check / verify_data_quality
├── tests/ · schema/ · docs/ · archive/ · data/
└── config.toml · README.md · architecture.md · requirements.txt
```

**收益**：
1. 根目录从 **31 个文件 → 9 个**（4 个兼容入口 + 5 个文档/配置）
2. **路径脆弱性消除**：所有模块从 `paths.py` 取路径，不再各自推导
3. 分层与依赖方向一致（见第三节），可读性显著提升

**接口兼容**：`python run_daily.py --pool tech` 等**调用方式不变**（根目录有薄 wrapper）；
亦可用 `python -m chipdeep.apps.run_daily --pool tech`。

**验证**：40/40 测试通过；回测输出与重构前**逐字段一致**（`sig_all` 全样本：中位 +140.9% / 基准 +83.4% / 随机 100%）。

---

## 一、系统全景

```
┌─────────────────────── 数据源 ────────────────────────┐
│  Tushare API: daily / cyq_chips / cyq_perf / daily_basic / trade_cal
└──────────────────────────┬───────────────────────────┘
                           │ cache-first（零重复调用）
┌──────────────────────────▼───────────────────────────┐
│  raw_data.py  TushareLocalProvider                    │  ← 数据层
│  data/raw_data.db (1.6 GB, 6 表, 两池共用)            │
│    raw_daily 164k / raw_perf 164k / raw_chips 16.3M   │
│    raw_turnover 161k / raw_basic 5.6k / raw_cal 638   │
└──────────────────────────┬───────────────────────────┘
                           │
        ┌──────────────────┼──────────────────┐
        ▼                  ▼                  ▼
┌───────────────┐  ┌───────────────┐  ┌──────────────┐
│chip_momentum  │  │market_momentum│  │   models     │  ← 原语层
│(筹码轨迹/模式)│  │(池级 regime)  │  │(SignalResult)│
└───────┬───────┘  └───────┬───────┘  └──────┬───────┘
        └──────────┬───────┘                 │
                   ▼                         │
          ┌─────────────────┐                │
          │   core.py       │◄───────────────┘   ← 引擎层
          │  analyze() 622行│
          │  base_stars()   │ ← 策略规则（可单测）
          └────────┬────────┘
                   │ SignalResult (91 字段契约)
        ┌──────────┼──────────┬───────────┐
        ▼          ▼          ▼           ▼
┌────────────┐┌──────────┐┌──────────┐┌──────────────┐  ← 应用层
│ run_daily  ││ report.py││  intraday││gen_batch_rpt │
│(落库入口)  ││(个股报告)││(盘中提示)││(批量排名)    │
└─────┬──────┘└──────────┘└──────────┘└──────────────┘
      │ db_writer.py（唯一写入路径）
      ▼
┌──────────────────────────────────────────────────────┐
│ data/tech.db (15 MB) / data/medical.db (22 MB)       │
│   predictions 52 列 × 381 天 × (171 / 215) 只        │
└──────────────────────────────────────────────────────┘
      ▲
      │  工程化设施（横切）
┌─────┴────────────────────────────────────────────────┐
│ verify_data_quality.py  数据质量门禁（7 项检查）      │
│ backtest_guard.py       回测防伪门禁（v1.2 默认跨周期两段）
│ log_setup.py            统一日志（替代 print）        │
│ tests/ (38 项)          静态 / 规则 / 契约 / 黄金回归 │
│ schema/                 DDL 落盘                     │
└──────────────────────────────────────────────────────┘
```

## 二、模块清单（20 个 / 3,852 行）

### 配置层（v2.9.1 已统一 ✅）
| 位置 | 角色 |
|:--|:--|
| `configs/tech.py` | **科技池权威**：`CODES`（读 `config.toml[batch].stocks`）、`DB`、`CGS_STRONG=10`、`NAME` |
| `configs/medical.py` | **医疗池权威**：`CODES`（215 只）、`DB`、`CGS_STRONG=10`、`REGIME_BASE=0`、`NAME` |
| `pools/medical_momentum.py` | 医疗池专属动量逻辑（从 `configs.medical` 取 codes/regime_base） |

**v2.9.1 之前**：医疗池配置曾有三个入口（`configs/medical.py`=5 / `pools/config_medical.py`=10 /
`config.toml[pools.medical]`=5 且带 50 只错误 codes）。后两者已删除，
`tests/test_static.py` 加 4 项正向防线防止复发。

### 数据层
| 模块 | 行数 | 职责 |
|:--|--:|:--|
| `raw_data.py` | 124 | `TushareLocalProvider`：cache-first 读写 raw_data.db |
| `provider.py` | 13 | Provider 单例（失败时降级为直连 tushare） |
| `schema/*.sql` | — | `predictions`(52 列) / `raw_data`(6 表) DDL 落盘 |

### 原语层
| 模块 | 行数 | 职责 |
|:--|--:|:--|
| `chip_momentum.py` | 216 | 筹码轨迹/斜率/模式分类/强度 —— **结构最健康（8 函数，最大 57 行）** |
| `market_momentum.py` | 74 | 池级 regime（T-5 池均，单条 SQL） |
| `models.py` | 157 | `SignalResult` 契约（**91** 字段 TypedDict）+ `REQUIRED_FIELDS` |

### 引擎层
| 模块 | 行数 | 职责 |
|:--|--:|:--|
| `core.py` | **959** | `analyze()`(622 行) 主编排 + 4 个已提取辅助函数 |

**core.py 内部结构**（v2.9 拆分后）：

| 函数 | 行数 | 说明 |
|:--|--:|:--|
| `base_stars()` | 50 | **策略核心规则**（池差异化星级），可独立单测 |
| `_load_market_data()` | 53 | daily / cyq_perf / stock_basic 加载 + 校验 |
| `_load_chips()` | 24 | 最近 11 日筹码（含回退，**限 3 次**） |
| `_read_turnover()` | 35 | 换手率读取（唯一含 DB IO 的辅助段） |
| `analyze()` | **622** | 编排 + 指标计算 + 结果组装 ⚠️ 仍偏大 |
| 其余（入口/自检） | 89 | `auto_detect_today` / `verify` / `analyze_one` 等 |

### 应用层
| 模块 | 行数 | 职责 |
|:--|--:|:--|
| `run_daily.py` | 136 | 统一入口：全池扫描 → 落库（含失败重试） |
| `report.py` | **435** | 个股 6 卡片报告（`format_full_report` 386 行 ⚠️） |
| `gen_batch_report.py` | 153 | 批量排名报告 + 高密度日降噪 |
| `intraday.py` | 229 | 盘中提示（`analyze_intraday` 190 行） |
| `price_trend_chart.py` | 240 | 价格 + cgs 图（`draw_chart` 226 行） |
| `chip_chart.py` | 145 | 筹码分布图 |
| `add_stock.py` | 129 | 加标的（写 config.toml） |

### 支撑 / 工具
| 模块 | 行数 | 职责 |
|:--|--:|:--|
| `backtest_guard.py` | 317 | **回测防伪门禁**：多开工日 + 随机对照 + 跨周期两段 + 多切分点矩阵 |
| `capacity_check.py` | 118 | **可执行性筛查**（秒级·只读）：每桶每日标的数分布 + 评级 |
| `verify_data_quality.py` | 214 | **数据质量门禁**：7 项检查 + 退出码 |
| `download_today.py` | 86 | 单日补下载 |
| `backfill_tech_gaps.py` | 77 | 历史缺口回填（复用 db_writer） |
| `db_writer.py` | 61 | **predictions 唯一写入路径**（38 列映射） |
| `log_setup.py` | 79 | 统一日志（修复 Windows print 编码陷阱） |
| `compute_grade.py` | 8 | 小工具 |

## 三、依赖规则（**无循环依赖** ✅）

```
原语层    chip_momentum · market_momentum · raw_data · models · log_setup   （零内部依赖）
   ↓
数据接入  provider → raw_data
   ↓
引擎      core → chip_momentum, market_momentum, models, provider, raw_data
写入      db_writer → models
   ↓
应用      run_daily → core, configs, pools, db_writer, log_setup, gen_batch_report
          report / intraday / price_trend_chart → core, market_momentum
   ↓
工具      backtest_guard / verify_data_quality → configs, pools（只读池配置）
```

**架构规则（应由 review 遵守）**
1. 依赖只能**自上而下**：原语层不得引用引擎/应用层
2. **所有 predictions 写入必须经 `db_writer`**（禁止各处重写 INSERT 列映射）
3. **所有返回值须符合 `models.SignalResult` 契约**（由测试强制）
4. 核心路径**禁止裸 `except`**、禁止**相对路径**访问 `data/`（由测试强制）
5. 密钥**只走环境变量**（由测试强制）

## 四、端到端数据流

```
① 扫描  run_daily.scan_pool(pool, date)
          ├─ market_momentum._market_momentum(date) → regime
          └─ for code in 池:
               core.analyze_one(code, d_today_str=date)
                 ├─ _load_market_data()   daily / perf / basic
                 ├─ _load_chips()         最近 11 日筹码
                 ├─ 筹码分箱 + 指标计算    D1/D5/D7 模式、cgs、wr、迁移速度…
                 ├─ base_stars()          池差异化星级
                 └─ 修正层                wr 崩塌 / 过热 / 系统风险熔断
                    → SignalResult(91 字段)
               db_writer.insert_signal() → predictions(38 列)
               失败重试 2 次 + errors 汇总（**禁止静默丢弃**）

② 报告  report.format_full_report(r)          → 个股 6 卡片
        gen_batch_report.generate(date, pool)  → 批量排名（含高密度降噪）

③ 验证  correct5/chg5 · correct10/chg10 ← T+N 收盘价回填
        verify_data_quality.py  → 数据体检
        backtest_guard.py       → 策略防伪（v1.2 默认跨周期两段）
```

## 五、策略引擎设计（core 流水线）

| 阶段 | 输入 | 输出 | 可测性 |
|:--|:--|:--|:--|
| 窗口构造 | `d_today_str` + 日历 | 30 个交易日窗口 | 间接 |
| 数据加载 | ts_code | df_daily / df_perf / basic | 函数级 |
| 筹码加载 | ts_code | 11 个日期的筹码分布 | 函数级 |
| 分箱 | 当日筹码 | `bins` / `bp_map`（各期直方图） | 间接 |
| 模式识别 | 筹码轨迹 | `D1_pattern` ∈ {accumulate, drive_up, wash, distribute} | `chip_momentum` |
| **星级判定** | pattern + regime + cgs + wr | **1–5★** | ✅ **`base_stars()` 直接单测（20 项）** |
| 修正层 | 相互指标 | 降级 / 熔断 | 端到端（golden） |
| 组装 | 全部中间量 | 91 键 SignalResult | ✅ 契约测试 |

**关键设计事实**
- **医疗池分支不使用 `cgs_strong`**（仅科技池分支使用）→ 参数统一不影响历史结果
- **科技池 5★ 只在弱势（`_mr<0`）+ `drive_up` 出现**；**医疗池牛市日最高 1★**
- **系统风险熔断**：池均跌幅 > 2% 时 5★ 降为 4★
- **T+10 为主回测窗口**（`correct10` / `chg10`）

## 六、数据层设计

| DB | 大小 | 内容 | 归档策略 |
|:--|--:|:--|:--|
| `raw_data.db` | **1.6 GB** | 原始缓存（raw_chips 占 16.3M 行） | ⚠️ 无（单文件 SQLite） |
| `tech.db` | 15 MB | 科技池 predictions（28,542 行 / 381 天） | — |
| `medical.db` | 22 MB | 医疗池 predictions（48,845 行 / 381 天） | — |

三个 DB 均在 `.gitignore` 中（**不入库**，运行时生成）。

## 七、工程化设施

| 设施 | 内容 | 触发 |
|:--|:--|:--|
| `tests/test_static.py` | 12 项：符号存在 / 裸 except / 配置单一来源 / schema / **相对路径禁令** / **密钥禁令** | CI |
| `tests/test_star_rules.py` | 20 项：`base_stars()` 规则矩阵 | CI |
| `tests/test_contract.py` | 5 项：返回字段 ⊂ `SignalResult` 契约（双向校验） | CI |
| `tests/test_golden.py` | 1 项（8 用例）：`analyze_one` 逐字段等于基线 | 本地（需 DB） |
| `verify_data_quality.py` | 数据体检（覆盖 / NULL / 一致性 / 越界 / 血缘 / schema / 时效） | 手动 |
| `backtest_guard.py` | 策略防伪（v1.3 默认跨周期两段 + `--splits` 多切分点矩阵） | 手动 |
| `capacity_check.py` | 可执行性（容量）筛查 —— **跑回测前先跑这个** | 手动 |
| `.github/workflows/ci.yml` | `compileall` + 静态测试 | ⚠️ 未提交（token 缺 `workflow` scope） |

## 八、架构决策记录（ADR）

| # | 决策 | 理由 | 代价 |
|--:|:--|:--|:--|
| 1 | 用 **TypedDict** 而非运行时 dataclass 定义 `SignalResult` | 91 字段被 7 个下游以 `r.get()` 消费，且 `analyze_one` 会动态追加键；改 dataclass 破坏面大 | 无 `r.stars` 属性访问语法 |
| 2 | **单一写入路径** `db_writer` | 两份 INSERT 列映射曾造成漂移 | — |
| 3 | 核心路径**禁止裸 except** | 裸 except 吞掉 `KeyboardInterrupt`；曾掩盖 5 天信号丢失 | — |
| 4 | 回退枚举**限制 3 次** | 原最多 30 次，对"数据源无筹码"的日期空耗 API 配额，是频率超限放大器 | 极少数标的回退不足 |
| 5 | 回测**默认跨周期两段** | 单一区间无法区分"结构性有效"与"特定行情" | 耗时翻倍 |
| 6 | 每个参数**只有一处权威源**，池配置统一在 `configs/` | 同一参数曾三处取值不同（5 / 10 / 5，且死配置带 50 只错误 codes），导致医疗池星级错判 | 已由 4 项静态测试守护 |
| 7 | 密钥**只走环境变量** | config.toml 曾含明文 token（已清理 + 加测试防线） | — |

## 九、已知架构债务

| 级别 | 债务 | 现状与建议 |
|:--:|:--|:--|
| **P1** | `analyze()` 622 行、`format_full_report()` 386 行、`draw_chart()` 226 行 | 已拆分数据加载与规则；继续拆分须引入**上下文对象**（而非继续加函数参数） |
| **P1** | 91 字段裸 dict 返回 | 已有 TypedDict 契约，但无运行时类型检查（可加 mypy） |
| **P1** | `raw_data.db` 1.6 GB 单文件 | 无归档/分区策略，备份迁移困难 |
| **P0（业务）** | 策略有效性**未被证实** ⚠️ | v1.3 多切分点复核（4 切分点 × 14 策略）后**无一稳健**：`≥1★` 与 `排除 distribute` 仅 1/4，其余全 0/4。样本仅 381 交易日（约 38 个独立 T+10 持有期），统计功效不足。**下一步应扩大样本，而非继续工程优化** |
| **P2** | 日志仅 `run_daily` 使用 | 其他模块仍用 `print` |
| **P2** | CI 未启用 | 待 token `workflow` scope |
| **P2** | `LEGACY/` 21 个归档脚本 | 占仓库体积，但有追溯价值 |
| **P2** | 跨周期结论**依赖切分点** | ✅ 已实现 `--splits` 多切分点复核；复核结果见下方 P0（业务） |

## 十、演进历史

| 版本 | 时间 | 关键变化 |
|:--|:--|:--|
| v2.5 | 2026-06 | 筹码动能引擎成型（`D1_pattern` + 星级） |
| v2.7 | 2026-07 | 双池（科技/医疗）、49 列 schema、T+10 主窗口 |
| v2.8 | 2026-08 | 高密度日降噪、系统风险熔断、报告重构 |
| **v2.9** | **2026-10** | **结构整理 + P0 三修 + 单一写库 + 返回值契约 + 38 项测试 + 统一日志 + 回测防伪门禁（跨周期两段）+ schema 落盘 + 4 个数据侧缺陷修复** |
| **v2.9.1** | 2026-10 | 池配置统一到 `configs/`（删除 `pools/config_medical.py` 与 `config.toml[pools.medical]` 死配置）+ `backtest_guard --splits` 多切分点复核（v1.3）→ **策略有效性未被证实** |

### v2.9 修复的 4 个"静默缺陷"（此前全被吞掉）

| # | 缺陷 | 影响 |
|--:|:--|:--|
| 1 | 筹码分箱索引越界（`searchsorted` 返回 `len()`） | 数据异常时崩溃 |
| 2 | 回退枚举放大器（最多 30 次） | **cyq_chips 频率超限**；失败率 5~16 只/天 → 0 |
| 3 | 分箱退化时 `argmax of empty sequence` | 难以诊断 |
| 4 | `run_daily` 无失败重试 | 重扫导致**数据退化** |

---

*本文档为本仓库的权威架构参考。使用说明见 `README.md`；分析结论见 `docs/analysis/`。*

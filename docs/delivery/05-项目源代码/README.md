# 项目源代码 — 索引

**说明**：本项目源码**即本仓库的 `engine2.0/` 目录**（`项目交付/` 的同级父目录）。
为避免代码重复与版本漂移，**不在此目录复制源码副本**，改为提供代码索引。

**仓库**：`https://github.com/zhangguanglai/chip-deep` ｜ **分支**：`main`

---

## 一、代码规模

**25 个模块 / 4,365 行 Python** + schema DDL + **77 项测试** + 文档（v3.0.0 用 `ast` 实测；此前"22 模块 / 约 3,900 行"为估数）。

## 二、目录结构（v2.9.2 包化后）

```
engine2.0/
├── chipdeep/                  ★ Python 包（按分层组织）
│   ├── paths.py               ★ 唯一路径权威（ROOT / DATA_DIR / RAW_DB / CONFIG_TOML）
│   ├── primitives/            原语层
│   │   ├── chip_momentum.py       筹码轨迹 / 模式分类（结构最健康）
│   │   ├── market_momentum.py     池级 regime（单条 SQL）
│   │   └── models.py              SignalResult 契约（91 字段 TypedDict）
│   ├── storage/               数据层
│   │   ├── raw_data.py            cache-first 读写 raw_data.db
│   │   ├── provider.py            Provider 单例
│   │   ├── db_writer.py           predictions 唯一写入路径（38 列映射）
│   │   └── log_setup.py           统一日志
│   ├── engine/
│   │   └── core.py                主流程（analyze 622 行 + base_stars 等）
│   ├── apps/                  应用层
│   │   ├── run_daily.py           每日全池扫描 + 落库
│   │   ├── report.py              个股 6 卡片报告
│   │   ├── gen_batch_report.py    批量排名报告
│   │   ├── intraday.py            盘中提示
│   │   ├── price_trend_chart.py   价格 + cgs 图
│   │   ├── chip_chart.py          筹码分布图
│   │   └── add_stock.py           加标的
│   ├── tools/                 工具层
│   │   ├── backtest_guard.py      ★ 回测防伪门禁（多开工日 + 随机对照 + 多切分点）
│   │   ├── capacity_check.py      ★ 可执行性（容量）筛查
│   │   ├── verify_data_quality.py ★ 数据质量门禁
│   │   ├── download_today.py      单日补下载
│   │   ├── backfill_tech_gaps.py  历史缺口回填
│   │   └── compute_grade.py       小工具
│   ├── config/                配置层（唯一权威）
│   │   ├── tech.py                科技池：CODES / DB / CGS_STRONG / NAME
│   │   └── medical.py             医疗池：CODES / DB / CGS_STRONG / REGIME_BASE / NAME
│   └── pools/
│       └── medical_momentum.py    医疗池动量
│
├── run_daily.py               ┐
├── backtest_guard.py          │ 兼容入口（薄 wrapper）
├── capacity_check.py          │ 保持 `python xxx.py` 调用方式不变
├── verify_data_quality.py     ┘
│
├── tests/                     ★ 77 项测试（v3.0.0）
│   ├── test_guards.py             21 项（语义守卫 + mutation 自检）
│   ├── test_data_safety.py        12 项（upsert 保标签 / 单事务 / 建库 / 标签语义）
│   ├── test_static.py             13 项（静态 / 规范）
│   ├── test_star_rules.py         20 项（星级规则）
│   ├── test_contract.py           8 项（契约：键 + 类型 + schema）
│   ├── test_golden.py             3 项（89 字段基线 + 覆盖率断言）
│   ├── _ast_utils.py · regen_golden.py
│   └── golden_baseline.json
├── schema/                    DDL 落盘（predictions 52 列 / raw_data 6 表）
├── docs/
│   ├── methodology/           ★ 方法论资产（证伪手册 / 负结论 / 接入指南）
│   ├── analysis/              分析报告
│   └── reports/               批量报告存档
├── 项目交付/                   交付包（01~06）
├── archive/                   历史归档（v2.7 文档 / LEGACY / reasonix 产物）
├── data/                      运行时数据（1.6 GB，不入库）
├── config.toml · requirements.txt
└── README.md · architecture.md · chip_deep_ops_manual.md
```

**两种调用方式等价**：

```bash
python run_daily.py --pool tech                  # 兼容入口（推荐）
python -m chipdeep.apps.run_daily --pool tech    # 包内直接调用
```

**附：v2.9.2 之前的扁平布局（仅作历史对照，**其中的行数/测试数量都是 v2.9.1 时点的旧值**；
当前结构以第一节为准）**

```
├── intraday.py              盘中提示
├── price_trend_chart.py     价格 + cgs 图
├── chip_chart.py            筹码分布图
├── add_stock.py             加标的
│
├── backtest_guard.py        ★ 回测防伪门禁（多开工日 + 随机对照 + 多切分点）
├── capacity_check.py        ★ 可执行性（容量）筛查
├── verify_data_quality.py   ★ 数据质量门禁
├── download_today.py        单日补下载
├── backfill_tech_gaps.py    历史缺口回填
├── compute_grade.py         小工具
│
├── configs/                 配置层（唯一权威）
│   ├── tech.py              科技池：CODES / DB / CGS_STRONG / NAME
│   └── medical.py           医疗池：CODES / DB / CGS_STRONG / REGIME_BASE / NAME
├── pools/                   池专属逻辑
│   └── medical_momentum.py  医疗池动量
├── schema/                  DDL 落盘
│   ├── predictions.sql      52 列
│   └── raw_data.sql         6 表
├── tests/                   ★ 40 项测试
│   ├── test_static.py       14 项（静态/规范）
│   ├── test_star_rules.py   20 项（星级规则）
│   ├── test_contract.py     5 项（契约）
│   ├── test_golden.py       1 项（逐字段基线）
│   └── golden_baseline.json
├── docs/
│   ├── methodology/         ★ 方法论资产（证伪手册 / 负结论 / 接入指南）
│   ├── analysis/            分析报告
│   └── reports/             批量报告存档
├── architecture.md          架构设计（v2.9）
├── README.md                使用说明
└── 项目交付/                ← 本交付包
```

## 三、核心模块导读

| 想了解… | 看这个 |
|:--|:--|
| 信号怎么算出来的 | `core.py::analyze()` + `base_stars()` |
| 星级规则 | `tests/test_star_rules.py`（20 项即为规则规格说明） |
| 数据从哪来 | `raw_data.py` + `schema/raw_data.sql` |
| 结果写到哪 | `db_writer.py`（唯一写库路径） |
| **怎么验证一个想法** | `backtest_guard.py` + `capacity_check.py` + `docs/methodology/` |
| 架构全貌 | `architecture.md` |

## 四、依赖

见 `../../requirements.txt`。核心：`tushare` / `pandas` / `numpy` / `matplotlib` / `toml`

## 五、版本控制约定

- `data/*.db`（1.6 GB + 两池）**不入库**（`.gitignore`）
- 密钥**只走环境变量**（`tests/test_guards.py` 的配置密钥扫描 + `test_static.py::TestNoSecretsInConfig`）。
  注：曾误传"历史提交含明文 token"，**v3.0.0 已核实为否**（历史中只有 `${TUSHARE_TOKEN}` 占位符）
- 提交前跑 `python -m unittest discover -s tests -q`（**77 项**应全过；实测 `OK (skipped=4)`）

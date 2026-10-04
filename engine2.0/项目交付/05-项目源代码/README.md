# 项目源代码 — 索引

**说明**：本项目源码**即本仓库的 `engine2.0/` 目录**（`项目交付/` 的同级父目录）。
为避免代码重复与版本漂移，**不在此目录复制源码副本**，改为提供代码索引。

**仓库**：`https://github.com/zhangguanglai/chip-deep` ｜ **分支**：`main`

---

## 一、代码规模

**20 个模块 / 3,852 行 Python** + schema DDL + 测试 + 文档。

## 二、目录结构

```
engine2.0/
├── core.py                  引擎主流程（analyze 622 行 + base_stars 等 5 个函数）
├── chip_momentum.py         筹码轨迹 / 模式分类（原语层，结构最健康）
├── market_momentum.py       池级 regime（单条 SQL）
├── models.py                SignalResult 契约（91 字段 TypedDict）
│
├── raw_data.py              数据层：cache-first 读写 raw_data.db
├── provider.py              Provider 单例
├── db_writer.py             predictions 唯一写入路径（38 列映射）
├── log_setup.py             统一日志
│
├── run_daily.py             应用：每日全池扫描 + 落库
├── report.py                个股 6 卡片报告
├── gen_batch_report.py      批量排名报告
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

见 `../requirements.txt`。核心：`tushare` / `pandas` / `numpy` / `matplotlib` / `toml`

## 五、版本控制约定

- `data/*.db`（1.6 GB + 两池）**不入库**（`.gitignore`）
- 密钥**只走环境变量**（`test_static.py` 有禁令防线）
- 提交前跑 `python -m unittest discover -s tests -q`（40 项应全过）

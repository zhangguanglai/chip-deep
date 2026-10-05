# chip-deep engine2.0 — 重构架构方案（方案 A/B）

**制定日期**: 2026-10-04 | **依据**: [code_review_20261004.md](code_review_20261004.md)（6 个 P0 / 20 个 P1）
**实施状态**: **方案 A（步 0–3）已完成** → 见 [refactor_impl_20261004.md](refactor_impl_20261004.md)

---

## 〇、设计原则

本方案的每一条机制都对应一个**已查实**的缺陷，不为架构而架构。

| # | 原则 | 对应缺陷 |
|:--|:--|:--|
| P1 | **单一权威**：路径 / DDL / 数值参数 / 结果契约 / 写库路径 | 参数散落三处（`core.C`、`chip_momentum` 双默认值、内联医疗阈值）；DDL 两份且已漂移 |
| P2 | **导入零副作用**：导入任何模块不得触碰网络 / DB / 文件 | `import chipdeep` 即构造 Tushare 客户端 → 无凭据时 26/40 测试无法运行 |
| P3 | **不可逆操作必须事务化且可回滚** | 先 `delete_day`、再每 50 条 commit → 中断留下已提交的半日数据 + 标签被清空 |
| P4 | **失败必须显性**：禁止静默吞异常；关键入口必须有退出码 | 18 处 `except Exception: pass`；`run_daily` 全失败也返回 0 |
| P5 | **每条"声明"必须有可执行断言**，且断言本身要能被证伪 | 3 条防线恒真（见评审 §6）：只查裸 `except`、豁免 `os.path.join`、只比键名不比类型 |
| P6 | **语义修复与结构重构分流** | 结构重构必须逐字段不变（golden 强制）；改数值的修复必须单独提交 + 重跑门禁 |

---

## 一、目标架构（在现有 6 层上补 5 条"缝"，不做大爆炸重写）

```
chipdeep/
├── __init__.py        # 惰性门面（PEP 562 __getattr__ + _EXPORTS 映射）      ✅ 已实施
├── paths.py           # 唯一路径权威（保持）
├── version.py         # 唯一版本号权威                                      ✅ 已实施
├── contracts/         # （可选，步5）result.py(dataclass) · errors.py(领域异常)
├── config/
│   ├── params.py      # 数值参数唯一权威（ChipThresholds + Params）          ✅ 已实施
│   ├── tech.py · medical.py
├── storage/
│   ├── schema.py      # 执行 schema/*.sql（DDL 权威）+ 漂移检测 + 迁移       ✅ 已实施
│   ├── db.py          # 连接/事务/建库唯一入口（连接复用、DDL 只跑一次）      ✅ 已实施
│   ├── labels.py      # correct5/chg5/correct10/chg10 的唯一生产者           ✅ 已实施
│   ├── db_writer.py   # 信号列（38）唯一写入者，ON CONFLICT DO UPDATE        ✅ 已实施
│   ├── raw_data.py · provider.py(lazy) · log_setup.py
├── primitives/calendar.py   # （步4）TradingWindow：消灭两套日期命名
├── engine/
│   ├── context.py     # （步5）AnalysisContext 取代 30+ 平行局部变量
│   ├── loaders.py · bins.py · features.py · stars.py · analyze.py(编排)
│   └── core.py        # 兼容 shim
└── tools/  init_db.py ✅ · rebuild_labels.py ✅ · backtest_guard.py · …
migrations/            # 轻量迁移（schema.py 已支持 apply_migrations，目录待建）
tests/{unit,contract,golden,integration,guards}   # 当前为扁平 6 文件（已含语义守卫）
```

**列归属纪律（P0-1 的结构性根治）**：`db_writer.SIGNAL_COLUMNS`（38）与
`labels.LABEL_COLUMNS`（4）**互斥**，由测试断言不相交。任何整行写入（REPLACE /
无列名 INSERT）都会破坏该不变式，测试即失败。

---

## 二、关键接口（已实施的骨架）

```python
# storage/db.py —— 唯一连接/事务入口
con = db.raw()                      # raw_data.db（自动确保 6 张表）
con = db.predictions('tech')        # data/tech.db（自动确保 52 列）
with db.transaction(con):           # BEGIN IMMEDIATE / COMMIT / ROLLBACK
    ...
db.init(pools=('tech','medical'))   # 建库入口（幂等，默认不建索引）

# storage/schema.py —— DDL 权威
schema.ensure(con, 'predictions')   # 执行 schema/*.sql
schema.diff(con, 'predictions')     # {缺表, 缺列, 多列, 顺序不一致}
schema.expected_columns('predictions')   # 52 个列名（顺序即权威）

# storage/labels.py —— 标签唯一生产者
rep = labels.refresh(con_pred, con_raw, 'tech', force=False, dry_run=False)
labels.validate_against_existing(con_pred, con_raw, 'tech', horizon=10)
labels.coverage(con_pred)

# apps/run_daily.py —— 单事务扫描
written, deleted = db_writer.sync_day(con, day, results, regime, pool, rebuild=False)
```

---

## 三、迁移路线（每步独立可交付、可回滚）

| 步 | 内容 | 状态 | 验收 |
|:--|:--|:--|:--|
| **0** | 可信基线：AST 语义守卫 + mutation 自检 + golden 全字段 + CI 跑全部测试 | ✅ 完成 | 70 项测试三环境 0 失败；golden 18→89 字段/例 |
| **1** | 数据止血：upsert + `labels.py` + 事务化写入 + DDL 权威 + 建库入口 + 标签重建工具 | ✅ 完成 | 重扫历史日**标签零丢失**（回归测试）；空目录一键建库 |
| **2** | 导入纯度：lazy provider + 惰性门面 | ✅ 完成 | 无 token 时 70 项全过（原 26 项无法运行） |
| **3** | 路径/配置收敛：修 3 处包内路径、`params.py`、删死配置 | ✅ 完成 | `__file__` 违规 0；参数单一权威；config.toml 9 节→1 节 |
| **4** | 日历统一：`TradingWindow`；修 D1/D4 错位与 `ci_traj` 字典序 | ⬜ 未做（**会改数值**） | 筹码调用 17→11 次；窗口口径单测；golden 重生成 + 逐条说明 |
| **5** | 契约 dataclass + `analyze()` 拆 5 段 + `contracts/errors.py` | ⬜ 未做 | 每段可单测；golden 逐字段不变 |
| **6** | 可选：report/chart 重构、LEGACY 能力正规化、`raw_chips` 索引/归档 | ⬜ 未做 | 报告第 4 卡读到真实 n>0 |

**步 4/5 的前置条件**：先提交本次改动（当前 40 个文件**无版本保护**）；且每次改动先跑
`tests/test_golden.py` + `python backtest_guard.py --pool tech --splits auto`。

---

## 四、三种方案与工作量

| 方案 | 内容 | 工时 | 适用 |
|:--|:--|:--|:--|
| **A（推荐，已实施）** | 步 0–3：止血 + 冻结 | ~2 天 | 策略已证伪，只需保住结论与数据 |
| B | A + 步 4–5：日历统一 + Context 拆分 | +6~9 天 | 只有打算继续研究筹码因子时才值得 |
| C | 仅步 1（数据止血） | ~0.5 天 | 最小干预 |

**明确不做**：不重写（无可靠安全网时重写是最大风险）；不改数值语义（golden 是唯一仲裁）；
不引入框架（此规模 dataclass + sqlite3 足够）；不迁 `raw_data.db`（1.6 GB SQLite 不是瓶颈，
先加 `trade_date` 索引）；**不再加因子/字段**（策略已证伪，加复杂度只扩大不可验证面）。

---

## 五、给方法论资产的一条补丁（重要）

`docs/methodology/falsification_playbook.md` 的 8 条防自欺检查**全部针对策略结论**，
没有一条针对**代码结论**。本次实测发现三条"防线"是恒真的（见评审 §6）。建议补充：

> **规则 9（代码级证伪）**：任何"防线已建立"的声明，必须伴随一次**故意破坏该防线**的验证。
> 例：临时写入一句裸 `except:` 与一句 `except Exception: pass`，确认测试分别报警。
> 本项目实测（v2.9.x）：**两者都不报警**；v3.0.0 起由
> `tests/test_guards.py` 的 mutation 自检强制。

# chip-deep engine2.0 — 代码评审与重构需求评估

**评审日期**: 2026-10-04 | **评审对象**: `engine2.0/chipdeep/`（25 个非 `__init__` 模块 / 4,365 行）+ 4 个兼容入口 + 4 个测试文件
**方法**: 全量代码阅读 · AST 静态量测 · SQLite 只读核验（`?mode=ro`）· 临时副本复现 · git 历史取证 · 4 路并行独立审阅
**边界**: 无 `TUSHARE_TOKEN`，**未端到端运行**完整流水线；P0-1 的复现全部在 `%TEMP%` 数据库副本上完成（副本已删）。

> **⚠️ 阅读提示（连评审者都会踩的坑）**：本项目的 git 仓库根是**上一级目录** `chip-deep/`（23 次提交，HEAD `33f269f`），不是 `engine2.0/`。`engine2.0/` 下没有 `.git`、`.gitignore`、`.github`。下文所有"无版本控制"的初步印象均由此误解而来，已更正。

---

## 〇、结论摘要（TL;DR）

1. **这是一份工程质量明显高于同规模个人量化项目的代码**：6 层分层无循环依赖、`paths.py` 单一路径权威、单一写库路径、返回值契约、golden 基线、以及**一套真正的"防自欺"方法论**（证伪手册 / 负结论登记册）。方法论资产比引擎本身值钱，应保留。
2. **但"已建立的防线"实测大面积失守**：6 条被文档宣称已守住的防线中，**2 条形同虚设（恒真）**、**2 条覆盖不足（21% / 只查语法不查语义）**、**1 条从未运行（CI 未入库）**、仅 1 条真正有效。详见 §6。
3. **6 个 P0 缺陷**。其中 **P0-1 不可逆摧毁回测标签**（已用真实数据复现）；**P0-2 是 v2.9.2 包化重构引入的静默回归**——已用 git 历史**证明**：重构前该行解析正确，重构后同一行字节未变但文件被移动，于是失效，且被 `except Exception: pass` 完全掩埋。
4. **P0-2 完整因果链恰好演示了"自欺"**：重构 → 路径失效 → 异常被吞 → golden 基线只覆盖 18/86 字段（恰好不含失效字段）→ 静态规则对含 `os.path.join` 的行直接豁免 → 于是重构报告可以诚实地写"输出与重构前逐字段一致"而缺陷照旧。
5. **重构的第一优先级不是拆分 621 行的 `analyze()`，而是恢复"数据不可丢 + 失败可见 + 测试可离线验证"**。当前 26/40 项测试在无 `TUSHARE_TOKEN` 时无法运行（README 声称"无需凭据"，实测需要，虽然任意非空假 token 即可）。
6. **工程投入应止于"可复现、不丢数据、防自欺"**，不应再为信号加因子/字段：策略已被本项目自己的复核证伪，而唯一稀缺资产是可回测样本，P0-1 正在持续削减它（有 T+10 标签的交易日仅 **158/381 = 41%**）。详见 §7。

---

## 一、项目画像

| 维度 | 实测值 | 评价 |
|:--|:--|:--|
| 活跃代码 | 25 个非 `__init__` 模块 / 78 个函数 / **4,365 行** | 规模适中（architecture.md 自述 3,852/3,900/3,970 三种口径，均不准） |
| 最大函数 | `analyze()` **621 行**（`core.py:254-874`）、`format_full_report()` **385**、`draw_chart()` **226** | ⚠️ 3 个 >200 行，另有 2 个 >120 |
| 分层 | primitives / storage / engine / apps / tools / config / pools | ✅ 无循环依赖（已核） |
| 数据 | `raw_data.db` 1.6 GB（`raw_chips` 16,298,723 行）、`tech.db` 28,542 行 / 381 日、`medical.db` 48,845 行 / 381 日 | ⚠️ 无归档/分区策略 |
| 测试 | **40 项**（static 14 / star_rules 20 / contract 5 / golden 1）—— 数字**准确** | ❌ 26 项需非空 token；25 个非 `__init__` 模块中 **24 个无行为测试**（仅 `core.py` 部分字段 + `models.py` 契约层） |
| 测试覆盖率 | `db_writer`、`paths`、`market_momentum`、`run_daily`、`verify_data_quality`、`backtest_guard` **全裸奔** | ❌ 数据完整性模块无一被测 |
| 版本号 | `core.VERSION="v1.0.0"`、`config.toml:16`=`v8.3.4`、`intraday.py:210`=`v8.3.9`、README=`v2.9.1`、architecture=`v2.9`、`§〇`=`v2.9.2` | ❌ 6 处口径 |
| 版本控制 | git 仓库在父目录，23 次提交 | ✅ 存在；❌ 但 CI 未入库 |
| 文档准确性 | architecture.md 21 个模块行数中 **19 个错误**；README quickstart 有 5 条命令指向**不存在的根文件** | ❌ 见 §6.2 |

---

## 二、P0 缺陷（不可逆数据损失 / 静默错误结果）

### P0-1 ⛔ 一次 `insert_signal()` 把 14 列（含全部回测标签）写成 NULL —— 已复现

**证据**：`db_writer.py:31`（`INSERT OR REPLACE`）+ `db_writer.py:22-29`（只列 38 列）+ `run_daily.py:83`（重扫前 `delete_day`）。

在 `data/tech.db` 的**临时副本**上，对 `20260408 / 600584.SH` 执行一次 `insert_signal()`：

| 列 | BEFORE | AFTER |
|:--|:--|:--|
| `correct5` | `1` | **NULL** |
| `chg5` | `3.84` | **NULL** |
| `correct10` | `1` | **NULL** |
| `chg10` | `8.41` | **NULL** |
| `fused_signal` | `'🟡 波段看多'` | **NULL** |
| `short_aux_json` | `'{}'` | **NULL** |
| `cap` / `total` / `synergy` | 有值 | **NULL** |

`INSERT OR REPLACE` 的语义是"冲突时先 DELETE 再 INSERT"，未列出的列取默认值（NULL）。**全仓活跃代码没有任何路径会重新填充这些列**（唯一写入者在 `archive/LEGACY/rebuild_med_full.py:104`）。

**后果（精确界定影响面）**：
- `delete_day()` + 重扫任意历史日 = 该日 T+5/T+10 标签**永久丢失**，只能靠 LEGACY 脚本重建；
- 受影响的是**所有基于存档标签的准确率报告**：`gen_batch_report.py:45`（每日 per-star acc 表）、`report.py:_get_bt`（个股报告第 4 卡）、`verify_data_quality.py` 的一致性/窗口检查、以及 `docs/analysis/*.md` 内的 acc 数字；
- 实测标签覆盖：tech **158/381 日（41%）**、medical **159/381 日（42%）**，标签窗口集中在 `20260112–20260904`。因此**每日报告的 per-star 准确率是在一个严重偏斜的子样本上计算的**（只覆盖 2026 年部分时段）；
- ⚠️ **不**影响 `backtest_guard.py`：它的 `Market.__init__`（`:69`）只读 `stars/D1_pattern/cgs`，收益一律从 `raw_daily` 现价重算，**不依赖标签列**。这一区分很重要——它意味着"防伪门禁"仍可用，但"准确率报表"已被污染。

**修复**（1 行级）：
```python
SQL_UPSERT = ("INSERT INTO predictions(%s) VALUES(%s) "
              "ON CONFLICT(run_id) DO UPDATE SET %s") % (
    ",".join(COLUMNS), ",".join(["?"] * len(COLUMNS)),
    ",".join("%s=excluded.%s" % (c, c) for c in COLUMNS if c != "run_id"))
```
并把 `run_daily` 的"先删整天"改为事务内 upsert + 缺失行补齐（顺带修 P1-16）。

### P0-2 ⛔ 包化重构引入的包内相对路径失效（2 处）—— **已用 git 历史证明是回归**

| 位置 | 解析结果 | 父目录 | 实际行为 |
|:--|:--|:--|:--|
| `engine/core.py:816` | `chipdeep/engine/data/raw_data.db` | ❌ 不存在 | `OperationalError: unable to open database file` → 被 `:830` 吞掉 |
| `apps/report.py:28` | `chipdeep/apps/data/tech.db` | ❌ 不存在 | 同上 → 被 `:43` 吞掉 |

已实测确认 `sqlite3.connect()` 对不存在的父目录抛 `OperationalError`（**不会**创建残留文件）。

**git 取证**（不变式：该行在两个版本中**字节完全相同**）：

| 版本 | 文件路径 | 同一行 | 解析目标 | 结果 |
|:--|:--|:--|:--|:--|
| `795653e~1` | `engine2.0/core.py:824` | `os.path.join(os.path.dirname(__file__), "data", "raw_data.db")` | `engine2.0/data/raw_data.db` | ✅ 正确 |
| `795653e`（**refactor(structure): 代码包化 + 目录整理 (v2.9.2)**） | `engine2.0/chipdeep/engine/core.py:816` | 同上（未修改） | `engine2.0/chipdeep/engine/data/raw_data.db` | ❌ 失效 |
| `795653e~1` | `engine2.0/report.py:31` | `os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', db_name)` | `engine2.0/data/*.db` | ✅ 正确 |
| `795653e` | `engine2.0/chipdeep/apps/report.py:28` | 同上（未修改） | `engine2.0/chipdeep/apps/data/*.db` | ❌ 失效 |

**这正是 `paths.py:5-10` 自己记载的事故模式**（"文件移动即失效；失效是静默的"）—— 为消除它而做的重构，反而在包内原地复发了它。后果：`_peak_fracture` **永久 `False`**、`_peak_fracture_pct` 永久 `0.0` → `chip_divergence`（`:812`）退化为 `min(0, _price_gap)`；`report.py` 第 4 卡永久显示"无回测数据"。

### P0-3 ⛔ 数据层无法由代码重建（`schema/*.sql` 是死 DDL）

- 全仓**没有** `CREATE TABLE predictions`（唯一出现在 `archive/LEGACY/`）；`raw_data._get_db()`（`:11-15`）只建 5 张表，**不含 `raw_turnover`**，而它被 `core.py:234,243` 查询（实测真实 DB 有 160,604 行）。
- `schema/predictions.sql` / `schema/raw_data.sql` **无任何代码执行**，与 `raw_data.py:11-15` 的内联 DDL 构成**双份维护**（已漂移：schema 有 `raw_turnover`，代码没有）。
- 后果链：全新环境 `pip install -r requirements.txt` + `python run_daily.py --pool tech` → 表不存在 → `_read_turnover` 抛异常 → 被 `core.py:250` 吞掉 → **`turnover_today/5d/chg` 静默为 0**。这就是 `paths.py:10` 记载的历史事故换了个触发条件。

**修复**：DDL 单一来源（只留 `schema/*.sql`，`_get_db()` 读它并补齐 6 表）+ 一次性建库入口 + 迁移版本表；`verify_data_quality.py` 增加"schema 文件 vs 实际 DB 列名/顺序/NOT NULL 双向 diff"。

### P0-4 ⛔ `run_daily --report` 是空操作 + 双重 stdout 包装崩溃 + 无失败退出码

| 位置 | 问题 |
|:--|:--|
| `run_daily.py:115-119` | `generate` 被 import 但**从未调用**；只打印一个与实际不符的文件名（`:116` `batch_report_{pool}_{date}.md` vs `gen_batch_report.py:143` `batch_report_{date}.md`） |
| `run_daily.py:10` + `gen_batch_report.py:4` | 两处 `sys.stdout = io.TextIOWrapper(sys.stdout.buffer, ...)`：第一个 wrapper 被 GC 时关闭底层 buffer → `ValueError: I/O operation on closed file`（审阅中已复现） |
| `run_daily.py:124-135` | `__main__` 无 `sys.exit`：**171/171 全部失败也返回 0**；失败详情只记前 5 条 |

对比：`backtest_guard.py`/`capacity_check.py`/`verify_data_quality.py` 三个入口都用 `raise SystemExit(main())` **正确传播退出码**（✅），只有 `run_daily.py`（runpy 包装）丢失——即键路径是唯一没有失败信号的路径。

**修复**：调用 `generate()`；改用 `sys.stdout.reconfigure(encoding='utf-8', errors='replace')`（`log_setup.py:40` 已是正确写法）；`sys.exit(2 if errors or ok == 0 else 0)`。

### P0-5 ⛔ `intraday._cg()` 全仓无定义 → 盘中信号永不产生

`intraday.py:216` 调用 `_cg(...)`，该名字**全仓仅此 1 处**（无定义、无导入）→ `NameError` 被 `:227` 吞掉 → `fused_signal` / `intraday_regime` 永不写入。用户可见的盘中结论缺失且无任何报错。

### P0-6 ⛔ 无凭据时 26/40 项测试无法运行（README 称"无需凭据"）

`chipdeep/__init__.py:33` 在包导入时**急切**执行 `from chipdeep.engine.core import ...`；`core.py:14` 在模块级调用 `get_provider()`；`provider.py:12` 的 `ts.pro_api('')` 抛 `Exception('api init error.')`。

实测（同一环境，仅切换环境变量）：

| 测试文件 | 无 `TUSHARE_TOKEN` | `TUSHARE_TOKEN=dummy_token_for_testing` |
|:--|:--|:--|
| `test_static.py` | `Ran 14 tests` → **FAILED (errors=1)**, exit 1 | **OK**, exit 0 |
| `test_star_rules.py` | **收集阶段崩溃**, exit 1（**20 项策略核心规则全未运行**） | **OK**, exit 0 |
| `test_contract.py` | **收集阶段崩溃**, exit 1（`:23` 导入 `chipdeep.primitives.models` 触发包 `__init__`） | **OK**, exit 0 |
| `test_golden.py` | error（`_ready()` 只用 `import tushare` 判断，**不检查 token**，故不跳过） | **OK**（8 例全部匹配基线） |

**关键澄清**：需要的是**非空 token 字符串**，不是有效凭据——**任意假 token 即可全绿 40/40**。所以问题不是"测试依赖凭据"，而是**模块级 API 初始化把纯函数测试绑死在网络客户端上**。测试文件 docstring 声称"仅用标准库 + AST，可在无数 据、无凭据的环境下秒级完成"——在无 token 环境下**不成立**；`.github/workflows/ci.yml` 也未设任何 secret（它只在缺失 tushare 时靠 `skipTest` 侥幸通过）。

**修复**：`get_provider()` 改 lazy（首次调用时初始化）；`chipdeep/__init__.py` 改惰性 `__getattr__` 门面；`_ready()` 用一次真实 `analyze` 探针而非 `import tushare`。

---

## 三、P1 缺陷（静默错误 / 一致性 / 契约）

| # | 位置 | 问题与后果 |
|:--|:--|:--|
| P1-1 | `core.py:200-201` vs `:277-279` | **同一函数内两套日期命名，互相错位一天**（真实交易日验证）：`chip_dates['D1']=td[-3]` 但 `d_d1=td[-2]`；`chip_dates['D4']=td[-6]` 但 `d_d4=td[-5]`。后果：`D1_1d`（`:507`）实际是 **2 日**差；`price_chg_5d`/`close_5d`（`:486,741`）用 **4 日**价窗，而同名家族的 `chg_5d`/`BLR_5d`/`mig_str_5d`（`:481,736`）用 **5 日**筹码窗 → "5 日"口径混用 |
| P1-2 | `core.py:199-201,204` | `chip_dates` **17 个标签只对应 11 个日期**（`'0'`≡`'10d'`、`'5'`≡`'D4'`、`'6'`≡`'D3'`、`'7'`≡`'D2'`、`'8'`≡`'D1'`、`'10'`≡`'TD'`）→ 每次 `analyze()` **多打 6 次 `cyq_chips`（35% 冗余）**，而 cyq_chips 配额正是本项目记载过的瓶颈 |
| P1-3 | `core.py:395,405-408` | `for label in sorted(chips_data.keys())` 构建 `ci_traj`：**字典序 ≠ 时序**（实测日期序列非单调）、含重复日期；`ci_traj[:-1]` 意图"排除当日"但**仍包含当日** → CI 换手判定的历史峰值被当日污染。`ci_traj[0]`/`[-1]` 恰好等于最早/当日纯属 ASCII 巧合，任何新标签名即破坏 |
| P1-4 | `market_momentum.py:16,69` + `core.py:622,624` | 缓存条件 `target_date is None` 与调用方（**总传** `target_date`）**永不匹配 → 缓存从不命中**（docstring 却写 "cached"）；更严重的是 `core.py:624 except Exception: _mr = 0.0` 把 regime **静默降级为 0**，而 regime 是星级的第一输入 → 数据故障静默改变星级（`test_golden`/`test_contract` 全部注入 `_market_regime`，因此该路径**从未被测试**） |
| P1-5 | `core.py:53,78`、`run_daily.py:72` | 硬编码 `daily>=170 and chips>=100` / `<100`：170 是**科技池**规模（171 只），医疗池 215 只 → 覆盖率不足也判"完整" |
| P1-6 | `provider.py:10-12` | 兜底吞掉原因、`ts.pro_api` **无 timeout**（对比 `raw_data.py:21` 的 `timeout=15`）、永久缓存、无重试 → 一次瞬时失败即静默关闭整个缓存层 |
| P1-7 | `raw_data.py:60,93` | 缓存命中只比 `cached_end >= end_date`，**忽略 `start_date`** → 请求 30 日窗口可能静默拿到 3 行"完整"数据，`close_30d_max` 等指标随之失真 |
| P1-8 | `core.py:233-239` | `_read_turnover` 用 `_tr[-1]` 当"今日"换手率，但 SQL **无 `ORDER BY`**。实测当前因 PK `(ts_code,trade_date)` 索引顺序侥幸返回升序而正确——属**依赖查询计划的隐式契约**，计划一变即静默取错日期 |
| P1-9 | `core.py:448-456,461-468,599,811,812`；`:360`；`:182-183` | **死计算**（AST 实测）：`D4_score`/`D5_score`/`D6_score`/`D8_score` 算完从未被读取（返回字典只有 D2/D3/D7，`:708` 注释自认 deprecated）；`_wr_alarm` 死变量；`chip_divergence` 因 `_peak_fracture_pct` 恒 0 而退化；`market_type`/`total_share` 加载后未用；`D1_5d_score` 死赋值。每标的每日白算约 30 行 |
| P1-10 | `core.py:865,868` | 返回字典中 `'price_chg_5d'` **重复字面键**，后者静默覆盖前者（`:865` 1 位精度 vs `:868` 2 位）。契约测试只做集合比较，永远发现不了 |
| P1-11 | `core.py` **12 处**（`:797,855,858,872`…） | 用 `'x' in dir()` 反射判断局部变量是否存在 → 掩盖控制流缺陷；`_turnover_5d`/`boost_tag` 实际总会赋值，守卫恒真 |
| P1-12 | `models.py:102` vs `core.py:476` | 契约**只有键名、无类型校验**：声明 `blr_weak: str`，实际赋 `bool`。`test_contract.py` 5 项全部只比键集合；`REQUIRED_FIELDS` 仅 8 个字段（`models.py:149`） |
| P1-13 | `chip_momentum.py:102` vs `:108` | 同一参数**两个默认值**（默认字典 `w_wide_acc=2.0`，`.get` 兜底 `1.3`）；`distribute` 阈值（`:115` 的 `0.03/-0.02/1.3`）硬编码，**无法被池级 `thresholds` 调参**；`horizon` 参数（`:89,:177`）传入但**从未使用**；`peak_conc`/`PATTERNS` 无消费者 |
| P1-14 | `add_stock.py:32` + `config/tech.py:7` | 加标的只写 `[batch].stocks`，而该列表被**当作科技池**读取 → 添加医疗标的会**静默污染科技池**，且永不进入 `medical.py` 硬编码列表。两池配置机制不对称（TOML vs 硬编码 215 行） |
| P1-15 | `pools/__init__.py:8` | `from chipdeep.pools import medical_momentum` 绑定的是**模块**而非函数（实测不可调用）→ 包级 API 陷阱 |
| P1-16 | `run_daily.py:83-84,98,121` | 先 commit 删除整天，再每 50 条 commit；无 `try/finally` → Ctrl+C 留下**已提交的半日数据**；而 `verify_data_quality` 只检查日期存在 → **半日数据通过门禁** |
| P1-17 | `report.py:110-111,78-80` | **硬编码统计数字覆盖 DB 值**（n=106 / acc 70.8%；73%/71%/82%）→ 与 `predictions` 构成第二真相源 |
| P1-18 | `report.py:212-213,225-226` | `price_now` 仅在 `if wac_now:` 内绑定，却在 `if peak_p:` 内使用 → `UnboundLocalError`（数据依赖）未被捕获 → 整份报告失败 |
| P1-19 | `chip_chart.py:128-129` | 把字面 `TODO` 渲染进用户可见的图片 |
| P1-20 | `gen_batch_report.py:19,25,58,70` | 每行重复 `PRAGMA table_info`（N+1）；成功路径不 `close()`；`:58,:70` 未像 `:77` 那样保护 `regime_5d` NULL |

### 3.1 回测门禁（`backtest_guard.py`）的方法学评估

**做得对的部分（应保留）**：
- `periods_for()`（`:144-146`）按 `hold` 步进生成**非重叠**持有期，并用 `--offsets` 平移开工日 → "多开工日"设计正确，直接针对 README 记载的那次教训（−24.71% ↔ +70.08%）；
- 随机对照（`:167`）是**正确的置换式对照**：从当期全池收益向量中**不放回**抽取与策略相同数量的股票、重复 `sims` 次、比较复利净值分位（`:172`）→ 控制了"持仓集中度/参与度"这一混淆；
- `seed=20260101` 固定 → 可复现；每个 `evaluate` 用同一 seed → 策略间**可横向比较**；
- 多切分点矩阵要求"**所有**切分点两段都 PASS 才算稳健"（`:303`）→ 方向保守，自欺空间小；
- 退出码正确（`:325,390` 返回 2），根 wrapper 用 `raise SystemExit` 传播 ✅。

**方法学问题（会影响结论强度）**：

| # | 问题 | 说明 |
|:--|:--|:--|
| M-1 | **20 个"开工日"不是独立样本** | offset 仅相差 1 天、窗口几乎完全重叠（`hold=10` 时相邻 offset 的持有期重叠 90%）→ 报告的 `sd 33.6`、`胜率≥70%`、`最差≥基准最差` 度量的是**对开工日的敏感性**，**不是**策略的抽样误差。四个 PASS 条件因此都比看起来更弱 |
| M-2 | **无多重比较校正** | 15 个策略 × 3–4 个切分点；`--splits auto` 下"1/4 通过"与纯噪声不可区分，代码未做 FDR / Bonferroni。矩阵模式"全切分点通过"是部分缓解，但 `25%/50%/75%` 三个切分点高度相关 |
| M-3 | **未调整价格 → 除权污染** | `ret()`（`:99-101`）直接用 `raw_daily.close`（**不复权**，`schema/raw_data.sql:5-6` 自认），而 `data_flag='adj_break'`（实测 tech 141 行 / medical 112 行）**未被过滤**（`Market` 根本不加载该列）→ 除权日产生假暴跌/假暴涨进入收益 |
| M-4 | **对照在"全选"时退化** | `kk = min(k, len(rv))`；当 `k >= len(rv)`（策略在某日选中全池，如高密度日的 `sig_all`）→ `navsim *= (1+rv.mean())`，随机对照退化为基准本身，分位数失真。tech 池实测每日信号 9–129 只（均值 75，池 171），该退化路径**真实可触发** |
| M-5 | **门禁与标签解耦（优点，但需明确）** | 收益从 `raw_daily` 现价重算、只读 `stars/D1_pattern/cgs` → **不受 P0-1 影响**；但也意味着门禁结论与报表里的 `correct10/chg10` 数字**来自两套不同口径**，README 把它们并列陈述易致误读 |

---

## 四、性能优化机会（量化）

| # | 问题 | 实测/推算 | 建议 |
|:--|:--|:--|:--|
| O-1 | `_get_db()`（`raw_data.py:7-17`）**每次连接**都执行 5×`CREATE TABLE` + 2×`PRAGMA` + `commit`；`analyze()` 每标的调用 provider 约 20 次（17 筹码 + daily + perf + basic） | 171 只/日 ≈ **3,400 次连接、16,800 条 DDL** | 进程内单例连接/连接池；DDL 只在启动时一次 |
| O-2 | `raw_chips` 按 `trade_date` 单独过滤无法利用 PK `(ts_code,trade_date)` | covering index **全扫 16.3M 行 = 1.44 s/次**（`raw_daily` 同类查询 13 ms） | `CREATE INDEX ON raw_chips(trade_date)` 或维护日汇总表 |
| O-3 | `core.py:622` 未传 `_market_regime` 时每标的重复一次 SQL（缓存无效，见 P1-4）；`pools/medical_momentum.py:22-26` 是**循环内单条 SQL（215 次/调用）**，而 `market_momentum.py:43` 已示范单条 SQL 写法 | 医疗池每次 regime 计算 215 条查询 | 池级 regime 每次扫描只算一次；医疗池改单条 SQL |
| O-4 | `analyze._tc_cache` 用函数属性做缓存（`:263,275`） | 无失效、无上限、线程不安全 | `functools.lru_cache` 或显式传参 |
| O-5 | 每 `analyze()` 新建 `TushareLocalProvider`（`:265`），绕过 `provider.py` 单例 | 171 个 `pro_api` 对象/日 | 复用单例 |
| O-6 | `price_trend_chart.py:43-59` 每次绘图额外跑一次 `analyze_one` + Tushare | 结果**未被使用** | 删除 |
| O-7 | `plt.close()` 只在成功路径（`price_trend_chart.py:233`、`chip_chart.py:138`），无 `try/finally` | 异常时 figure 泄漏 | `try/finally` |
| O-8 | `config.toml` 9 个 section 只有 `[batch].stocks` 被读取 | 其余 8 节约 10 KB **死配置**（文件头注释自认） | 删除或标 deprecated |
| O-9 | 打印 vs 日志分裂 | `add_stock` 27 处 `print`、`backtest_guard` 29、`capacity_check` 8、`download_today` 8、`verify` 8；**只有 `run_daily` 用 `log_setup`** | 统一走 `log_setup` |
| O-10 | `backtest_guard.py:36-38` import `RAW_DB` 后立刻**重新推导并覆盖**同名变量 | 死代码 + 与 paths 权威并存 | 直接用 `paths.RAW_DB` |

---

## 五、重构需求与路线图

### 5.1 现在不要做的事
- ❌ **不要为拆分而拆分 `analyze()`**。它 621 行确是最大技术债，但两道安全网（golden 18/86 字段、契约只查键名）**恰好覆盖不到它最容易出错的字段**（见 §6）。在 P0-1/P0-3 修好、测试可离线跑、golden 扩到全字段之前拆它 = 在流沙上施工。
- ❌ **不要再加因子/字段**。策略已被本项目自己的复核证伪；继续加复杂度只会扩大不可验证面。`SignalResult` 已 91 字段，其中 69 个不在任何回归覆盖内。

### 5.2 阶段一：止血（1–2 天，唯一必须立刻做的）
| 任务 | 涉及 | 验收标准（可自动化） |
|:--|:--|:--|
| **A. 停止数据损失** | `db_writer.py:31` 改 `ON CONFLICT DO UPDATE`；`run_daily` 改事务内 upsert | 对已有行重跑一次 `insert_signal()`，`correct5/chg5/correct10/chg10` **保持不变**（写成回归测试） |
| **B. 修 2 处包内路径** | `core.py:816`、`report.py:28` → `from chipdeep.paths import RAW_DB, pool_db` | `analyze()` 可产出非零 `_peak_fracture_pct`；`report` 第 4 卡读到 `n>0` |
| **C. DDL 单一来源 + 建库入口** | 删 `raw_data.py:11-15` 内联 DDL，执行 `schema/*.sql`；补 `raw_turnover` | 空目录建库 → 6 张 raw 表 + `predictions` 齐备；`_read_turnover` 不再静默返回 0 |
| **D. 解除导入期 API 依赖** | `get_provider()` 改 lazy；`chipdeep/__init__.py` 改惰性 | 无 `TUSHARE_TOKEN` 时 `test_star_rules.py` **20 项全过、exit 0** |
| **E. 失败可见** | `run_daily` 加 `sys.exit(2)`；`--report` 真正调 `generate()`；两处 `TextIOWrapper` → `reconfigure` | 全失败时 exit≠0；`--report` 产出文档所述文件 |
| **F. CI 入库** | `git add .github/` 并让 workflow 跑**全部 4 个**测试文件 | push 后 CI 实际执行 40 项 |

### 5.3 阶段二：把"文档声明"变成"测试断言"（3–5 天）
| 任务 | 现状 → 目标 |
|:--|:--|
| 重写 `TestNoRelativeDataPaths` | 现在扫 `'data/` 字面量且**豁免含 `os.path.join` 的行**（恰好放过两个真 bug）→ 改为 AST 断言："`chipdeep/**` 不得出现 `dirname(__file__)` 路径拼接，只允许 `paths.py`" |
| 重写 `TestNoBareExcept` | 现在只查 `except:`（全项目 **0** 处，**恒真**）→ 改为查 `except (Exception\|BaseException)` + `pass`/单行 `return`：**当前 18 处静默吞异常**（17 处 `except Exception: pass` + 1 处 `except (AttributeError, ValueError): pass`，后者位于 `capacity_check.py:109`）：`core.py:73,250,830,943`；`intraday.py:117,126,137,227`；`raw_data.py:112,124`；`report.py:43`；`add_stock.py:65`；`price_trend_chart.py:60`；`backtest_guard.py:243`；`capacity_check.py:109`；`download_today.py:73`；`verify_data_quality.py:162`；`log_setup.py:41` → 白名单化并逐条给出理由 |
| 强化 golden | 现在 8 例 × **18/86 字段（21%）**，未覆盖 69 个（含 `mig_str`/`BLR`/`mig_up`/`struct`/`_peak_fracture*`/`chip_divergence`）→ 覆盖全部 86 字段；并增加**不注入** `_market_regime`/`_cgs_strong` 的用例（否则 regime 路径永不被测，见 P1-4） |
| 契约加类型 | `test_contract.py` 增加 `typing.get_type_hints` 与实际值类型比对 → 立刻暴露 `blr_weak`（`str` vs `bool`）。注意：**写入侧键覆盖已达 90/91，这部分是可靠的，应保留并致谢** |
| schema 契约测试 | 断言 `db_writer.COLUMNS ⊆ schema/predictions.sql`，且 schema 列名/顺序/NOT NULL == 两个实际 DB（当前完全没测） |
| 补最小测试 | `db_writer`（**唯一写库路径，0 覆盖**）、`paths`、`market_momentum`、`medical_momentum`、`run_daily`（现在 `test_run_daily_collects_errors` 只是**子串检查**，一行注释即可满足） |

### 5.4 阶段三：结构性重构（须在 CI + 可靠测试就位之后）
1. **引入 `AnalysisContext`**：取代 `analyze()` 内 30+ 平行局部变量（`bp_map`/`ci_traj`/`d_*`/`_d1_new`…），拆成 `load → bins → pattern → stars → assemble` 五个纯函数；**同批修掉 P1-1/P1-2/P1-3**（统一为 `td` 索引 + 单一标签映射，`labels = {'TD':0,'D1':-1,...}`）。
2. **`SignalResult` 由 TypedDict 升级为 dataclass（或 pydantic）**：86 字段裸 dict + `dir()` 守卫 + 无类型校验，是多数 P1 的温床。迁移成本集中在 7 个下游的 `r.get()`，可用 `__getitem__` 兼容层过渡。
3. **配置收敛**：`core.C`（19 个魔法数）、`chip_momentum` 的 `thresholds`、`config/*.py`、`config.toml` 死节 → 合并为 `chipdeep/config/params.py` + 单一 TOML；两池机制对齐。
4. **数据层**：单一 `Database` 封装（连接复用、`contextlib.closing`、DDL 一次、`ORDER BY` 显式化）；`raw_data.db` 加分区/归档策略（1.6 GB 单文件）。
5. **报告/图表层**：`format_full_report` 385 行 → 卡片驱动渲染；两图表模块抽出共享面板（现有 31 行实质重复）；移除硬编码统计（P1-17）。
6. **文档自动化**：行数/字段数/测试数/版本号改为从 `ast` 与 `__version__` 生成，杜绝 §6.2 那类漂移。

---

## 六、元问题：为什么"防线"没拦住 bug（**本节最重要**）

### 6.1 防线实测台账

| 文档声明 | 实测结论 | 证据 |
|:--|:--|:--|
| P0-A 包级导出符号必须真实存在（AST） | ⚠️ **半失效**：只校验 `chipdeep/__init__.py` 的 `ImportFrom`；`_defined_names` 递归进嵌套作用域（函数内局部名即可满足）；**`__all__` 从不校验**；普通 `import x` 不查。`pools/__init__.py:8` 的模块/函数混淆不在覆盖内 | `test_static.py:47-80` |
| P0-B 全项目禁止裸 except | ❌ **恒真**：只查 `except:`，而全项目 **0 个裸 except、18 处静默吞异常**（17 处 `except Exception: pass` + 1 处 `except (AttributeError, ValueError): pass`）全部放行。把守卫回放到 `except BaseException: pass` / `except Exception: pass` 上 → **0 违规** | `test_static.py:91-114` + §3 清单 |
| P0-B run_daily 必须收集分析错误 | ❌ **子串检查**：只断言源码含 `"errors.append"` / `"r.get('error')"`，**一行注释即可满足**；且 `run_daily` 仍无退出码 → 收集了也无法被感知 | `test_static.py:120-124` + `run_daily.py:124-135` |
| P1 禁止相对路径访问 `data/` | ❌ **反向失效**：`test_static.py:249` 对**含 `os.path.join` 的行直接跳过**——恰好豁免两个真 bug；规则文案还把 `dirname(__file__)` 写作正确做法；`'./data/'`/`'../data/'`/`'data\\'`/`Path('data')` 全不查 | `test_static.py:237-253` |
| P1 禁止配置明文密钥 | ⚠️ **只扫 1 个文件**（`config.toml`，其中 `token=''` 合法通过）；`.py`/`.env`/`.yaml`/`.txt` 不扫，YAML `token: value`（无 `=`）也漏 | `test_static.py:263-285` |
| P1 返回值须符合 `SignalResult` 契约 | ⚠️ **只保名字不保类型**：`blr_weak: str` 实际是 `bool`；重复字面键 `price_chg_5d` 无法发现。**写入侧键覆盖 90/91 是真实有效的**（应保留） | `models.py:102` / `core.py:476,865,868` |
| golden 基线（重构安全网） | ❌ **覆盖 21%**：8 例 × 18 字段，86 个产出字段中 **69 个未检查** | `tests/golden_baseline.json` 实测 |
| CI（`.github/workflows/ci.yml`） | ❌ **存在但未入库**（`git status` → `?? .github/`）→ **从未运行**；即使入库也**只跑 `compileall` + `test_static.py`**，40 项中 26 项永不执行 | git status + ci.yml |
| schema 一致性 | ⚠️ `test_static.py:220` 只**数行数**（52）；`verify_data_quality.py:87` 是 PRAGMA 对比 tech vs medical，**从不读 `schema/*.sql`** → 与文档承诺的"schema 漂移检测"不符 | 两处源码 |

### 6.2 文档与代码漂移（均已量测）

| 严重度 | 文档声明 | 实际 |
|:--|:--|:--|
| S1 | README quickstart（L30-37）与运维手册（L22,34,50,88,281-284）：`python gen_batch_report.py`、`from report import`、`from core import`、`price_trend_chart.py`、`intraday.py` | **这些根文件不存在**（根目录只有 4 个 wrapper）。README 自己在 L122-125 又说"根目录只有 4 个" → **自相矛盾**。正确写法 `python -m chipdeep.apps.*` |
| S1 | architecture §二/§三/ADR6：`configs/tech.py`、`configs/medical.py`、`pools/medical_momentum.py` | 不存在。实际 `chipdeep/config/*.py`、`chipdeep/pools/…`；陈旧的 `configs/` 字样还残留在测试提示与 `medical.py` docstring 中 |
| S1 | 运维手册 L285：`data/flywheel.db` | 不存在（只有 raw_data/tech/medical.db） |
| S2 | README L98 + `test_static.py` docstring：明文 token "随首次提交进入 git 历史"（并建议轮换） | **证伪**：`config.toml` 最早提交 `818a52b` 已是 `token = "${TUSHARE_TOKEN}"`；23 次提交中**从未**出现 token 字面量或 32+ 位十六进制串 → 应撤回该声明与轮换建议 |
| S2 | architecture：`core.py` **959** 行、`analyze()` **622** 行 | 实际 **949** / **621**（L254-874） |
| S2 | architecture §二 21 个模块行数 | **19 个错误**（最离谱 `backtest_guard.py` 317 → 实际 394）；总数自相矛盾（表头"22 模块/~3,900"，§二"20 个/3,852"，表内合计 3,970）→ 实际 **25 个非 `__init__` 模块 / 4,365 行** |
| S2 | README L96"两处 5 vs 10" vs architecture/test_static"三处" | 口径不一 |
| S3 | README L86/L99"90 字段" | 实际 **91**；architecture §七"static 12 项"→实际 **14**；§一"tests/ (38 项)"→实际 **40** |
| S3 | architecture §九"`LEGACY/` 21 个归档脚本" | 路径实为 `archive/LEGACY`，**34 文件 / 28 .py** |
| S3 | 版本号 | 6 处口径（见 §1） |

### 6.3 P0-2 的完整因果链 —— 一个自足的"自欺"标本

```
v2.9.2 重构：core.py 从 engine2.0/ 移入 chipdeep/engine/（git 记录为 rename，内容不变）
   ↓
同一行 os.path.join(os.path.dirname(__file__), "data", ...) 解析目标由正确变为不存在
   ↓
sqlite3.connect 抛 OperationalError —— 被 except Exception: pass 吞掉（无日志、无告警）
   ↓
golden 基线只比对 18/86 字段，而 _peak_fracture / _peak_fracture_pct / chip_divergence
   恰好都在未覆盖的 69 个字段中 → 基线全绿
   ↓
静态"相对路径"规则对任何含 os.path.join 的行 continue → 规则全绿
   ↓
回归报告可以诚实地宣称"回测输出与重构前逐字段一致"
   ↓
结论：缺陷存活至今，直到一次人工阅读才发现
```

**这正是 `docs/methodology/falsification_playbook.md` 要防的事，但它只防"策略结论"，不防"代码结论"。** 建议补充第 9 条，并把它作为本项目方法论资产的下一个增量：

> **规则 9（代码级证伪）**：任何"防线已建立"的声明，必须伴随一次**故意破坏该防线**的验证（mutation test）。例如：临时在 `core.py` 写入一句裸 `except:` 与一句 `except Exception: pass`，确认测试分别报警。本项目实测结果是——**两者都不报警**。

---

## 七、与策略有效性的关系：工程投入的边界

| 事实 | 数值 |
|:--|:--|
| `predictions` 覆盖交易日 | 381（`20250303–20260918`） |
| 其中**有 T+10 标签**的交易日 | **158 / 159**（41% / 42%），标签窗口 `20260112–20260904` |
| T+10 非重叠持有期数 | ≈ **16 个** |
| 每日信号数 | tech 9–129（均值 75，池 171）；medical **1**–215（均值 128，池 215） |
| 无信号的股票 | **被静默丢弃**（`run_daily.py:93-94` 对 `stars<=0` 直接 `continue`）。**自我修正（2026-10-05）**：该结论**只对 tech 成立** —— tech 确实无 0★ 行；但 `medical.db` 实有 **12,062 行 `stars=0`**（其中 11,957 行带 T+10 标签，源自历史 LEGACY 重建）。因此医疗池的"无信号"基线**并不缺席**：0★ acc 42.2% / EV +0.02%，是各档最低。原文把 tech 的观察过度概括到了两池 |
| 存放的信号行 | tech 28,542 / medical 48,845 |

**推论**：
1. **16 个独立持有期无法支撑"稳健性矩阵"级别的结论**——这与 README 自认的"统计功效不足"一致。而 `backtest_guard` 的 20 个开工日**不是**独立样本（M-1），进一步放大了不确定性。
2. **P0-1 的严重性被低估**：可回测样本（存档标签）是项目唯一稀缺资产，每次历史重扫都在削减它。这是**唯一必须立刻修**的缺陷。
3. **扩大样本的现实路径**是"保住标签 + 把扫描窗口向前延伸"，而不是继续加因子。`raw_data.db` 已有 164,402 行 `raw_daily`（`raw_cal` 638 行），具备向前回填的物理条件。
4. 因此 **重构 ROI 排序**应为：
   `数据不丢(P0-1) > 建库可复现(P0-3) > 路径回归(P0-2) > 失败可见(P0-4/F) > 测试可信(阶段二) > 结构拆分(阶段三)`
   —— architecture.md §九 把"`analyze()` 621 行"列为 P1 榜首，**排序是错的**。

---

## 八、附：证据与可复现命令

```powershell
# 0) 仓库根在上一级
git -C .. log --oneline -3        # 795653e refactor(structure): 代码包化 + 目录整理 (v2.9.2)
git -C .. status --short          # ?? .github/   ← CI 从未入库

# 1) P0-2 实证：同一行、两个位置、两种命运
git -C .. show 795653e~1:engine2.0/core.py    | Select-String 'dirname\(__file__\)'   # :824  正确
git -C .. show 795653e:engine2.0/chipdeep/engine/core.py | Select-String 'dirname\(__file__\)'  # :816 失效

# 2) P0-6 实证：任意非空 token 即可全绿
$env:TUSHARE_TOKEN="dummy"        # 无此行 → 26/40 报错；有此行 → 40/40 OK
python tests/test_static.py       # 14 OK
python tests/test_star_rules.py   # 20 OK
python tests/test_contract.py     # 5  OK
python tests/test_golden.py       # 1  OK (8 例)

# 3) P0-1 实证（务必在 data/ 副本上做，勿动原库）
#    对任一 correct10 非空行执行一次 insert_signal() → correct5/chg5/correct10/chg10 全变 NULL

# 4) 标签覆盖
sqlite3 data/tech.db "SELECT COUNT(DISTINCT T_day) FROM predictions WHERE chg10 IS NOT NULL;"  -- 158

# 5) 静态量测（AST）
#    analyze() 621 行 / 86 唯一返回键 / 'price_chg_5d' 重复键 / 18 处 except-pass / core.py 12 处 dir()
#    golden: 8 例 × 18 字段，未覆盖 69 个产出字段
#    raw_chips 按 trade_date 计数 covering index 全扫 = 1.44 s
```

**评审边界（明确未验证项）**：
- 未执行完整流水线（无真实 `TUSHARE_TOKEN`）→ **未端到端验证** `run_daily` 的真实运行结果与网络行为；
- `M-3`（除权污染的实际影响幅度）与 `M-4`（对照退化）**未做数值模拟**，仅由代码路径确认可达；
- 标签覆盖率随每次扫描变化，上表为 2026-10-04 快照；
- architecture.md 声称的**策略结论**（4 切分点 × 14 策略）本次**未独立复核**，本文只评估其代码与门禁实现；
- `backtest_guard` 的统计结论**未被重新计算**（未运行），M-1/M-2 是对其**方法设计**的评估，非对其历史输出的否证。

---

*本评审只做只读分析：未修改任何源码、测试或 `data/` 下的数据库（`data/*.db` mtime 保持不变，`chipdeep/` 下无残留文件）。P0-1 的复现全部在 `%TEMP%` 的数据库副本上完成，副本已删除。*

# chip-deep engine2.0 — 方案 A（止血 + 冻结）实施报告

**实施日期**: 2026-10-04 | **目标版本**: v3.0.0 | **范围**: 步 0–3（止血 + 冻结）
**变更规模**: 46 个文件（工作区内 45 + CI 配置 1）| **测试**: 40 项 → **76 项**
**关联文档**: 代码评审 [code_review_20261004.md](code_review_20261004.md) · 方案 [refactor_plan_20261004.md](refactor_plan_20261004.md)

---

## 〇、验收结论（对照方案 A 的四步）

| 步 | 目标 | 验收标准 | 结果 |
|:--|:--|:--|:--|
| **0** | 建立可信基线 | 守卫重写为 AST 语义检查 + mutation 自检；golden 覆盖全部字段；CI 跑全部测试文件 | ✅ 3 条"恒真防线"修复；golden **18 → 89 字段/例**；CI 现在跑 **6 个**测试文件（原先只跑 1 个，且**从未入库**） |
| **1** | 数据止血 | **重扫历史日不得丢标签** + 建库可复现 + 失败可见 | ✅ 已复现原缺陷并修复；标签零丢失（回归测试固化）；空目录可一键建库；`run_daily` 退出码 0/2 |
| **2** | 导入纯度 | 无 `TUSHARE_TOKEN` 也能跑测试 | ✅ 实测：**无 token 时 76 项全过**（原先 26/40 连收集都失败） |
| **3** | 路径 / 配置收敛 | 路径违规 0；参数单一来源 | ✅ `__file__` 违规 **3 → 0**；`core.C`(22 键) + `chip_momentum` 双默认阈值 → `config/params.py` 单一权威；`config.toml` 9 节 → 1 节 |

---

## 一、P0 缺陷：修复与证据

### P0-1 重扫清空回测标签 —— 已修复

**原实现**：`db_writer` 用 `INSERT OR REPLACE` 只写 38/52 列 → 其余 14 列（含 `correct5/chg5/correct10/chg10`）被置 NULL；叠加 `run_daily` 扫描前 `delete_day()`，**重扫任意历史日即永久摧毁该日标签**。

| 证据 | 内容 |
|:--|:--|
| 修复前（临时副本复现） | 对 `20260408/600584.SH` 执行一次 `insert_signal()`：`correct5=1→NULL`、`chg5=3.84→NULL`、`correct10=1→NULL`、`chg10=8.41→NULL`、`fused_signal='🟡 波段看多'→NULL` |
| 修复后 | 同一操作：**四列全部保持原值**（新增回归测试 `test_insert_signal_does_not_wipe_label_columns`） |
| 结构性根治 | `db_writer.SIGNAL_COLUMNS`（38 列）与 `labels.LABEL_COLUMNS`（4 列）**由两个模块独占**，测试断言二者**不相交** —— 误删在结构上不再可能 |
| 陈旧行 | `sync_day()` 只清理**无标签**的陈旧行；**带标签的行一律保留**（另一个回归测试固化） |

### P0-2 包化重构引入的路径失效（3 处）—— 已修复并**从源头禁止**

| 位置 | 原解析目标 | 状态 |
|:--|:--|:--|
| `engine/core.py:816` | `chipdeep/engine/data/raw_data.db`（不存在） | ✅ 改为 `chipdeep.paths.RAW_DB` |
| `apps/report.py:28` | `chipdeep/apps/data/tech.db`（不存在） | ✅ 改为 `pool_db(pool_id)` |
| `tools/backfill_tech_gaps.py:22` | `chipdeep/tools/data/tech.db`、`chipdeep/tools/config.toml` | ✅ 改为 `chipdeep.paths` |

**修复效果可见**：全字段快照对比显示 `tech/300308.SZ@20250303` 的 `_peak_fracture` 由 `False → True`、`_peak_fracture_pct` 由 `0.0 → -6.4` —— 该功能此前**永久为假**，现已真正生效。

**源头治理**：`docs` 中"禁止相对路径"的规则被替换为更强的**路径权威**规则——`chipdeep/` 内除 `paths.py` 外**禁止出现 `__file__`**（AST 检查 + mutation 自检）。原防线之所以失效，是因为它用正则扫 `'data/` 并 `if "os.path.join" in line: continue`，**恰好豁免**了上述三处。

### P0-3 数据层无法由代码重建 —— 已修复

| 项 | 修复前 | 修复后 |
|:--|:--|:--|
| DDL 权威 | `schema/*.sql` **无代码执行**；`raw_data.py` 内联 5 条 DDL（漏 `raw_turnover`）；`predictions` 全仓无人创建 | `storage/schema.py` 执行 `schema/*.sql`（唯一权威），`db.connect()` 幂等建表 |
| 建库入口 | 无 | `python -m chipdeep.tools.init_db`（`--indexes` 可选建索引） |
| 漂移检测 | 无 | `schema.diff()` + 质量门禁 `[8] schema 漂移` |
| 实测 | 空目录必 "no such table"，`turnover` 静默为 0 | 空目录建出 **6 张 raw 表（含 `raw_turnover`）+ 52 列 predictions** |

### P0-4 关键入口无失败信号 —— 已修复

| 问题 | 修复 |
|:--|:--|
| `run_daily --report` 只 import 未调用，且打印的文件名与实际不符 | 真正调用 `generate()` 并打印真实路径 |
| 两处 `io.TextIOWrapper(sys.stdout.buffer)` 二次包装（GC 后 `I/O operation on closed file`） | 统一 `log_setup.ensure_stdout_utf8()`（`reconfigure`） |
| `__main__` 无 `sys.exit` → 171/171 失败也返回 0 | 返回 0 / 2（有失败或当日 0 信号） |
| 先 `delete_day` commit、再每 50 条 commit → 中断留下**已提交的半日数据** | **单事务** `sync_day()`：先全部算完再一次性写入（原子性有回归测试） |

### P0-6 无凭据时 26/40 测试无法运行 —— 已修复

`chipdeep/__init__.py` 改为**惰性门面**（PEP 562 `__getattr__` + `_EXPORTS` 映射），`provider.get_provider()` 改为**首次调用时才构造**。

| 环境 | 修复前 | 修复后 |
|:--|:--|:--|
| 无 `TUSHARE_TOKEN` | 26/40 无法运行（`test_star_rules` 20 项、`test_contract` 5 项收集即崩） | **76/76 通过**（运行时用例正常 skip） |
| 有（假）token | 40/40 | 76/76（运行时用例**真正执行**） |
| 无第三方依赖（CI 真实环境） | `import toml` 必然 ImportError | **76/76 通过**（用 `tomllib`；缺依赖的用例 skip 而非 error） |

---

## 二、行为变更台账（**必须逐条可解释**）

方法：在改动前先抓取 8 个 golden 用例的**全部 90 字段**快照，改动后逐字段比对（共 720 字段）。

**结果：只有 10 处变化，全部是预期的：**

| # | 字段 | 变化 | 性质 |
|:--|:--|:--|:--|
| 1 | `engine_version` | `'v1.0.0'` → `'3.0.0'`（8 例） | 有意：版本号统一到 `chipdeep/version.py`（原先 6 处口径） |
| 2 | `_peak_fracture` | `False` → `True`（1 例） | 有意：**P0-2 修复后该功能才真正生效** |
| 3 | `_peak_fracture_pct` | `0.0` → `-6.4`（1 例） | 同上 |
| 4 | `blr_weak` / `fast_decline` | `np.bool_` → `bool`（3 例） | 类型归一，**真值完全相同**（快照里 np 标量被序列化成 `'False'`/`'True'` 字符串） |

其余 710 个字段**逐位不变** —— 包括参数从 `core.C` 迁移到 `params.py`、`chip_momentum` 阈值合并、连接共享、`ORDER BY turnover`、`dir()` 守卫移除、重复键删除等全部结构性改动。

**且旧基线锁定的 18 个字段差异为 0 处**（`regen_golden.py --dry-run` 的对照输出）。

> **顺带修复**（同一批改动中发现）：
> * `core.py` 返回字典里 `'price_chg_5d'` **重复字面键**（后者静默覆盖前者）→ 删除，保留原先生效的 2 位精度值 —— 由新守卫 `TestNoDuplicateDictKeys` 自动抓出；
> * `analyze()` 返回值中 **15 个字段实为 `np.float64`、若干 `np.bool_`** → 新增 `_as_native()` 归一为原生类型（数值不变）。这同时解释了"为何全字段 golden 此前根本生成不出来"（`json.dumps` 直接 TypeError）；
> * `models.py` 的 `blr_weak: str` 实为 `bool` → 修正，并由新增的**类型契约测试**守住。

---

## 三、新增能力

### 1. 标签可重建（此前**根本做不到**）

**关键发现**：`chg10/correct10` 在**整个仓库（含 archive/LEGACY）中没有任何写入者** —— 只有读取方。也就是说 T+10 标签一旦被清空即**永久丢失**。`labels.py` 是首个活跃实现。

| 验证 | 结果 |
|:--|:--|
| 用**存量标签反向校验**语义（独立实现 vs 库中值） | tech T+5 12,884 行 / T+10 12,420 行；medical T+5 26,980 行 / T+10 26,462 行 —— **合计 78,746 行，零不一致** |
| 恢复潜力（`rebuild_labels --dry-run`，**未写库**） | tech 可补 **T+5 +15,272 / T+10 +15,328** 行；medical 可补 **+21,438 / +21,488** 行 |
| 安全默认 | `refresh(force=False)` 只填 NULL、绝不覆盖已有标签；`--dry-run` 不写库；写入按批事务 |

当前覆盖率（诚实口径，分母为"可打标行"）：tech T+10 **43.8%**、medical **54.4%** —— 质量门禁新增的 `[9] 标签覆盖` 因此**如实 FAIL** 并指向修复命令。

### 2. 可复现建库
`python -m chipdeep.tools.init_db` —— 6 张 raw 表（含曾漏建的 `raw_turnover`）+ 两池 52 列 predictions，幂等、秒级；`--indexes` 才建索引（避免在 1.6 GB / 16.3 M 行的 `raw_chips` 上意外触发耗时建索引）。

### 3. 质量门禁新增两项能力
* `[8] schema 漂移`：`schema/*.sql` vs 实际 DB 的列名/**顺序**双向比对（此前**不可检测**）；
* `[9] 标签覆盖`：以"T+10 已到期"的行作分母（尾部未到期不冤枉），<90% 判 **FAIL**。

---

## 四、结构性改进清单

| 项 | 前 | 后 |
|:--|--:|--:|
| 静默吞异常（`except Exception: pass`） | 18 处（全部放行） | **0 处未标注**；7 处显式标注 `# noqa: BLE001 - 理由`，其余改为记录日志 |
| `__file__` 路径推导（`paths.py` 外） | 3 处（2 处静默失效） | **0** |
| `dir()` 反射判断局部变量 | 12 处（`core.py`） | **0** |
| 重复 dict 字面键 | 1 处 | **0** |
| 参数权威来源 | `core.C`(22) + `chip_momentum` 双默认值(2) + 内联医疗阈值(6) | `config/params.py` **单一** |
| 版本号权威 | 6 处口径 | `chipdeep/version.py` **单一** |
| `config.toml` | 9 节 / 62 行（8 节死配置） | **1 节 / 19 行** |
| 包导入副作用 | 导入即构造 Tushare 客户端 | **零副作用**（有子进程断言） |

---

## 五、测试与验证

**三种环境全部 0 失败：**

| 环境 | 结果 |
|:--|:--|
| 完整依赖 + 假 token | **76 项通过** |
| 完整依赖 + 无 token | **76 项通过**（2 项运行时用例 skip） |
| 按 CI 方式（无 PYTHONPATH）+ 无第三方依赖 + 无 token | **76 项通过**（25 项 skip，**无 error**） |

**新增测试的价值点**：每条守卫都带 **mutation 自检**——把守卫回放到**故意写坏**的合成源码上，断言必须报警。例如：
* `except Exception: pass` → 必须被抓到（原防线**抓不到**，这正是 18 处漏网的原因）；
* 伪造一个指向不存在符号的包级导出 → 必须被抓到；
* `produced_keys()` 必须 ≥80（防止"提取器失效 → 断言恒真"，本次真的踩到过一次）。

---

## 六、明确未做（不属于方案 A 步 0–3）与遗留风险

| 项 | 说明 |
|:--|:--|
| `intraday.py:216` `_cg()` 未定义（P0-5） | **未修**：`except` 已标注理由，盘中 `fused_signal` 仍不产生。属步 5 的内容清理 |
| `analyze()` 仍 621 行 | 按方案 A 约定**不动**（拆分属步 5；且需在测试网更可靠之后） |
| 时间窗口错位（P1-1：`'D1'=td[-3]` vs `d_d1=td[-2]`；4 日价窗 vs 5 日筹码窗） | **未修**：这会**改变数值**，按"语义修复与结构重构分流"原则需单独提交 + 重跑 `backtest_guard` |
| `ci_handover` 按字典序拼装（P1-3） | 同上（改了会变数值） |
| `report.py` 硬编码统计数字（P1-17） | **未修**（展示层，非本步范围） |
| `market_momentum` 每次调用重读 config.toml / 缓存条件永不命中 | **未修**（性能项，属优化清单 O-3） |
| `raw_chips` 16.3M 行按 `trade_date` 全扫 1.44 s | 索引已写入 `schema/raw_data.sql`，但**默认不建**；需显式 `init_db --indexes`（会耗时并增大文件） |
| `README`/`architecture.md` 其余陈旧内容 | README 的测试/防线/目录/快速开始已更新；`architecture.md` 仍有多处行数与路径错误（未在本步范围） |
| `backtest_guard` 方法学（多重比较、除权污染、开工日非独立） | **未改**（属分析结论层，需单独评审） |

**已知风险**：
1. **首次运行 `init_db --indexes`** 会给 `raw_data.db` 建索引（1.6 GB / 16.3 M 行），耗时且文件增大 —— 默认关闭，需显式启用；
2. `labels.refresh` 按 500 行分批提交，极端情况下可能出现"某日部分标签已写"——但它是**幂等补充**（只填 NULL），重跑即收敛，不会写错值；
3. 我的 `analyze()` 返回值归一化（`_as_native`）会新建一个 dict 对象；下游全部按 dict 消费，无引用别名依赖（已核）。

---

## 七、回滚方式

本次改动**已提交**（`1ba75c6`，46 个文件；详见 §十）。回滚选项：
1. 查看：`git -C .. show --stat 1ba75c6`；
2. 精确回滚：`git -C .. revert 1ba75c6`（生成反向提交，保留历史）；
3. 硬回滚（⚠️ 丢弃全部修复）：`git -C .. reset --hard 33f269f`；
4. **数据侧回滚**：标签恢复前的备份在 `%TEMP%\tech.db.bak-20261005`、`medical.db.bak-20261005`
   （字节数与主库一致，已用于验证"未覆盖任何已有标签"）。数据库本身不入库（`.gitignore`）。

**后续顺序建议**：① 重生成批量报告并与新 acc 对照（§十.3）；② 用新样本重跑 `backtest_guard`；
③ 清理 `report.py` 硬编码统计；④ 再考虑步 4–5（窗口统一 / `AnalysisContext` 拆分），
且每次改动前先跑 `CHIPDEEP_REQUIRE_GOLDEN=1 python tests/test_golden.py`。

---

## 八、本次实施中发现并顺带修复的"计划外"缺陷

| # | 缺陷 | 发现方式 |
|:--|:--|:--|
| 1 | `core.py` 返回字典重复键 `'price_chg_5d'` | 新守卫自动抓出 |
| 2 | `analyze()` 15 个字段泄漏 `np.float64`、若干 `np.bool_`（导致全字段基线**无法生成**） | 生成基线时 `json.dumps` 报错 |
| 3 | `models.py` `blr_weak: str` 实为 `bool` | 新增类型契约测试 |
| 4 | `backfill_tech_gaps.py` 第三处包内路径失效 | 审阅反馈后复核确认 |
| 5 | `test_static.py` 用 `import toml`（第三方依赖）与"仅标准库"声明矛盾，CI 必然失败 | 模拟无依赖 CI 环境 |
| 6 | 测试的键提取器在 `return _as_native({...})` 后**静默返回空集** → 覆盖率断言恒真 | 自检发现（已加非空断言） |
| 7 | `regen_golden` 先开文件再序列化 → 中途异常把基线写成半截文件 | 实际发生并修复（改为先序列化、再原子替换） |

---

## 九、对抗性复核（第二轮验证）—— 它证伪了我 6 个说法，已全部修订

第一轮结论由我自己验证；随后启动一个**只读的独立对抗性复核**，要求它"假设实施者过度自信，去证伪每一条声明"。
它做的第一件、也是最有价值的一件事是：**发现 v2.9.2 仍完整存在于 git HEAD**，于是把旧引擎导出后与新代码**并排差分运行**（8 个 golden + 46 个随机 (code, day) 用例、两池、离线）—— 这比我原本的"前后快照对比"证据更硬。

**它确认的（证据强度高于我的自证）**：
* upsert 保标签：同一行在 HEAD 的 `INSERT OR REPLACE` 下变成 `(None,None,None,None)`，在 v3.0.0 下 `(1, 3.84, 1, 8.41)` 完整保留；
* `sync_day` 原子性（含 DELETE 回滚）；
* 标签语义精确：**25,304 次独立重算，0 不一致**；
* 行为仅 3 项 delta：54 个用例并排跑，**唯一差异就是声明的 3 项**（`engine_version`、`_peak_fracture*`、numpy 标量→原生类型），其余全部逐位相同。

**它证伪的（我的错误，已修订）**：

| # | 我的说法 | 实际 | 修订 |
|:--|:--|:--|:--|
| 1 | "70 项测试三环境 0 失败，CI 可跑" | **CI 第 1 步就是红的**：`tests/test_guards.py` 缺 `sys.path` 自举 → `ModuleNotFoundError`，exit 1 | 加自举。**根因是我的验证方式**：我每次运行都设了 `PYTHONPATH`，把它掩盖了 —— 现已改为**按 CI 方式（不设 PYTHONPATH）**验证；新增用例 21 项，全套 76 项 |
| 2 | `labels.refresh` "中途失败不会留下半截" | 按批提交，崩溃可留下 40/95 已打标 | 改正 docstring：幂等收敛，但不能声称无痕迹 |
| 3 | `db_writer` "全仓无活跃代码可重建标签" | **我自己的 `labels.py` 就是**（`force=True` 重填 28,156 行） | 改正 docstring 指向 `labels.refresh()` |
| 4 | 静默异常守卫已可防复发 | 占位理由（`- x` / `-.` / `- TODO`）即可豁免；`continue` / `return None` / `...` 形态**完全不检测** —— 其中 `market_momentum.py:74` 正式是"regime 静默变 0"的入口 | 识别 4 种"无可观测动作"形态；理由须 ≥8 字且非占位；加**数量棘轮** `MAX_ANNOTATED_SILENT`；3 处补齐（`market_momentum` 改为**记日志**，另两处标注） |
| 5 | 路径权威规则不可绕过 | `globals()['__file__']` 可绕过 | 规则覆盖字符串形式的 `__file__` |
| 6 | `run_daily` 退出码只有 0/2 | `--pool fool` → 未捕获 `ValueError` + traceback，exit 1 | `--pool` 加 `choices=`，现为干净报错 + exit 2 |
| 7 | `chip_divergence` 是"统一背离指标" | 它在 try **之前**计算，永远读不到 `_peak_fracture_pct`（恒 0）→ 该维度是**死代码** | 计算移到 try 之后；删除死变量 `_wr_alarm`；注释改为与代码一致的 `min` 语义。**已确认该字段仅用于展示**（`gen_batch_report.py:133`、`report.py:279`），不影响星级与回测 |

**复核指出的其它清理（已做）**：`delete_day`（0 调用者、破坏性 → 删除）、`PRESERVED_COLUMNS`（0 引用 → 删除）、`COLUMNS`（保留为兼容别名）、`schema.diff` 单向 → **双向**（live DB 里的 `verification_history` 此前永不发现，现报 WARN）、`raw_data.py` 的 `raw_basic` 位置式 INSERT → 显式列名。

**新发现的覆盖缺口（已记录，未修）**：`chip_divergence` 的顺序修复是真实语义变更，但**10 个 golden 用例恰好都不触发**（`_price_gap ≤ _peak_fracture_pct`），因此该修复**不被 golden 锁定**；要锁需要可注入 `ctx` 的单元测试（属步 5）。同理，**无 token 时黄金回归会静默 skip**，于是 CI 里最强的网从不运行 —— 已加 `CHIPDEEP_REQUIRE_GOLDEN=1` operator 模式（不可用即 **FAIL**，实测无 token 时 exit 1），并写进 README 的改动前流程。

**复核明确未验证的**：真实 `TUSHARE_TOKEN` 下的 API 路径（`raw_chips` 未命中 / `cyq_perf` / daily 补下载）、生产模式 `run_daily`（被禁）、`medical.db` 的 upsert（只在 `tech.db` 副本上验证）、归档脚本。

> **第二轮复核的额外启示**：我第一轮的"证明"里有一处是**自我确认**——用自己的 PYTHONPATH 环境验证"CI 可跑"。
> 这与项目历史上"防线看起来在守"是同一类错误。已把"**用与 CI 完全相同的方式再跑一遍**"写进本报告的验收清单。

---

## 十、收尾操作（2026-10-05）：提交 + 标签恢复

### 1. 已提交

```
1ba75c6  refactor(v3.0.0): 方案A 止血+冻结 —— 数据安全 / 导入纯度 / 路径与配置收敛
         46 files changed, 4729 insertions(+), 817 deletions(-)
```

`git status` 已清空；`.github/workflows/ci.yml` **首次入库**（此前一直是未跟踪状态，因此 CI 从未运行过）。

### 2. 标签恢复已执行（此前 43.8% / 54.4% —— 项目唯一稀缺资产长期欠填）

```
python -m chipdeep.tools.rebuild_labels --pool all      # 5 秒
```

| 池 | T+5 | T+10 | 有 T+10 标签的交易日 |
|:--|:--|:--|:--|
| tech | 45.1% → **98.6%**（+15,206 行） | 43.7% → **97.2%**（+15,192 行） | 158 → **373 / 381** |
| medical | 55.3% → **99.1%**（+21,380 行） | 54.3% → **98.2%**（+21,376 行） | 159 → **371 / 381** |

**安全证据（全部实测）**：
* 与重建前备份逐值对比：**157,492 个已有标签值零变化**（tech 50,608 + medical 106,884）→ 证明"只填 NULL"成立；
* `data_flag` 污染行跳过 141（tech）/ 112（medical），其标签保持 NULL —— 未把除权跳变灌回统计；
* 质量门禁：**FAIL 2 → 0，exit 1 → 0**（`[9] 标签覆盖` 由 43.8%/54.4% 转为 PASS）；
* 77 项测试仍全绿。

> ⚠️ **在写生产库之前，本次还修掉了自己工具里的一个缺陷**：`labels.refresh` 第一版会把
> `data_flag` 的污染行一并填上（248 行），等于把除权跳变重新灌回准确率统计 —— 与 schema
> 第 19-20 行的约定冲突。已加过滤条件 + 回归测试（`test_flagged_rows_are_never_labelled`）。

### 3. ⚠️ 由此产生的一项**必须知道**的口径变化

标签样本从"仅 2026 年部分时段、43%"扩大到"几乎全历史、97%"，因此**一切基于存档标签算出来的
准确率都会变化**（通常更可信，因为样本大了约 2.3 倍）：

| 受影响 | 说明 |
|:--|:--|
| `gen_batch_report` 的 per-star `acc / EV / 盈亏比 / Kelly` 表 | 分子分母都变了，需重新生成后再引用 |
| `report._get_bt`（个股报告第 4 卡"回测参考"） | 同上 |
| `core.base_stars()` docstring 里引用的医疗池各档 acc（65.8/59.1/53.9/28.7%） | 由旧 17.7k 记录子样本得出，**已过期** |
| `report.py:78-80,110-111` 的**硬编码**准确率（P1-17，本次未修） | 现在比之前更偏离真实值，建议尽快改为读库 |
| `backtest_guard.py`（README 的"已知结论"表） | ✅ **不受影响** —— 它从 `raw_daily` 现价重算收益，不读标签列 |

**建议的下一步（按价值排序）**：
1. ~~重新生成一次批量报告，观察 per-star acc 在新样本下如何移动~~ → **已完成（2026-10-05）**：
   结论见 [`star_ranking_20261005.md`](star_ranking_20261005.md) —— **acc 曲线近乎平坦**
   （5★ 52.9% ↔ 1★ 51.5%，极差 1.4pp 且非单调），恢复前的 10pp"梯度"是 2026 年窗口的假象；
   报告层已加护栏，会自动声明"本表不支持星级排序"。
2. ~~用新样本重跑 `backtest_guard`~~ → **已完成**：15 策略 × 3 切分点 = **0/3 全部 FAIL**。
   （注：该工具从现价重算收益、**不读标签**，因此结论与标签恢复无关，仅作交叉印证。）
3. ~~把 `report.py` 的硬编码统计改为读库（P1-17）~~ → **已完成**：`report.py` 与
   `gen_batch_report.py` 中所有硬编码准确率（STRONG 73%、fresh_5 n=106/acc=70.8、
   熔断日 55.8% vs 61.6%）已全部改为实时读库；样本不足时显示"样本不足 n=…"，不编造数字。
4. 再考虑步 4–5（窗口统一 / `AnalysisContext` 拆分）—— **未做，且会改变数值**，需单独提交 + 重跑门禁。

---

*本报告的全部数字均可通过直接运行 `tests/*.py`、`python -m chipdeep.tools.{init_db,rebuild_labels,verify_data_quality}` 复现。所有破坏性验证（P0-1 复现、重建演练）均在 `%TEMP%` 副本上完成；正式标签恢复已按上文执行，并与备份逐值核对。*


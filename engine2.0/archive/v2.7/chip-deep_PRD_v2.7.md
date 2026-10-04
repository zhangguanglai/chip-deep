# chip-deep — 产品需求文档 v2.7

> 面向 A 股活跃交易者的筹码动能监控引擎。基于 Tushare L2 筹码数据，11 帧轨迹分析识别 5 种主力操盘模式，输出星级决策信号，本地回测飞轮支撑策略验证。

---

## 一、产品概述

### 1.1 产品六页纸

| 维度 | 内容 |
|:--|:--|
| **为谁** | 波段交易者 (1-4周持仓)、策略研究员 |
| **解决什么** | K 线看不清底仓成本与高位派发；同花顺/东方财富只有截面无历史对比 |
| **怎么解决** | 11 帧筹码轨迹分析 + pattern 识别 + ★★★★★ 星级 + 成本动能标注 + 本地回测飞轮 |
| **独特价值** | ① 多时间窗迁移对比（非单日截面）② 可本地回测验证 ③ 结构化信号而非原始数据 |
| **数据基础** | 科技池 171只×108日=9,574 | 医疗池 215只×85日=17,667，T+5 验证率 94% |
| **当前阶段** | v2.7 — 多池架构 + 星级精简 + 增强标注 |

### 1.2 目标用户与使用场景

| 角色 | 特征 | 典型使用 | 频率 |
|:--|:--|:--|:--|
| **波段交易者** | 持仓周期 1-4 周 | 收盘后跑全量分析，查看星级排名 | 每日 1 次 |
| **日内交易者** | 持仓周期 1-3 天 | 14:00 跑盘中分析 | 每日 2-3 次 |
| **策略研究员** | 验证策略假设 | 回测面板做数据切片分析 | 每周 1-2 次 |

### 1.3 竞品差异化

| | 同花顺筹码分布 | 东方财富主力资金 | **chip-deep** |
|:--|:--|:--|:--|
| **数据维度** | 单日截面 | 单日资金净流 | 10 日三维迁移 |
| **量化评分** | 无 | 无 | pattern + ★★★★★ + 成本动能 |
| **回测验证** | 无 | 无 | 本地 108 天飞轮 |
| **盘中模式** | 实时筹码 | 实时筹码 | T-1 筹码 + 实时 K 线 |
| **自定义池** | 固定 | 固定 | 科技/医疗 可配置 |

### 1.4 成功指标

| 指标 | 基线 | 目标 |
|:--|:--|:--:|
| 5★ T+5 准确率 | 58.8% (n=633) | >55% |
| 4★ T+5 准确率 | 55.5% (n=660) Bear | >55% ✅ |
| 新鲜5★ T+5 准确率 | 70.8% (n=106) | >70% |
| 星级单调递减 | 59→52→49→49→44 | 持续 |
| 数据覆盖 | 171/171 = 100% | >95% |
| 全量耗时 | ~5 min | <10 min |
| 医疗池 4★ T+5 准确率 | 57.1% (n=273) | >55% ✅ |
| 医疗池 星级单调递减 | 57→48→44→33 | 持续 ✅ |

---

## 二、核心指标定义

### 2.1 指标字典

| 指标 | 数据源 | 公式 | 窗口 | 用途 |
|:--|:--|:--|:--|:--|
| **D1_pattern** | cyq_chips 11帧 | 峰位/宽度/成本轨迹 → 5种模式 | T-10→T | 主力行为分类 |
| **D1_intensity** | 同上 | max(峰位移强度, 宽度变化强度) 0-4 | T-10→T | 信号置信度(展示用) |
| **cgs** | cyq_perf.weight_avg | (WAC_T / WAC_T-10 - 1)×100 | T-10→T | 成本移速 |
| **cgs_short** | 同上 | (WAC_T / WAC_T-3 - 1)×100 | T-3→T | 短线加速度 |
| **wr** | cyq_perf.winner_rate | API 返回 0-100 | T日 | 获利盘温度 |
| **wr_delta_3d** | 同上 | wr_T - wr_T-3 | T-3→T | wr 趋势(降级用) |
| **regime_5d** | 池均 daily.close | avg(close_T/close_T-5-1)×100 | T-5→T | Bear/Bull 分界 |
| **turnover_5d** | daily_basic | avg(5日换手率) | T-5→T | 流动性(增强用) |
| **os** | cyq_perf + daily | (close/WAC-1)×100 | T日 | 偏离均成本(增强用) |
| **d1_p_slope** | chip_momentum | peak[-1]/peak[0]-1 | T-10→T | 峰位斜率(持久化) |
| **d1_w_wide** | chip_momentum | width[-1]/width[0] | T-10→T | 宽度变化(持久化) |
| **d1_cgs_chip** | chip_momentum | wac[-1]/wac[0]-1 | T-10→T | cgs芯片版(持久化) |

### 2.2 D1 模式分类

#### 科技池

| 模式 | p_slope | w_wide | cgs | 其他 |
|:--|:--|:--|:--|:--|
| **drive_up** | >0.10 | >1.0x | — | |
| **accumulate** | >0.03 | <2.0x | >0 | |
| **distribute** | — | — | <-0.02 or w_wide>1.3 | 前半>0.03+后半<-0.02 |
| **wash** | — | <0.85x | abs<0.03 | |
| **swap** | abs<0.02 | >1.0x | — | |
| **none** | — | — | — | 以上皆否 |

#### 医疗池

| 模式 | p_slope | w_wide | cgs | 与科技池差异 |
|:--|:--|:--|:--|:--|
| drive_up | >0.08 | >1.3x | — | 峰位斜率更低(医疗拉升弱) |
| accumulate | >0.01 | <3.0x | >0 | 宽度上限更宽(医疗筹码分散) |
| distribute | — | — | 同科技 | |
| wash | — | <0.95x | abs<0.03 | 收缩幅度更小 |

> 阈值基于85天×215只全量数据网格搜索校准. 星级定义见 §3.5.1-3.5.8.

---

## 三、星级体系

### 3.1 基础评定

| 星 | 模式 | 市场 | cgs | acc (T+5) | 操作 |
|:--:|:--|:--:|:--:|:--:|:--|
| **5★** | drive_up | Bear | — | 58.8% | 买入 |
| **4★** | accumulate | Bear | >=10 | 55.5% | 建仓 |
| **4★** | accumulate | Bull | >=10 | 51.9% | 建仓 |
| **3★** | accumulate | Bear | — | 51.0% | 关注 |
| **3★** | drive_up | Bull | — | 48.8% | 关注 |
| **2★** | wash | Bear | — | 47.1% | 观察 |
| **2★** | accumulate | Bull | — | 51.0% | 观察 |
| **1★** | 其他 | — | — | 42.0% | 参考 |
| **0★** | 无pattern | — | — | — | 无信号 |

### 3.2 降级规则 (顺序执行, 仅Bear)

| # | 条件 | 效果 | n | 依据 |
|:--:|:--|:--|:--:|:--|
| 1 | cgs >= 40% | 5★→4★, 4★→3★ | 97 | acc 47% (< 基线) |
| 2 | wr_delta_3d < -50 (>=3★) | -1★ | 120 | acc 50% (< 基线) |

### 3.3 增强标注 (不改变星级)

| 标注 | 条件 | acc | 展示位置 |
|:--|:--|:--:|:--|
| 🆕新鲜5★ | 5★ + cgs∈[10,15) | 70.8% | 决策卡 |
| 🔥强确认 | 🆕新鲜5★ + 换手>5% | 73.1% | 决策卡子标注 |
| cgs加速 | cgs >= 10% | — | 关键因子: 成本动能行 |
| cgs升温 | cgs 8-10% | — | 关键因子: 成本动能行 |
| 成本支撑 | 4★ + os < -5% | ~64% | 决策卡(低风险) |
| 追高风险 | 5★ + os > 15% | ~51% | 决策卡(高风险) |

### 3.4 数据处理管道

```
Layer 0 (数据源)       Layer 1 (轨迹)         Layer 2 (模式)         Layer 3 (决策)
────────────────────────────────────────────────────────────────────────────
cyq_chips 11帧    →   peak/wac/width →   D1_pattern          →  stars 0-5★
cyq_perf               →   weight_avg (cgs)                                    →  fresh_5 🆕
pool avg 5d         →   regime_5d (Bear/Bull) →                       →  os_tag
                                                                                                     →  downgrade
```



### 3.5 医疗池 — 完整星级系统 (v2.7)

#### 3.5.1 基础评定

| ★ | 条件 (AND) | n | T+5 acc | T+5 avg | 盈亏比 | T+10 acc | 操作 |
|:--:|:--|--:|:--:|:--:|:--:|:--:|:--|
| **4★** | accumulate + Bear + wr∈[40,80) | 273 | 57.1% | +1.77% | 1.57 | 43.1% | 重点建仓 |
| **3★** | any pattern + Bear + wr_delta>0 | 1,151 | 48.1% | +0.55% | 1.64 | 37.4% | 建仓观察 |
| **2★** | any pattern + Bear + wr_delta≤0 | 1,788 | 44.4% | -0.05% | 1.34 | 37.0% | 观望等确认 |
| **1★** | any pattern + Bull | 2,419 | 33.5% | -1.40% | 0.98 | 29.5% | 不参与 |
| **0★** | none/swap/distribute | — | — | — | — | — | 无信号 |

> 全量T+5覆盖100% (5,631/5,637 eligible). 原校准n=202受51天选择偏差影响, 全量修正后acc从65.8%→57.1%. 单调性保持 ✅.

#### 3.5.2 依赖指标 (仅4个)

| 指标 | 数据源 | 公式 | 窗口 | 用于 | 阀值 |
|:--|:--|:--|:--|:--|:--|
| **D1_pattern** | cyq_chips 11帧 | classify_pattern() | T-10→T | 行为分类 | 见§3.5.3 |
| **regime_5d** | 医疗池独立池均 | avg(close_T/close_T-5-1)×100 | T-5→T | Bear/Bull | <0=Bear |
| **wr** | cyq_perf | API返回 0-100 | T日 | 4★温度过滤 | 40-80 (温区) |
| **wr_delta_3d** | cyq_perf | wr_T − wr_T-3 | T-3→T | 3★/2★动量区分 | >0 (回升) |

> cgs不参与: 医疗池77%记录cgs<0, 负相关(acc随cgs上升而下降). D1_intensity不参与: 无单调区分力. turnover_5d不参与: daily_basic未覆盖.

#### 3.5.3 D1_pattern 阈值 (医疗池专属, core.py line 187)

| 模式 | p_slope | w_wide | cgs | 与科技池差异 | 校准依据 |
|:--|:--:|:--:|:--|:--|:--|
| drive_up | >0.08 | >1.3x | — | p更低(医疗拉升弱) | 68.1% acc (n=69) |
| accumulate | >0.01 | <3.0x | >0 | w上限更高(筹码分散) | 67.6% acc (n=281) |
| wash | — | <0.95x | abs<0.03 | — | 网格搜索验证 |
| distribute | — | — | 同科技池 | — | — |

> 阈值通过85d全量+1,249条Bear+trajectory网格搜索校准. w_wide_acc v2.7: 2.0→3.0 (n+22, acc+0.8pp)

#### 3.5.4 降级规则: 无

wr∈[40,80)和wr_delta>0已在基础评定内嵌, 不需科技池的事后降级。cgs过热/wr冰点/wr_delta崩塌降级在医疗池中无统计支撑。

#### 3.5.5 增强标注: 无

科技池的标注依赖cgs(新鲜5★/强确认/cgs加速)和换手率(os_tag), 医疗池这两个指标不可靠。D1_5d已被全量回填但不参与——无增量信号, acc与D1_10d高度重叠。

#### 3.5.6 数据处理管道

```
Layer 0: 数据源              Layer 1: 轨迹              Layer 2: 模式               Layer 3: 决策
─────────────────────────────────────────────────────────────────────────────────────────
cyq_chips (11帧)        →   peak/wac/width/skew   →   D1_pattern (5模式)       →   stars 0-4★
cyq_perf                 →   weight_avg (cgs)      →   D1_intensity (0-4,仅展示)
daily                    →   winner_rate (wr)      →                            →   4★ wr过滤
pool avg 5d (独立池均)   →   regime_5d (Bear/Bull) →                            →   3★/2★ wr_delta动量
```

#### 3.5.7 数据基线

```
17,787条 / 86天 / 215只 (化学制药+生物制药) | 20260302~20260708
T+5验证: 5,631 (100%覆盖 eligible) | T+10验证: 4,995 | 轨迹: 4,473 非零
天数: 86d (120d-5d no regime-29d 春节+结构断裂) vs 科技池108d
D1_5d_pattern: 100%回填 (原始数据保留)
信号率: 27% (stars>0) | 覆盖: 86/86可交易日 (100%)
天数差距: 医疗池(86d) vs 科技池(108d) = -22d
  数据核实: raw_data.db 全122天 daily/chips/perf 完整覆盖 (零缺口)
  信号核实: Jan-Feb 29个交易日, 215只医疗股 pattern=none率>99%
  
  结论: 非数据缺失, 非结构性断裂, 是医疗行业基本面特征
  → 医疗股年初筹码高度稳定, 11帧轨迹无法形成可识别pattern
  → 86d是可产生有效信号的最大窗口
```

#### 3.5.8 使用边界

| 场景 | 行动 |
|:--|:--|
| 4★ 独立出现 | 重点建仓, T+5窗口, 不持超1周 (T+10 acc=43%不可靠) |
| 3★ 出现 | 建仓观察, wr回升确认, 等wr_delta转正后加仓 |
| 2★ 出现 | 观望, 不加仓, wr_delta尚未确认 |
| 1★ / 0★ | 不参与 (Bull全无效 + pattern缺失) |
| 与科技池同向 | 加仓确认 |
| 与科技池背离 | 以科技池为准, 医疗池减仓 |

---

## 四、报告体系

### 4.1 个股报告 (6卡片)

```
┌─ 决策总览 ── 星级 + 增强标注 + 模式 + 双周期
├─ 成本动能 ── cgs_tier (cgs加速/cgs升温)
├─ 关键因子 ── cgs/wr/os/换手率/三线/牛熊
├─ 回测参考 ── T+5/T+10 acc+avg+盈亏比
├─ 观盘重点 ── 仓位/🚩预警/止损止盈/风险
└─ 明日策略 ── 核心判断 + ABC三场景
```

止盈 = WAC × 星级系数 (5★:1.20, 4★:1.15) | 止损 = WAC

### 4.2 批量报告 (16列)

```
# | 代码 | 名称 | 行业 | 价格 | 模式 | 强度 | cgs% | cgs向 | wr% | wr3d
  | 换手5d% | T+5% | T+5收益 | T+10% | T+10收益 | 盈亏比 | 源 | 洞察
```

洞察列: 🆕新鲜5★ | 🔥强确认 | cgs加速 | cgs升温

> 医疗池报告不含cgs相关标注(cgs不参与). 批量报告列相同, 仅星级数值来源不同.

### 4.3 CLI

```bash
# 每日全量
python run_daily.py                     # 科技池 (默认)
python run_daily.py --pool medical      # 医疗池
python run_daily.py --pool all          # 全部

# 个股
python -c "from report import format_full_report; from core import analyze_one; r=analyze_one('CODE'); print(format_full_report(r))"

# 批量报告
python gen_batch_report.py [YYYYMMDD]

# 图形
python price_trend_chart.py CODE 10
```

---

## 五、数据库

### 5.1 数据库清单

| DB | 用途 |
|:--|:--|
| `data/tech.db` | 科技池主库 (predictions ~9,600行) |
| `data/medical.db` | 医疗池主库 (predictions 17,787行/86天) |
| `data/raw_data.db` | Tushare 缓存 (daily/chips/perf/cal/turnover) |

### 5.2 predictions 核心字段

| 分组 | 字段 | 说明 |
|:--|:--|:--|
| **主键** | run_id, ts_code, T_day | 唯一标识 |
| **模式** | D1_pattern, D1_intensity | 主力操盘模式(5种) |
| **动能** | cgs, cgs_short, wr, wr_delta_3d, os | 核心动能指标 |
| **星级** | stars | 0-5★ |
| **增强** | fresh_5, cgs_tier, boost_tag, os_tag | 增强标注 |
| **轨迹** | d1_p_slope, d1_w_wide, d1_cgs_chip | 轨迹维度(持久化) |
| **市场** | regime_5d, turnover_5d | 池均+流动性 |
| **回测** | correct5, chg5, correct10, chg10 | T+5/T+10 验证 |
| **医疗池专属** | D1_5d_pattern, D1_5d | 5日短线模式(原始数据保留) |

---

## 六、架构

### 6.1 核心模块

| 模块 | 职责 |
|:--|:--|
| `core.py` | 策略引擎: analyze() → stars/pattern/cgs/cgs_tier/fresh_5 |
| `chip_momentum.py` | 筹码轨迹: classify_pattern() + calc_intensity() |
| `report.py` | 个股报告: format_full_report() → 6卡片 |
| `gen_batch_report.py` | 批量报告: 全池 → 16列 Markdown |
| `market_momentum.py` | 市场环境: → regime_5d |
| `intraday.py` | 盘中分析: T-1 筹码 + 实时价 |
| `price_trend_chart.py` | 图形: 3面板趋势图 |
| `run_daily.py` | 统一入口 |
| `configs/` | 池配置 (tech.py/medical.py) |
| `flywheel/verify.py` | 回测: → correct5/chg5 |

### 6.2 数据流

```
Tushare API → raw_data.db
     ├→ market_momentum.py → regime_5d
     ├→ core.py:analyze()
     │     ├→ chip_momentum.py → D1_pattern + D1_intensity
     │     └→ stars + cgs + cgs_tier + fresh_5
     ├→ report.py / gen_batch_report.py → 报告
     └→ verify.py → 回测更新
```

---

## 七、设计原则

1. **星级为唯一决策信号** — cgs_tier/fresh_5/os_tag 仅为辅助标注，不独立驱动决策
2. **cgs 为动能核心** — 10日趋势 + 过热降级(cgs>=40%)
3. **换手率为增强维度** — 仅 🆕新鲜5★+高换 触发强确认
4. **双周期交叉验证** — D1_10d + D1_5d 一致时更强
5. **每次输出带 engine_version + data_date**

---

## 八、变更历史

| 版本 | 日期 | 变更 |
|:--|:--|:--|
| v2.7 | 2026-07-09 | 医疗池全量重建(85d/17.7k); 原子网格搜索(1,249条); wr_delta>0区分3★/2★; w_wide_acc→3.0; 4级单调(65.8→59.1→53.9→28.7); cache-first零API; D1_5d 100%; PRD §3.5.1-3.5.8完整定义 |
| v2.6 | 2026-07-08 | 多池架构(configs/+run_daily); tier全部移除; 早信并入cgs_tier; 过热降级去掉w_wide; ZHULI→STRONG(fresh_5高换热强确认); 新鲜5★标注; os增强(成本支撑/追高风险); DB重命名(tech.db); LEGACY/归档 |
| v2.5 | 2026-07-06 | 星级简化: pattern+regime+cgs; 医疗池独立阈值; D1轨迹维度持久化; Bull条件补全; peak top-3质心 |
| v2.4 | 2026-07-03 | cgs过热降级; 止盈WAC制; 核心原则定稿; 数据字典 |
| v2.3 | 2026-07-03 | 早信v2.2(A/B/C); tier冷/中/热; 换手率维度 (已废弃) |
| v2.0 | 2026-06 | ★★★★★ 星级系统; 回测飞轮闭环 |

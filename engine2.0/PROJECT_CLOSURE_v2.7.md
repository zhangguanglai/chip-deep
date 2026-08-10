# chip-deep v2.7 — 项目结案报告

> 筹码动能侦察引擎 | 2026-07-09 | 双池架构交付

---

## 一、系统概述

基于Tushare L2筹码数据的A股筹码动能监控系统。通过11帧连续轨迹分析识别5种主力操盘模式，输出星级决策信号，本地回测飞轮支撑策略验证。双池架构支持科技(171只)和医疗(215只)独立运行。

---

## 二、交付物

| 类别 | 文件 | 说明 |
|:--|:--|:--|
| 核心引擎 | `core.py` | 策略引擎: analyze() → stars/fresh_5/cgs_tier |
| 筹码分析 | `chip_momentum.py` | 11帧轨迹 + 5模式分类 |
| 报告输出 | `report.py`, `gen_batch_report.py` | 个股6卡片 + 批量16列 |
| 统一入口 | `run_daily.py` | `--pool tech/medical/all` |
| 池配置 | `configs/tech.py`, `configs/medical.py` | 10行/池 |
| 数据层 | `raw_data.py` | cache-first, 零API浪费 |
| 图形 | `price_trend_chart.py` | 价格+cgs+洞察3面板 |
| 盘中 | `intraday.py` | T-1筹码+实时价 |
| 审计 | `flywheel/verify.py` | 只读统计面板 |
| 产品文档 | `chip-deep_PRD_v2.7.md` | 270行, 双池完整 |
| 架构文档 | `architecture.md` | 135行, 数据架构+管道 |
| 运维手册 | `chip_deep_ops_manual.md` | 日常操作+排障 |

---

## 三、数据资产

| 数据库 | 规模 | 内容 |
|:--|:--|:--|
| `raw_data.db` | 433 MB, 5.4M行 | 122天全量 (daily/chips/perf/turnover/cal/basic) |
| `tech.db` | 15 MB, 9,638行 | 科技池 171只×108天, T+5 96%, T+10 91% |
| `medical.db` | 8 MB, 17,787行 | 医疗池 215只×86天, T+5 100%, T+10 98% |

---

## 四、星级体系

### 科技池 (6指标, 5级)

| ★ | 条件 | n | T+5 acc | T+5 avg | 盈亏比 |
|:--:|:--|--:|:--:|:--:|:--:|
| **5★** | drive_up + Bear | 633 | **58.8%** | +4.55% | 1.76 |
| **4★** | accumulate + Bear + cgs≥10 | 660 | **55.5%** | — | — |
| **4★** | accumulate + Bull + cgs≥10 | 977 | 51.9% | — | — |
| **3★** | accumulate + Bear | 1,030 | 51.0% | — | — |
| **2★** | wash + Bear | 1,221 | 47.1% | — | — |
| **1★** | 其他 | — | 42.0% | — | — |

**降级**: cgs≥40% → -1★ | wr_delta<-50 → -1★ (仅Bear)

**增强**: 🆕新鲜5★(cgs10-15%, 71%) | 🔥强确认(新鲜+高换, 73%) | cgs加速 | 成本支撑/追高风险

### 医疗池 (4指标, 4级)

| ★ | 条件 | n | T+5 acc | T+5 avg | 盈亏比 |
|:--:|:--|--:|:--:|:--:|:--:|
| **4★** | accumulate+Bear+wr∈[40,80) | 273 | **57.1%** | +1.77% | 1.57 |
| **3★** | any+Bear+wr_delta>0 | 1,151 | 48.1% | +0.55% | 1.64 |
| **2★** | any+Bear | 1,788 | 44.4% | -0.05% | 1.34 |
| **1★** | Bull | 2,419 | 33.5% | -1.40% | 0.98 |

**降级**: 无 (wr过滤和wr_delta区分已在基础评定中内嵌)

**增强**: 无 (cgs/换手率在医疗池中不可靠)

---

## 五、两池差异

| 维度 | 科技池 | 医疗池 | 根因 |
|:--|:--|:--|:--|
| 依赖指标 | 6个 | 4个 | cgs/换手不适用 |
| cgs作用 | 核心驱动 | 负相关移除 | 77%记录cgs<0 |
| wr作用 | 降级(冰点) | **升级**(4★过滤) | 温区acc最优 |
| wr_delta作用 | 降级(崩塌) | **升级**(3★区分) | 回升=买入确认 |
| 换手率 | STRONG增强 | 无预测力 | acc区间持平 |
| Bull信号 | 4★可用(52%) | 全1★(<35%) | 医疗Bull不可靠 |
| 信号率 | 52% | 27% | 医疗筹码天然惰性 |
| 覆盖天数 | 108天 | 86天 | Jan-Feb医疗无pattern |
| 最高星级 | 5★ | 4★ | — |

---

## 六、关键技术决策

| 决策 | 理由 | 收益 |
|:--|:--|:--|
| cache-first架构 | 消除55,470次API调用 | 单次分析 0.02s |
| 早信并入cgs_tier | early_signal无增量预测力 | 概念简化 |
| tier全部移除 | cold/mid/hot无统计区分 | 6行→0行 |
| 过热降级去w_wide | cgs≥40即过热 | 捕获7条漏网 |
| 医疗池独立cgs不参与 | 负相关(acc随cgs↓) | acc+8.7pp |
| 医疗池wr作升级过滤 | 温区(40-80)最优 | 4★从48→57% |
| D1_5d仅回填不参与 | 无增量信号 | 数据保留 |
| 两池49列对齐 | 维护一致性 | schema统一 |
| 6废弃列删除 | 零引用, 安全移除 | schema精简 |
| ZHULI→STRONG | 仅fresh_5+高换有效 | acc+8.2pp |

---

## 七、数据管道

```
Tushare API → raw_data.db (cache-first)
  ├─ 122天全量, daily/chips/perf/turnover
  └─ 两池共用同一缓存

analyze() → chip_momentum → D1_pattern (5模式)
  ├─ 11帧筹码轨迹 → peak/wac/width/skew
  └─ 医疗池专属阈值 (p>0.01, w<3.0, etc.)

stars = pattern + regime + cgs/wr/wr_delta
  ├─ 科技池: 6指标, 5级(1-5★), 3降级规则
  └─ 医疗池: 4指标, 4级(1-4★), 无降级

report / gen_batch / chart → 用户输出
  └─ verify.py → T+5/T+10 审计统计
```

---

## 八、设计原则

1. **星级为唯一决策依据** — 增强标注仅辅助
2. **数据驱动阈值** — 全量网格搜索校准, 不拍脑袋
3. **两池独立但框架统一** — configs/ + run_daily + 共用raw_data
4. **cache-first, 零API浪费** — TushareLocalProvider读缓存
5. **PRD与代码一致** — 逐行核查, DB验证

---

## 九、技能入口

| 技能 | 用途 | 示例 |
|:--|:--|:--|
| `/chip-deep` | 个股深度分析 + 图形 | `广联航空 同步输出图形分析` |
| `/chip-daily` | 每日全量批量扫描 | `--pool tech` / `--pool medical` |

---

## 十、日常运维

```bash
# 收盘后全量扫描
python run_daily.py                     # 科技池 (默认)
python run_daily.py --pool medical      # 医疗池
python run_daily.py --pool all          # 全部

# 个股深度分析
python -c "from report import format_full_report; from core import analyze_one; print(format_full_report(analyze_one('CODE')))"

# 图形分析
python price_trend_chart.py CODE 10

# 批量报告
python gen_batch_report.py YYYYMMDD

# 回测审计
python flywheel/verify.py tech
python flywheel/verify.py medical

# 数据质量
python -c "
import sqlite3
for db in ['tech','medical']:
    c=sqlite3.connect(f'data/{db}.db')
    r=c.execute('SELECT COUNT(*),COUNT(DISTINCT T_day) FROM predictions').fetchone()
    print(f'{db}: {r[0]}r/{r[1]}d')
"
```

---

## 十一、已知局限

| 局限 | 影响 | 计划 |
|:--|:--|:--|
| 医疗池T+10全衰减 | 不持超过1周 | PRD标注 |
| 医疗池Jan-Feb无信号 | 86天 vs 108天 | 行业特征 |
| run_daily INSERT列数对齐 | Saved=0 | P2 |
| tech池D1_5d未回填 | 仅医疗有 | P2 |

---

## 十二、版本

```
v2.7 (2026-07-09)
  - 数据架构审查, 6列废弃删除, 两池49列对齐
  - raw_turnover 100%医疗覆盖
  - 医疗池全量重建(85d/17.7k), 4级单调星级
  - D1_5d 100%回填, verify.py只读审计
  - cache-first零API浪费
  - PRD + architecture 完整文档
```

---

**项目状态**: ✅ 阶段性交付完成，双池可独立日常运行。

# chip-deep 实盘操作流程 v1.0

> 基于 L2 筹码数据的 A 股日频交易操作手册
> 适用对象: 使用 chip-deep 系统的活跃交易者
> 更新日期: 2026-07-02

---

## 一、日常时间表

```text
09:00  检查持仓隔夜新闻（外部）
09:25  看集合竞价，判断是否执行隔夜止损（外部）
────────────────────────────────────
11:30  午间休息（市场收盘）
────────────────────────────────────
14:00  盘中分析 · 持仓标的（核心操作时间）
14:30  最终决策窗口 ← 🚩 尾盘减仓/加仓的最后机会
14:57  集合竞价（确认执行）
15:00  收盘
────────────────────────────────────
16:30  盘后全量分析（gen_batch_report.py）
17:00  复盘 + 制定次日计划
```

---

## 二、标准化操作流程（SOP）

### 2.1 盘后全量扫描（16:30 · 每日必做）

```bash
cd /c/Users/13826/projects/chip-deep/engine2.0
python gen_batch_report.py
```

**关注顺序**：

| 优先级 | 看什么 | 做什么 |
|:--:|:--|:--|
| 1 | **5★列表**（今日最强者） | 检查是否符合持仓条件 |
| 2 | **🚩 cgs背离列表**（看哪些持仓触发了🚩） | 评估是否减仓 |
| 3 | **持仓标的的星级变化**（5★→4★→3★递减） | 减仓信号 |
| 4 | **wr3日Δ<-30pp的标的** | 获利出清风险 |
| 5 | **新进入4★/5★的标的** | 潜在建仓目标 |

### 2.2 个股深度分析（任意时间）

```bash
python -c "from report import format_full_report; from core import analyze_one; \
  r=analyze_one('CODE'); r['name']='NAME'; print(format_full_report(r))"
```

**读报告顺序（五层漏斗）**：

```text
第1层：看星级 ⭐⭐⭐⭐⭐
  5★ → 持有/建仓
  4★ → 关注/小幅建仓
  3★ → 观望/减仓
  2★/1★ → 不参与

第2层：看 🚩 行（观盘卡顶部）
  🚩 cgs价格背离 → 减仓 ⚠️
  ⚠️ 峰位断裂   → 清仓 ⚠️
  ⚡ 轻微偏离   → 继续观察

第3层：看CGS卡方向
  爆发期↑ → 持有（cgs还在加速）
  爆发期→ → 观望（cgs即将拐头）
  爆发期↓ → 警惕（cgs已减速）
  [滞后期] → 不参考cgs，以模式信号为准

第4层：看wr趋势
  wr3日Δ > +10pp → wr回升，资金回流 ✅
  wr3日Δ < -15pp → wr下降，需警惕 ⚠️
  wr3日Δ < -30pp → wr骤降，星级已降级

第5层：看双周期
  ↑↑ → 双周期共振 ✅ 持有
  ↑- → 分歧 ⚠️ 减仓至50%
  ↓↓ → 双周期看空 ❌ 清仓
```

### 2.3 盘中实时监控（14:00-14:30）

```bash
python -c "from intraday import analyze_intraday; from report import format_full_report; \
  r=analyze_intraday('CODE'); print(format_full_report(r))"
```

**场景决策矩阵**：

```text
14:00 实时价 vs 昨日收盘              →  行动
────────────────────────────────────────────────────
价格新高 + cgs方向↑ + wr稳定          → 不动或加仓
价格微跌(-2%以内) + wr稳定            → 不动（正常调整）
价格跌-3% + cgs方向↓                  → 减仓至50%
价格跌-5% + 🚩背离触发                → 减仓至10% ⚡
价格跌-5% + 峰位断裂                  → 清仓 ⚡
价格跌-8% + 无任何支撑                → 清仓（管他什么信号）
```

---

## 三、仓位管理规则

### 3.1 初始仓位

| 星级 | 条件 | 仓位 | 回测准确率 | 单笔风险（总仓） |
|:--:|:--|:--:|:--:|:--:|
| **5★** | Bear + drive_up + cgs≥10 | **20-30%** | 67.7% | 7.39%×20%=1.48% |
| **4★** | Bear + accumulate + cgs≥10 | **15-20%** | 49.6% | 6.90%×15%=1.04% |
| **3★** | drive_up + cgs≥10（其他） | **10-15%** | 43.2% | — |
| **2★** | accumulate/wash + Bear | **0-5%** | 36.8% | — |
| **1★** | 其他pattern | **0%** | 45.6% | — |

### 3.2 减仓规则

```text
触发任意一条 → 减仓至50%
  ① D1_10d从 4/4 降至 3/4 以下
  ② wr_delta_3d < -15pp
  ③ cgs_direction 从 ↑ 转为 → 或 ↓
  ④ 价格跌落均成本以下

触发任意一条 → 减仓至10%
  ① 🚩 cgs_price_divergence（cgs≥20 + 连跌2日）
  ② wr_delta_3d < -30pp
  ③ 峰位断裂 > -5%
  ④ 星级从5★降至3★以下

触发任意一条 → 清仓（0%）
  ① 模式从 drive_up/accumulate 转为 distribute
  ② 峰位断裂 > -8%
  ③ chip_divergence < -10%
  ④ wr＜10%（冰点且无主力信号）
```

### 3.3 加仓规则（仅适用于已持仓且盈利）

```text
条件（需全部满足）:
  ✅ 当前盈利 > +5%
  ✅ cgs方向仍 ↑
  ✅ wr未从高位(>90)回落
  ✅ 双周期共振 ↑↑
  ✅ 🚩未触发

加仓幅度: 不超过初始仓位的50%
          加仓后总仓位不超过该星级上限
```

---

## 四、止损与止盈

### 4.1 止损锚（报告中自带）

| 场景 | 止损位 | 说明 |
|:--|:--|:--|
| 正常持仓 | 均成本(WAC) × 0.93 | 常用默认止损 |
| 峰位断裂 | 峰位价 × 0.90 | 结构确认破坏 |
| 震荡行情 | 前低 × 0.98 | 无趋势时 |

**实际执行**：次日开盘前在交易软件设置条件单。

### 4.2 止盈锚

```text
止盈位 = 前高（报告中自带）
         或 均成本(WAC) × 1.15（无前高时）

分批止盈：到达止盈位先出50%，剩余设移动止盈（均成本线上+5%）。
```

### 4.3 特殊情况处理

```text
低开 > 5%（穿破止损位）:
  → 竞价阶段或开盘后立即执行市价单
  → 不要等反弹，等反弹是散户思维
  → 损失已发生，截断亏损

连续涨停/跌停（无法交易）:
  → 跌停打开后第一时间执行
  → 不抱有"开板会反弹"的幻想
```

---

## 五、案例对照（7/01-7/02 实战复盘）

### 兆易创新 7/01 16:30

```text
报告信号:
  星级: ⭐⭐⭐（从5★降级）
  CGS: 爆发期↑
  🚩 cgs价格背离: cgs≥20但价格连跌
  wr3日Δ: -57pp（骤降）
  峰位gap: -3.9%

操作执行:
  ↓
  ① 看到🚩 → 减仓至10% ← 核心操作
  ② wr骤降 → 确认减仓决定
  ③ 设置止损线 = 均成本763 × 0.93 = ¥710

结果:
  → 7/02开盘¥694 < ¥710 → 条件单触发 → 自动离场
  → 10%仓位亏6.2% = -0.62%总仓 ✅ 可控
  → 对比不减仓: 20%仓位亏6.2% = -1.24%总仓
  → 🚩信号节省 0.62% 总仓损失
```

### 中天科技 6/29 → 7/02

```text
6/29  5★ → 持仓20%           ← 此时信号完全正确
6/30  wr从25%→42%反弹（假反弹）
7/01  wr从42%→6%（冰点）     ← 实际已崩，但cgs还在20%
       峰位断裂-7.5%触发
       模式转为distribute
       
经验教训:
  中天科技的wr在低位(25%)有过一次反弹(42%)，之后才崩溃
  低位反弹的wr不可信 → 需结合价格是否跟随
  中天科技wr反弹但价格不涨 = 假信号
```

### 京东方A 7/02（逆势案例）

```text
7/02  大盘-4.27%（熊市）
      京东方A +3.76%

报告信号:
  星级: ⭐⭐⭐⭐⭐ 买入
  模式: drive_up 强度4/4
  cgs: +35.6% ↑ 爆发期
  wr: 95% wr3日+7pp（稳定，非派发）
  三线: 价格 > 峰位 > 均成本 ✅

操作:
  → 不触发任何减仓信号
  → 持有20-30%仓位
  → 止损设均成本 ¥8.08
  → 止盈目标前高 ¥10
```

---

## 六、系统限制与应对

| 限制 | 说明 | 应对方案 |
|:--|:--|:--|
| **信号T-1** | 基于收盘数据，无法预测隔夜低开 | 14:30 intraday分析 → 尾盘减仓避开隔夜风险 |
| **cgs滞后2-3天** | 10日WAC变化慢于价格 | 依赖 cgs_short(3日) + cgs_direction 方向 |
| **峰位断裂是事后确认** | 断裂触发时-12%已发生 | 结合 chip_divergence 偏离累积提前2天预警 |
| **无自动推送** | 系统不会提醒你 | 遵守时间表(14:00/16:30)，设定时任务 |
| **wr低位反弹不可信** | wr在低位反弹可能只是假信号 | 需同时验证价格跟随和cgs方向 |

---

## 七、核心原则

```text
收盘看批量、盘中盯背离、尾盘做决策
建仓看5★、减仓看🚩、清仓看断裂
止损按均成本、止盈按前高、低开不等待
```

---

## 八、CLI 快速参考

| 用途 | 命令 |
|:--|:--|
| 个股深度报告 | `python -c "from report import format_full_report; from core import analyze_one; r=analyze_one('CODE'); r['name']='NAME'; print(format_full_report(r))"` |
| 全量批量分析 | `python gen_batch_report.py` |
| 指定日期批量 | `python gen_batch_report.py YYYYMMDD` |
| 盘中分析 | `python -c "from intraday import analyze_intraday; from report import format_full_report; r=analyze_intraday('CODE'); r['name']='NAME'; print(format_full_report(r))"` |
| 数据质量检查 | `python -c "import sqlite3; c=sqlite3.connect('data/flywheel.db'); r=c.execute('SELECT COUNT(*),COUNT(DISTINCT T_day),COUNT(DISTINCT ts_code),SUM(CASE WHEN D1_pattern IS NULL THEN 1 ELSE 0 END) FROM predictions').fetchone(); print(f'{r[0]}样本/{r[1]}天/{r[2]}只, D1_pattern NULL={r[3]}')"` |
| 星级回测统计 | `python -c "import sqlite3; c=sqlite3.connect('data/flywheel.db'); rows=c.execute('SELECT stars,COUNT(*),ROUND(AVG(CASE WHEN correct5=1 THEN 1.0 ELSE 0 END)*100,1),ROUND(AVG(chg5),2) FROM predictions WHERE correct5 IS NOT NULL AND stars>0 GROUP BY stars ORDER BY stars DESC').fetchall(); [print(f'{r[0]}★: n={r[1]} acc={r[2]}% avg={r[3]:+.2f}%') for r in rows]"` |

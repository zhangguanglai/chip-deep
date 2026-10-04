# 医药医疗股票池扩展 — 实施计划

> **For agentic workers:** implement this plan task-by-task.

**Goal:** 在不影响现有科技池的前提下，完成医药医疗股票池的填充、校准、统一入口创建。

**Architecture:** 独立 medical.db + pools/ 模块 + run_all.py wrapper。科技池零变更。

---

## File Map

| File | Status | Purpose |
|:--|:--|:--|
| core.py | Done | _cgs_strong param added |
| config.toml | Done | [pools.medical] 50 stocks |
| pools/config_medical.py | Done | Config loader |
| pools/medical_momentum.py | Done | Independent regime calc |
| pools/run_medical.py | Done | Daily scan + DB write |
| run_all.py | Task 2 | Wrapper dual-pool scan |

---

### Task 1: 填充医药池历史数据

- [ ] **Step 1: 运行医药池扫描**
  Medical pool scan: 20260626
Pool regime: bear -1.33%
Stocks: 50
  [20/50] ok=20 err=0
Done: 25 new 0 skip 25 err in 55s
Stars:
  ¡ï¡ï¡ï¡ï: 2
  ¡ï¡ï¡ï: 1
  ¡ï¡ï: 1
  ¡ï: 1
  -: 20
Coverage: 25/50
  预期：输出覆盖50只，写入 medical.db

- [ ] **Step 2: 验证数据**
  (25, 1, 25)

---

### Task 2: 创建 run_all.py

- [ ] **Step 1: 创建 run_all.py**



- [ ] **Step 2: 测试**
  

---

### Task 3: cgs 阈值分析

- [ ] **Step 1: 分析 cgs 分布** — SQL 查询各区间样本数
- [ ] **Step 2: 确定最优 cgs_strong** — 基于准确率选择
- [ ] **Step 3: 更新 pools/config_medical.py**

---

### Task 4: regime_base 分析

- [ ] **Step 1: 按 regime 区间分析准确率** — 找出转折点
- [ ] **Step 2: 更新 pools/config_medical.py** 中的 REGIME_BASE

---

### Task 5: 全量验证

- [ ] **Step 1: 运行 verify** — 获取医药池星级准确率
- [ ] **Step 2: 对比科技池** — 记录差异

---

### Task 6: 整合测试

- [ ] **Step 1: 科技池不受影响**: analyze_one('600522.SH') stars=4
- [ ] **Step 2: 双池可同时运行**: python run_all.py

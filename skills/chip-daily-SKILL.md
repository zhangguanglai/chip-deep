---
name: chip-daily
description: 一键执行 chip-deep 每日全量筹码批量扫描（科技/医疗池），含星级报告、T+10/T+5 验证、信号密度控制、系统风险日熔断。自动下载缺失数据 + 回填缺口交易日。
---

# chip-daily — 每日筹码动能批量扫描 (v2.8)

> **入口:** `python run_daily.py --pool tech/medical/all`
> **DB:** `data/tech.db` (科技池 138天) / `data/medical.db` (医疗池)
> **窗口:** T+10 为主持仓窗口 (全星级EV优于T+5, 回填数据验证)
> **自动:** 检测最新日期 + 下载缺失数据 + 批量分析 + 缺口回填

## 运行

```bash
cd C:\Users\13826\projects\chip-deep\engine2.0

# 一键分析 (自动检测日期+下载+分析+入库)
python run_daily.py                   # 科技池 171只
python run_daily.py --pool medical    # 医疗池 215只
python run_daily.py --pool all        # 全部

# 批量报告 (DB实时查询, T+10基准)
python gen_batch_report.py 20260810

# 缺口回填 (每次复盘前执行, 自动补齐缺失交易日)
python backfill_tech_gaps.py

# 审计面板
python flywheel/verify.py tech
python flywheel/verify.py medical
```

## 流程

```
run_daily.py --pool tech
  ├─ auto_detect_today() → 最新交易日 (raw_cal, 日历门控+API下载+回退)
  ├─ raw_daily 不足? → download_today.py (daily + perf + turnover)
  ├─ analyze() × 171 只 (cache-first, 单次0.02s)
  ├─ 入库 tech.db (动态INSERT, 36列)
  └─ gen_batch_report → ★★★★★ 星级排名 + 预警

backfill_tech_gaps.py (数据完整性保障)
  ├─ 检测 raw_daily 完整交易日 vs tech.db 已有日期
  ├─ 自动补齐缺失日 (模拟run_daily全池分析)
  └─ 边界处理: 跳过无T-10历史的数据窗口起点
```

## 科技池星级 (v2.8 T+10)

| ★ | n | acc | EV/笔 | 盈亏比 | Kelly | 操作 |
|:--:|--:|:--:|:--:|:--:|:--:|:--|
| 5★ | 617 | 59.0% | +7.06% | 1.86 | +36% | ✅ 正常仓 |
| 4★ | 1,615 | 54.6% | +3.88% | 1.44 | +26% | ✅ 轻仓 |
| 3★ | 2,396 | 50.0% | +3.21% | 1.61 | +19% | ⚠️ 观察 |
| 2★ | 3,031 | 49.5% | +2.57% | 1.56 | +18% | ⚠️ 观察 |
| 1★ | 1,746 | 42.9% | +0.45% | 1.45 | +3% | ❌ 不参与 |

> 数据源: 138天/10742条 回填后全量 (20260112~20260810)
> T+10 全星级 EV 均优于 T+5 (5★: +7.06% vs +4.49%; 4★: +3.88% vs +1.12%)

## 医疗池星级 (v2.8 T+5, 医疗池T+10衰减)

| ★ | n | acc | EV/笔 | 操作 |
|:--:|--:|:--:|:--:|:--|
| 4★ | 273 | 57.1% | +1.77% | ✅ 轻仓 |
| 3★ | 1,151 | 48.1% | +0.55% | ⚠️ 观察 |
| 2★ | 1,788 | 44.4% | -0.05% | ❌ 不参与 |
| 1★ | 2,419 | 33.5% | -1.40% | ❌ 不参与 |

> 医疗池T+10衰减, 不持超1周 (与科技池不同)

## v2.8 增强功能

### 1. 信号密度控制 (高密度日)
- 触发: 同星级 ≥15只 (如5★泛滥日)
- 处理: 精选 top-8 (按cgs_short降序), 报告标记 `🛑高密度日`
- 意义: 全池同涨日信号泛滥(5/19达34只5★), 精选防止噪音

### 2. 系统风险日熔断
- 触发: regime_5d < -2%
- 处理: 5★降级为4★ + 报告标记 `🛑系统风险日`
- 依据: 崩盘段4★信号胜率仅15% (7/07-7/14回填数据), 正常Bear 77%

### 3. 预警信号 (可操作化)
| 预警 | 含义 | 操作 |
|:--|:--|:--|
| 🚩峰位断裂 | 峰位较10日前跌>8% | → 减仓 |
| 💀筹码偏离 | chip_divergence<-3% | → 勿追 |
| 🔄wr急升 | wr 3日+>50pp | → 观察 |
| ⚠️cgs见顶 | cgs≥30%+cgs_short<0 | → 紧止损 |

### 4. 换手率三指标 (v2.8补齐)
- `turnover_today`: 当日换手率
- `turnover_5d`: 5日均换手
- `turnover_chg`: 5日均 vs 20日均变化率
- 用于🔥强确认(fresh_5+高换手)等增强

## 池配置

| 池 | 配置 | 标的 | regime | 窗口 |
|:--|:--|:--:|:--|:--|
| tech | `configs/tech.py` | 171 | `market_momentum` (通用) | T+10 |
| medical | `configs/medical.py` | 215 | `medical_momentum` (独立) | T+5 |

## 星级条件速查 (科技池)

| ★ | Bear条件 | Bull条件 |
|:--:|:--|:--|
| 5★ | drive_up (regime≥-2%) | — (Bull无5★) |
| 4★ | accumulate + cgs≥10 | accumulate + cgs≥10 |
| 3★ | accumulate | drive_up |
| 2★ | wash | accumulate |
| 1★ | 其他 | 其他 |

**降级 (仅Bear):** cgs≥40%→-1★ | wr_delta≤-50→-1★ | regime<-2%→5★降4★

**增强标注:** 🆕新鲜5★(cgs 10-15%, acc~71%) | 🔥强确认(🆕+换手>5%, acc~73%) | cgs加速(cgs≥10)

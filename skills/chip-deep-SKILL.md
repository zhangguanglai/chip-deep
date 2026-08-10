---
name: chip-deep
description: 面向活跃交易者的A股筹码动能监控工具。基于Tushare L2筹码数据，通过11帧连续轨迹分析识别5种主力操盘模式，输出★★★★★星级决策信号，支持科技/医疗双池。T+10主窗口，含系统风险日熔断。
---

# chip-deep — 筹码动能侦察 (v2.8)

> **引擎:** `core.py` + `chip_momentum.py` + `report.py`
> **入口:** `python run_daily.py --pool tech/medical`
> **DB:** `data/tech.db` (138天) / `data/medical.db`
> **自动检测日期:** `raw_data.db` 缓存, API下载+回退
> **主窗口:** T+10 (全星级EV优于T+5)

---

## 核心变化 (v2.8)

1. **T+10 主窗口** — 全星级EV: 5★+7.06%, 4★+3.88% (vs T+5的+4.49%/+1.12%)
2. **系统风险日熔断** — regime<-2% → 5★降4★ (崩盘段4★胜率仅15%)
3. **信号密度控制** — 高密度日(≥15只)自动精选top-8
4. **数据完整性** — `backfill_tech_gaps.py` 自动补齐缺口交易日
5. **换手率三指标** — turnover_today/5d/chg 补齐生效
6. **回测卡修复** — `_get_bt` 改查 predictions 表, 回测数据真实呈现

---

## 科技池星级 (v2.8 T+10)

| ★ | 条件 | n | T+10 acc | EV/笔 | 操作 |
|:--:|:--|--:|:--:|:--:|:--|
| **5★** | drive_up + Bear (regime≥-2%) | 617 | **59.0%** | +7.06% | 买入·持有2周 |
| **4★** | accumulate + cgs≥10 | 1,615 | 54.6% | +3.88% | 建仓·持有2周 |
| **3★** | accumulate+Bear / drive_up+Bull | 2,396 | 50.0% | +3.21% | 观察 |
| **2★** | wash+Bear / accumulate+Bull | 3,031 | 49.5% | +2.57% | 观察 |
| **1★** | 其他 | 1,746 | 42.9% | +0.45% | 不参与 |

**降级 (仅Bear):**
- regime<-2% → 5★降4★ (系统风险日熔断)
- cgs≥40% → -1★ (过热)
- wr_delta≤-50 → -1★ (崩塌)

**增强标注:**
| 🆕新鲜5★ | 5★+cgs∈[10,15) | acc≈71% | 决策卡 |
| 🔥强确认 | 🆕+换手>5% | acc≈73% | 决策卡 |
| cgs加速 | cgs≥10 | — | 关键因子 |

---

## 医疗池星级 (v2.8 T+5)

| ★ | 条件 | n | acc | EV/笔 | 操作 |
|:--:|:--|--:|:--:|:--:|:--|
| **4★** | accumulate+Bear+wr∈[40,80) | 273 | **57.1%** | +1.77% | 重点建仓 |
| **3★** | any+Bear+wr_delta>0 | 1,151 | 48.1% | +0.55% | 建仓观察 |
| **2★** | any+Bear | 1,788 | 44.4% | -0.05% | 观望 |
| **1★** | Bull | 2,419 | 33.5% | -1.40% | 不参与 |

> 医疗池T+10衰减, 不持超1周 | 无降级/增强 (wr过滤内嵌)

---

## 个股报告 (6卡片)

```
┌─ 决策总览 ── 星级 + 增强标注 + 模式 + 双周期 + 风险日🛑
├─ 成本动能 ── cgs_tier (cgs加速/cgs升温)
├─ 关键因子 ── cgs/wr/os/换手率三指标/三线/牛熊
├─ 回测参考 ── T+10优先 (acc+EV+盈亏比+Kelly)
├─ 观盘重点 ── 仓位/🚩预警/止损止盈/风险
└─ 明日策略 ── 核心判断 + ABC三场景
```

**预警 (可操作化):** 🚩峰位断裂→减仓 | 💀筹码偏离→勿追 | 🔄wr急升→观察 | ⚠️cgs见顶→紧止损 | 🛑系统风险日→降级

---

## CLI

```bash
# 个股分析 + 图形
python -c "from report import format_full_report; from core import analyze_one; print(format_full_report(analyze_one('CODE')))"
python price_trend_chart.py CODE 10

# 批量扫描
python run_daily.py                   # 科技池 (自动检测日期)
python run_daily.py --pool medical    # 医疗池
python run_daily.py --pool all        # 全部

# 批量报告
python gen_batch_report.py 20260810

# 缺口回填 (复盘前执行)
python backfill_tech_gaps.py

# 审计
python flywheel/verify.py tech
python flywheel/verify.py medical
```

---

## 设计原则

- 星级为唯一决策依据 (Bull市无5★/4★是防追高设计)
- T+10 主窗口 (回填数据验证, 全星级EV优于T+5)
- cache-first, 零API浪费
- 数据驱动阈值 (全量网格搜索 + 回填验证)
- 系统风险日熔断 (regime<-2%保护)
- engine_version + data_date 追溯
- 医疗池T+5有效, T+10衰减 (不持超1周)
- 连板/情绪行情是模型盲区 (启动前wash信号+换手放量可辅助)

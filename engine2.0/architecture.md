# chip-deep — 架构与运维文档 v2.7

---

## 一、系统全景

```
                       Tushare API (cache-first: 零重复调用)
                cyq_chips / cyq_perf / daily / daily_basic
                                   │
                         raw_data.py (缓存层)
                                   │
                         data/raw_data.db (433 MB)
                    (122天 × 433只, 6表, 两池共用)
                                   │
              ┌────────────────────┼────────────────────┐
              │                    │                    │
     market_momentum.py     core.py:analyze()      verify.py
     (pool regime)          (策略引擎)             (审计面板)
              │                    │                    │
         regime_5d         D1_pattern, stars           │
              │            fresh_5, cgs_tier           │
              │            boost_tag, os_tag           │
              │                    │                    │
              └────────────────────┼────────────────────┘
                                   │
              ┌────────────────────┴────────────────────┐
              │                                         │
     data/tech.db (15 MB)                   data/medical.db (8 MB)
     predictions 49列, 9,638行             predictions 49列, 17,787行
     171只 × 108天                         215只 × 86天
              │                                         │
              └────────────────────┬────────────────────┘
                                   │
              ┌────────────────────┼────────────────────┐
              │                    │                    │
        report.py           gen_batch_report.py   price_trend_chart.py
        (个股6卡片)           (批量16列)            (趋势图3面板)
```

---

## 二、数据架构

### 2.1 raw_data.db — 缓存 (433 MB, 只读, 两池共用)

| 表 | 行数 | 覆盖 | 用途 |
|:--|--:|:--|:--|
| raw_cal | 191 | 全年 | 交易日历 |
| raw_daily | 51,582 | 122d × 433只 | 日线 OHLCV |
| raw_perf | 51,425 | 122d × 433只 | cyq_perf (WAC+wr) |
| raw_chips | 5,325,127 | 122d × 433只 × ~100bins | 筹码分布 |
| raw_basic | 433 | 全A股 | 股票信息 |
| raw_turnover | 50,373 | 122d × 415只 | 换手率 |

> cache-first: TushareLocalProvider 先查 raw_data.db, 缺失才调 API. analyze() 只读缓存, 零重复API.

### 2.2 分析结果库

| DB | 列 | 行 | 天 | 只 | T+5 | T+10 |
|:--|:--:|--:|:--:|:--:|:--:|:--:|
| tech.db | 49 | 9,638 | 108 | 171 | 96% | 91% |
| medical.db | 49 | 17,787 | 86 | 215 | 100% | 98% |

### 2.3 predictions 表 (49列, 两池一致)

| 分组 | 字段 | 科技 | 医疗 |
|:--|:--|:--|:--|
| 标识 | run_id, ts_code, T_day | ✅ | ✅ |
| 价格 | price_T, weight_avg | ✅ | ✅ |
| 模式 | D1_pattern, D1_label, D1_intensity, D1_confidence | ✅ | ✅ |
| 5d模式 | D1_5d_pattern, D1_5d | ❌ | ✅ |
| 动能 | cgs, cgs_short, wr, wr_delta_3d, os | ✅ | ✅ |
| 星级 | stars | ✅ | ✅ |
| 增强 | fresh_5, cgs_tier, boost_tag, os_tag | ✅ | ✅ |
| 轨迹 | d1_p_slope, d1_w_wide, d1_cgs_chip | ✅ | ✅ |
| 市场 | regime_5d, vol_ratio | ✅ | ✅ |
| 换手 | turnover_today, turnover_5d, turnover_chg | ✅ | ✅ |
| 回测 | correct5, chg5, correct10, chg10 | ✅ | ✅ |

> v2.7 移除6废弃列: early_signal, stop_loss, tp1, veto_triggered, vd5, vd10

### 2.4 数据质量基线

| 维度 | 科技 | 医疗 |
|:--|:--|:--|
| raw_data缓存 | 122/122d ✅ | 122/122d ✅ |
| NULL率 | <1% | <1% |
| correct5/chg5一致 | 0 errors | 0 errors |
| D1_pattern覆盖 | 98.6% | 39.2% |

---

## 三、数据处理管道

```
Layer 0: API → raw_data.db (cache-first)
Layer 1: analyze() → chip_momentum → D1_pattern + 轨迹
Layer 2: stars = pattern + regime + cgs/wr/wr_delta (池差异化)
Layer 3: 增强 = fresh_5 + boost_tag + os_tag (仅科技池)
Layer 4: INSERT + T+5/T+10 → report/gen_batch/chart
```

---

## 四、两池差异

| 维度 | 科技池 | 医疗池 | 根因 |
|:--|:--|:--|:--|
| 依赖指标 | 6 | 4 | cgs/换手不适用 |
| cgs | 核心驱动 | 负相关移除 | 77%记录cgs<0 |
| wr | 降级 | 升级(4★) | 温区acc最优 |
| wr_delta | 降级 | 升级(3★) | 回升=买入确认 |
| 换手率 | STRONG增强 | 无预测力 | acc区间持平 |
| Bull信号 | 4★可用 | 全1★ | acc<35% |
| 信号率 | 52% | 27% | 医疗筹码惰性 |
| 天数 | 108d | 86d | Jan-Feb医疗无pattern |

---

## 五、星级评分逻辑

**科技池**:
```
drive_up+Bear = 5★   accumulate+Bear+cgs≥10 = 4★
accumulate+Bull+cgs≥10 = 4★   accumulate+Bear = 3★
drive_up+Bull = 3★   wash+Bear = 2★
降级: cgs≥40→-1★, wr_delta<-50→-1★ (仅Bear)
```

**医疗池**:
```
accumulate+Bear+wr[40,80) = 4★
any+Bear+wr_delta>0 = 3★   any+Bear = 2★
any+Bull = 1★
降级: 无 (内嵌)
```

---

## 六、模块清单

| 模块 | 职责 |
|:--|:--|
| core.py | 策略引擎 |
| chip_momentum.py | 11帧轨迹+5模式 |
| report.py | 个股6卡片 |
| gen_batch_report.py | 批量16列 |
| market_momentum.py | 科技池regime |
| pools/medical_momentum.py | 医疗池regime |
| intraday.py | 盘中分析 |
| price_trend_chart.py | 趋势图 |
| run_daily.py | 统一入口 |
| configs/ | 池配置 |
| raw_data.py | 缓存提供器 |
| flywheel/verify.py | 审计面板 |

---

## 七、运维

### 7.1 技能入口

| 技能 | 用途 | 示例 |
|:--|:--|:--|
| `/chip-deep` | 个股深度分析 + 图形 | "广联航空 同步输出图形分析" |
| `/chip-daily` | 每日全量批量扫描 | "--pool tech / --pool medical" |

### 7.2 CLI

```bash
# 每日扫描
python run_daily.py                     # 科技池
python run_daily.py --pool medical      # 医疗池

# 个股分析
python -c "from report import format_full_report; from core import analyze_one; print(format_full_report(analyze_one('CODE')))"

# 图形分析
python price_trend_chart.py CODE 10

# 审计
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

## 八、变更历史

| 版本 | 日期 | 变更 |
|:--|:--|:--|
| v2.7 | 2026-07-09 | 数据架构审查; 6列废弃删除; 两池49列对齐; raw_turnover 100%医疗; cache-first; 医疗池4级单调; D1_5d 100%; verify只读审计; run_daily统一入口 |
| v2.6 | 2026-07-08 | 多池架构; tier移除; 早信→cgs_tier; DB→tech.db |
| v2.5 | 2026-07-06 | 星级简化; 医疗独立阈值; D1轨迹持久化 |
| v2.4 | 2026-07-03 | 46列, 早信+换手, 7卡片 |
| v2.0 | 2026-06 | 5星系统; 回测闭环 |

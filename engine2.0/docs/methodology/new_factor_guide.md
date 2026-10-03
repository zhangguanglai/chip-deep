# 新因子接入指南 · How to Validate a New Idea

> **目的**：把"验证一个新想法"的成本压到 **1~2 小时**，并避免踩坑。
> **前提**：读懂本指南前，请先看 `falsification_playbook.md`（8 条防自欺检查）。
>
> ⚠️ **诚实声明**：`backtest_guard.py` **目前是「筹码数据专用验证器」**，不是通用框架。
> 本指南精确说明**接入不同类型想法分别要改哪里、改几行、有哪些坑**。
> （若希望长期复用，见文末「改造建议」。）

---

## 一、先分类：你要验证的是哪一类？

| 类型 | 例子 | 改动量 | 成本 |
|:--|:--|:--|:--|
| **A. 筹码字段的新组合** | `cgs<5 且 stars≥3`、`accumulate 且 高换手` | **1 行** | ✅ 十几分钟 |
| **B1. 新因子已存在于 predictions 某列** | 用 `turnover_chg`、`wr_delta_3d` 等现有 52 列 | **2~3 行** | ✅ 半小时 |
| **B2. 新因子在别的数据表/外部数据** | 量价、资金流、北向、情绪 | **10~25 行** | ⚠️ 半天 |
| **C. 换标的池 / 换市场** | 新能源池、港股 | **10 行**（框架已支持） | ✅ 1 小时 |

**先判断类别，再动手。** A/B1 类可以立刻做；B2 类要先想清楚数据从哪来。

---

## 二、类型 A：筹码字段的新组合（改 1 行）

**位置**：`backtest_guard.py` → `build_strategies()`（约 L123-140）

```python
return [
    ...
    # ↓ 加这一行
    ('my_idea', pick(pred=lambda x: x[0] >= 3 and x[2] is not None and x[2] < 5),
     '3★且cgs<5'),
    ...
]
```

**元组语义（`byday` 里每个元素）**：

| 下标 | 含义 | 来源列 |
|:--|:--|:--|
| `x[0]` | 星级（1~5） | `stars` |
| `x[1]` | 模式（accumulate/drive_up/wash/distribute…） | `D1_pattern` |
| `x[2]` | 筹码集中度 | `cgs` |
| `x[3]` | 标的代码 | `ts_code` ← **返回的必须是这个** |

**跑**：
```bash
python capacity_check.py --pool tech --max-positions 10        # ① 先验容量（秒级）
python backtest_guard.py --pool tech --strategy my_idea --splits auto   # ② 稳健性
```

> ⚠️ **容量必须先过**。若你的策略每天筛出 >10 只，统计再漂亮也无法执行（见 NR-004）。

---

## 三、类型 B1：用 predictions 里已有的其他列（改 2~3 行）

`predictions` 有 **52 列**，除 stars/pattern/cgs 外还有很多可用因子：
`wr`、`os`、`vol_ratio`、`cgs_short`、`wr_delta_3d`、`turnover_chg`、`fresh_5`、
`d1_p_slope`、`d1_w_wide`、`d1_cgs_chip`、`regime_5d`…

**改动清单**（3 处）：

```python
# ① L71：SQL 加列
for t, c, s, p, cg, to in d.execute(
        "SELECT T_day,ts_code,stars,D1_pattern,cgs,turnover_chg FROM predictions"):

# ② L73：元组追加（务必追加在【末尾或 code 之后】，不要插在中间）
self.byday.setdefault(t, []).append((s, p, cg, c, to))

# ③ build_strategies()：新字段用 x[4]
('my_idea', pick(pred=lambda x: x[3] is not None and x[3] * (
    x[2] or 0) > 0), '换手异动'),
```

> ✅ **关键**：`x[3]` **仍然是 code**（因为新字段 `to` 加在了它**后面**）。
> 所以 **14 个已有策略一行都不用改**。

---

## 四、类型 B2：新数据源（改 10~25 行）⚠️ 有坑

假设你有另一张表 `factors.db(factor_day, ts_code, name, value)`。

**改动清单**：

```python
# ① 在 Market.__init__ 里加载（约 L74 之后插入，~10 行）
self.factors = {}
fcon = sqlite3.connect(os.path.join(ROOT, 'data', 'factors.db'))
for dt, code, nm, val in fcon.execute(
        "SELECT factor_day,ts_code,name,value FROM factors WHERE name='my_factor'"):
    if code in codeset:
        self.factors.setdefault(dt, {})[code] = val
fcon.close()

# ② 让策略能读到它 —— 两种做法：
#    (a) 合并进 byday（改动最小，推荐先用这种）
for t in list(self.byday):
    fday = self.factors.get(t, {})
    self.byday[t] = [row + (fday.get(row[3]),) for row in self.byday[t]]
#      → 新值成为 x[4]

# ③ 策略里用 x[4]
('my_idea', pick(pred=lambda x: x[4] is not None and x[4] > 0), '新因子>0'),
```

**坑（B2 类必读）**：

| 坑 | 说明 |
|:--|:--|
| **前视偏差** ⭐ | 因子值的**计算日期必须 ≤ T 日**。用了 `T+1` 的数据算 `T` 日的因子 → 结论全部作废 |
| **日期对齐** | 因子表的日期口径要和 `raw_cal` 的 `is_open=1` 交易日一致（别用自然日） |
| **覆盖率** | 新因子 NULL 多 → 该日该股被剔除 → **样本悄悄变小**，结论不稳 |
| **单位/量纲** | 别把百分比（`5.2` 表示 5.2%）和倍数（`5.2`）混用 |
| **缺失默认值** | `x[4] is not None` 必须先判，否则 `None > 0` 在某些路径会抛错 |

---

## 五、类型 C：换标的池（框架已支持）

```python
# 新建 configs/newpool.py，照抄 configs/tech.py 的 5 个名字
CODES = [...]      # 标的列表
DB = ...           # 输出库路径
CGS_STRONG = 10
NAME = "newpool"
```

然后 `backtest_guard.py` 的 `Market.__init__` 里加一个分支（当前是 if/else 硬编码 tech/medical，~5 行）。

> 若要**一次接入多个池**，建议把这段 if/else 改成 `importlib.import_module('configs.' + pool)`（见文末改造建议）。

---

## 六、通用检查清单

### 动手前
- [ ] 想清楚**因子在 T 日是否可得**（防前视偏差）
- [ ] 先跑 `capacity_check.py` —— **容量不过，不用往下做**
- [ ] 写下 **kill criteria**（什么结果算失败）—— 防事后找理由

### 改完代码
- [ ] `python -m unittest discover -s engine2.0/tests -q` —— **40 项必须全过**
- [ ] `python backtest_guard.py --pool tech --strategy 你的策略 --no-split` —— 先看单段是否合理
- [ ] `python backtest_guard.py --pool tech --strategy 你的策略 --splits auto` —— **多切分点**
- [ ] 确认**随机对照** ≥90%（框架自动算）
- [ ] 确认**每日标的数**在你可接受的范围

### 得到结论后
- [ ] 若为**否定结果** → 追加一条 `negative_results.md`（含证据/复现命令/可推翻条件）
- [ ] 若为**肯定结果** → **先怀疑**：换个切分点还成立吗？换个池呢？加交易成本呢？

---

## 七、真实示例：验证「换手异动 + 低集中度」

**想法**：换手率突增且筹码分散时，说明资金进场，可能上涨。

**① 分类**：换手率已在 predictions（`turnover_chg`）→ **类型 B1**，改 3 行。

**② 改代码**（见第三节）。

**③ 跑**：
```bash
python capacity_check.py --pool tech --max-positions 10
python backtest_guard.py --pool tech --strategy my_idea --splits auto
```

**④ 判读输出**：
```
策略                     20260101  25%   50%   75%    稳健
换手异动                  ?        ?     ?     ?      ?/4
```
- 全部 ✅ → 值得进一步研究（但仍需加交易成本复核）
- 部分 ✅ → **失败的切分点为什么失败？** 是否又是"某几周"（见 NR-005）
- 全 ❌ → 记入 `negative_results.md`，**不再调参数**

---

## 八、改造建议（若想长期复用）

当前设计的**核心限制**：`(s, p, cg, c)` **位置元组承载语义** —— 可读性差、易错。
假设要经常接入新因子，建议做一次改造（**约 3~5 小时**，有 40 项测试兜底）：

| 步骤 | 内容 | 收益 |
|:--|:--|:--|
| 1 | `byday` 值从元组改为 **dict/namedtuple** | 消除下标耦合，`row['stars']` 自解释 |
| 2 | `Market` 的表与字段列表**配置化**（不再硬编码 SQL） | 换数据源=改配置 |
| 3 | `Market` 的池分支改为 `importlib` 动态导入 | 加池不用改代码 |
| 4 | 数据源**插件化**（`predictions` 只是默认实现） | 真正"改一行" |
| 5 | 加一个端到端**新因子示例**（本指南第七节那类） | 有模板可抄 |

**改造前 vs 改造后**：

```python
# 现在（类型 B1）：要动 SQL + 元组 + 下标
# 改造后：只需声明 + 写策略
FIELDS = ["stars", "cgs", "turnover_chg"]
def my_strategy(row):
    return row["stars"] >= 3 and row["turnover_chg"] > 1.5
```

---

*配套：`falsification_playbook.md`（方法论）· `negative_results.md`（负结论）·
工具：`capacity_check.py` / `backtest_guard.py`*

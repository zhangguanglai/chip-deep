# 部署与使用说明

**版本**：v2.9.2 ｜ **日期**：2026-10-04
> **v3.0.0 更新（2026-10-05）**：测试 **77 项**（无凭据/无依赖也能全过）；CI 已入库；
> 新增建库入口 `python -m chipdeep.tools.init_db` 与标签重建
> `python -m chipdeep.tools.rebuild_labels`。**更正**：无需轮换 token（见下）。
**完整使用说明**：`../../README.md` ｜ **运维手册**：`../../chip_deep_ops_manual.md`

---

## 一、环境要求

| 项 | 要求 |
|:--|:--|
| 系统 | Windows / Linux / macOS |
| Python | **3.12**（开发环境 3.12.1） |
| 依赖 | `tushare` / `pandas` / `numpy` / `matplotlib` / `toml`（见 `requirements.txt`） |
| 凭据 | **Tushare token**（环境变量 `TUSHARE_TOKEN`） |
| 数据 | Tushare 账号需有 `cyq_chips` / `cyq_perf` 权限（**积分 ≥ 2000**） |

---

## 二、安装

```bash
# 1) 获取代码
git clone https://github.com/zhangguanglai/chip-deep.git
cd chip-deep/engine2.0

# 2) 安装依赖
pip install -r requirements.txt

# 3) 配置 token（环境变量，勿写入文件）
export TUSHARE_TOKEN=xxxxxxxx          # Linux/macOS
$env:TUSHARE_TOKEN="xxxxxxxx"          # PowerShell
```

> ⚠️ **切勿把 token 写进 `config.toml`**。项目有静态防线（`tests/test_guards.py` 的配置密钥扫描 +
> `test_static.py::TestNoSecretsInConfig`）。
> **v3.0.0 更正**：此前称"历史提交中曾含明文 token，请先轮换" —— **经核实为错误**。
> 遍历全部提交后确认：`config.toml` 历史中只出现过 `token = "${TUSHARE_TOKEN}"`（占位符）与 `token = ""`，
> **不存在明文 token 或 32+ 位密钥字面量**。**无需轮换**。

---

## 三、首次运行

```bash
# ① 初始化：下载两池历史数据（耗时较长，一次性）
python backfill_tech_gaps.py              # 科技池补齐
python download_today.py                  # 或单日下载

# ② 全量扫描 + 落库
python run_daily.py --pool all

# ③ 验证
python verify_data_quality.py             # 期望 FAIL=0
python -m unittest discover -s tests -q   # 期望 77/77 OK (skipped=4)
```

---

## 四、日常使用

### 4.1 每日扫描（收盘后）

```bash
python run_daily.py --pool tech       # 科技池 171 只 → data/tech.db
python run_daily.py --pool medical    # 医疗池 215 只 → data/medical.db
python run_daily.py --pool all        # 两池
```

### 4.2 查看报告

```bash
# 批量排名报告
python gen_batch_report.py 20260918
python -c "from gen_batch_report import generate; generate('20260918','medical')"

# 个股 6 卡片报告
python -c "from report import format_full_report; from core import analyze_one; print(format_full_report(analyze_one('688143.SH')))"

# 走势图 / 筹码图
python price_trend_chart.py 688143.SH 10
```

### 4.3 验证一个想法（**推荐流程**）

```bash
# ① 容量检查（秒级，最便宜）—— 不过就别往下做
python capacity_check.py --pool tech --max-positions 10

# ② 回测防伪（分钟级）
python backtest_guard.py --pool tech --strategy sig_4 --offsets 20 --sims 2000
python backtest_guard.py --pool tech --splits auto        # 多切分点矩阵
```

**改代码接入新想法**：见 `../../docs/methodology/new_factor_guide.md`

---

## 五、常见问题

| 现象 | 原因 | 处理 |
|:--|:--|:--|
| `TUSHARE_TOKEN` 未设置 | 环境变量缺失 | 设置环境变量（勿写文件） |
| 频率超限 | 回退枚举过多 / 并发过高 | 已限制 `_MAX_CHIP_FALLBACK=3`；避免并发 |
| `turnover_today` 为 0 | 曾因相对路径导致（已修复） | 跑 `test_golden.py` 验证 |
| 某日信号缺失 | 该日无数据 / 分析失败 | 查 `run_daily` 日志的 `errors`（禁止静默丢弃） |
| 数据不全 | 未回填 | `python backfill_tech_gaps.py` |
| 回测结果"很好" | 单一区间 / 未加成本 | **先跑 `capacity_check` + `--splits`** |

---

## 六、目录约定

| 路径 | 说明 |
|:--|:--|
| `data/raw_data.db` | 原始缓存（1.6 GB，不入库） |
| `data/tech.db` / `data/medical.db` | 输出库（不入库） |
| `chipdeep/config/` | **池配置唯一权威** |
| `schema/` | DDL 落盘（结构变更须同步） |
| `docs/` | 方法论 / 分析 / 报告存档 |

---

## 七、运维建议

| 优先级 | 事项 |
|:--:|:--|
| ~~**P0**~~ | ~~轮换 Tushare token（历史提交含明文）~~ → **v3.0.0 已核实：无需轮换**（历史中无明文 token） |
| ~~P1~~ | ~~启用 CI~~ → ✅ **v3.0.0 已完成**（`ci.yml` 已入库，跑全部 6 个测试文件） |
| P2 | `raw_data.db` 归档（1.6 GB 单文件） |
| P2 | 每周跑一次 `verify_data_quality.py` + `tests` |

---

## 八、定位提醒（**重要**）

> ⚠️ 本引擎的**信号有效性未被证实**，且存在**结构性可执行性死结**
> （有优势的桶每日 76 只不可执行；可执行的桶无优势）。
>
> **请把它当作「筹码形态观察工具」，不要作为交易依据。**
> 详见 `../04-项目结案报告.md`。

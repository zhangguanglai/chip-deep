# 目录架构重构记录

> **日期**：2026-11-21 ｜ **范围**：一次性系统性优化仓库文件目录布局
> **原则**：不破坏运行、不丢失未提交 WIP、用 `git mv` 保留历史、历史文档保留原貌只修可执行路径。

---

## 一、背景与目标

重构前，全部代码嵌套在版本化目录 `engine2.0/` 下：

- `engine2.0/` 含点号、以数字开头，**不是合法 Python 标识符**，只能靠 `sys.path` 兜底；
- 死代码（`archive/LEGACY`）、冻结交付文档（`项目交付/`）、过期手册混在源码树里，干扰静态扫描与阅读；
- CI/CD / 运维脚本 / 文档里到处写死 `engine2.0/` 前缀，一旦部署即出错；
- 根 `.github/`、`skills/` 与 `engine2.0/` 分裂为两棵树，仓库缺乏清晰的"根"。

**目标**：把 `engine2.0/` 整体提升到仓库根（扁平化），把非活跃内容移出源码树，收敛所有路径引用，让仓库根即项目根。用户尚未部署 VM，是最佳时机。

---

## 二、最终目录结构

```
chip-deep/ (仓库根 = 项目根)
├── chipdeep/                  ★ Python 包（分 6 层，内部布局不变）
│   └── ops/                   运维包（health_check / alerts / backup / daily）
├── tests/                     ★ 78 项测试（chipdeep 的兄弟目录）
├── schema/                    DDL（test_static 要求在根）
├── scripts/
│   ├── *.sh                   运维脚本（bootstrap / deploy / migrate_data / cron …）
│   └── analysis/              分析脚本（从 docs/analysis/scripts/ 移入）
├── docs/
│   ├── devops/                CI/CD / 部署 / Runbook / 用户指引 / 本文件
│   ├── methodology/           方法论资产
│   ├── analysis/              策略分析报告
│   ├── reports/               批量报告归档
│   └── delivery/              冻结的交付包（原 项目交付/）
├── archive/                   历史归档（提升到根）
│   ├── LEGACY/                死代码（活跃代码无真实 import）
│   ├── reasonix/  v2.7/       旧版本文档/产物
│   └── deprecated/            已废弃手册（chip_deep_ops_manual.md）
├── data/                      运行时数据（.gitignore，不入库；1.6 GB）
├── pyproject.toml             ruff 等工具配置（新增）
├── config.toml  requirements.txt  .dockerignore  .env.example
├── Dockerfile  docker-compose.yml
├── README.md  architecture.md
└── run_daily.py / backtest_guard.py / capacity_check.py / verify_data_quality.py
```

---

## 三、变更清单

### 3.1 扁平化（核心）
- `engine2.0/` 下**全部内容**移到仓库根，删除空的 `engine2.0/`。
- 跟踪文件用 `git mv`（**139 处 rename 保留 git 历史**）；未跟踪的 `data/`（1.6 GB）、`.ruff_cache/`、`.reasonix/` 用 `Move-Item`（同卷瞬时 rename）。
- 安全性前提：`chipdeep/paths.py` 的 `ROOT = dirname(dirname(abspath(__file__)))` 是**动态推导**的，移动后自动指向仓库根，无需改代码。`tests/test_static.py` 同理（`ROOT = dirname(dirname(__file__))`）。

### 3.2 移出非活跃内容
- `docs/analysis/scripts/`（2 个分析脚本）→ `scripts/analysis/`：脚本更贴近"可执行工具"定位，且让 `docs/` 纯文档化。同步把脚本里 `ROOT` 推导从 4 层 `dirname` 改为 3 层（新位置少一层），并更新全部 `docs/analysis/scripts/` 文档引用为 `scripts/analysis/`。
- `chip_deep_ops_manual.md`（已过期，引用重构前模块名）→ `archive/deprecated/`，顶部加废弃声明，指向 `docs/devops/ops_runbook.md`。
- `项目交付/`（冻结交付包）→ `docs/delivery/`：归入文档树，源码树只留活跃内容。
- `archive/`（含 LEGACY 死代码）从 `engine2.0/` 提升到仓库根。grep 确认活跃代码中 `LEGACY` 仅出现在注释/docstring，无真实 import，移走安全。

### 3.3 修正全部 `engine2.0` 路径引用
逐文件修复（grep `engine2\.0` 驱动）：

| 文件 | 修正 |
|:--|:--|
| `.github/workflows/ci.yml` | 删除 3 处 `working-directory: engine2.0`；`context: .` / `file: Dockerfile`；`cache-dependency-path: requirements.txt`；artifact `gitleaks.json`；lint 改为 `ruff check .` |
| `.github/workflows/cd.yml` | `/opt/chipdeep/engine2.0/...` → `/opt/chipdeep/...` |
| `scripts/bootstrap_vm.sh` | `ENG="$APP_HOME/engine2.0"` → `ENG="$APP_HOME"` |
| `scripts/deploy.sh` | `cd /opt/chipdeep/engine2.0` → `cd /opt/chipdeep` |
| `scripts/migrate_data.sh` | 注释与提示路径修正；`LOCAL_DATA` 推导（`SCRIPT_DIR/../data`）天然正确，无需改逻辑 |
| `chipdeep/ops/daily.py` | 子进程调用从 `run_daily.py` 改为 `python -m chipdeep.apps.run_daily`（不依赖根 shim 存在） |
| `tests/test_static.py` | 运行示例路径；删除过时的"engine2.0 非合法标识符"说明；`SKIP_DIRS` 新增 `archived` / `.screenshots`（见下） |
| `.gitignore` | 删除已失效的 `engine2.0/data|logs|backups` 前缀；新增 `.ruff_cache/` / `.screenshots/` |
| `docs/devops/*`、`docs/methodology/*`、`tests/test_star_rules.py`、`skills/*`、`README.md`、`architecture.md`、`requirements.txt` | 可执行路径与命令中的 `engine2.0` 前缀全部修正 |

**刻意保留的 `engine2.0` 引用**（不修改）：
- `archive/`：死代码与废弃手册，历史原貌。
- `docs/delivery/`：冻结交付包快照，保留历史命名。
- `docs/analysis/code_review_20261004.md`：含 `git show 795653e:engine2.0/core.py` 这类**git 历史提交引用**，改了会失真。
- 各历史报告标题中的 `engine2.0` 字样：历史标识。

### 3.4 新增配置
- 根 `pyproject.toml`：`[tool.ruff]`（`line-length = 100`，`lint.select = ["E9","F63","F7"]`，`exclude` 覆盖 `archive/archived/data/.git/__pycache__/.ruff_cache/.screenshots/.reasonix`），以及轻量 `[project]` 元数据。
- 根 `README.md`：落地页，修正目录树与快速开始（不再 `cd engine2.0`）。

---

## 四、关键设计决策

1. **`test_static.SKIP_DIRS` 新增 `archived` / `.screenshots`**：扁平化后 `test_static` 的 `ROOT` 变为仓库根，会扫到根目录下本地备份 `archived/`（含语法不合法的旧 `.py` 与带明文 token 的 `config.toml`）和 `.screenshots/`。这两个都是 `.gitignore` 的本地非仓库产物，不应纳入扫描——与已有的 `archive` / `data` 同理。这是非破坏性修复（不动用户备份），且让测试对本地脏数据鲁棒。
2. **`daily.py` 用 `python -m chipdeep.apps.run_daily`**：不依赖仓库根存在 `run_daily.py` shim，任何能 import `chipdeep` 的环境都能触发日扫。
3. **F821 不纳入 ruff 门禁**：存量 `chipdeep/apps/intraday.py`、`chipdeep/engine/core.py` 各有 1 处疑似死代码的未定义名，会让 `ruff --select F821` 一上来变红。本次重构不碰业务逻辑，故门禁保持 `E9,F63,F7`，F821 留待后续单独排查（已在 `pyproject.toml` 注释说明）。
4. **`data/` 用 `Move-Item` 而非 `git mv`**：`data/` 未跟踪（`.gitignore`），同卷 D: 下为瞬时 rename，移动后行数校验零差异。

---

## 五、验证结果（全绿）

| 检查项 | 结果 |
|:--|:--|
| 6 个测试文件（test_guards 21 / test_data_safety 13 / test_static 13 / test_star_rules 20 / test_contract 8 / test_golden 3） | **全部 exit 0**（共 78 项） |
| `ruff check .`（pyproject 驱动） | **All checks passed** |
| `python -m chipdeep.ops.health_check` | 成功定位 `data/`，3 个 DB 完整性 ✅，`chipdeep 3.0.0 可导入` ✅；仅数据时效告警（本地数据停更于 20261009，预期内） |
| `chipdeep` 导入 + `paths.ROOT` 解析 | `ROOT = D:\MyWorkspace\chip-deep`，`RAW_DB/CONFIG_TOML/SCHEMA_DIR` 全部存在 |
| YAML 合法性（ci.yml / cd.yml / docker-compose.yml） | 全部解析通过 |
| `engine2.0` 残留 grep | 仅存在于 archive/、docs/delivery/、历史分析报告（git 引用/标题）——无运行时引用 |
| 数据完整性（移动前后） | `raw_daily` 167866 行 / max 20261009；`tech` predictions 28542；`medical` predictions 48845 —— **零差异** |
| WIP 保留 | `raw_data.py` / `verify_data_quality.py` / `test_data_safety.py` 改动、未跟踪的 `catch_up_raw.py` 与 `chipdeep/ops/` 全部随目录移动原样保留 |

---

## 六、后续迭代建议

1. **排查存量 F821**：`intraday.py`（`_cg`）与 `engine/core.py`（`STRUCT_DIRECTION`）的疑似死代码——确认后删除，再把 ruff 门禁扩到 `F821`。
2. **`docs/analysis/code_review_20261004.md` 的 git 引用**：历史记录不改，但若后续有人按文档里的 `git -C .. show 795653e:engine2.0/core.py` 复现，需注意仓库结构已变（`engine2.0/` 不再存在）。可在文档顶部加一行注记说明结构已扁平化。
3. **根 `__pycache__` 清理**：扁平化过程中旧 `engine2.0/__pycache__` 已清除；各处 `__pycache__` 由 `.gitignore` 忽略，无需处理。
4. **`archived/` 本地备份**：它是用户本地未跟踪备份，本次仅在测试层跳过、未触碰。若确认不再需要，可由用户手动删除（不纳入仓库决策）。

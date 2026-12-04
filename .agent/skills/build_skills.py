"""Build AgentTeams skill packages for the chip-deep squad.

Each package is a ZIP with exactly one top-level directory and a SKILL.md
at its root, matching AgentTeams' team/deployment skill layout.
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
DIST = ROOT / "dist"

SKILLS = {
    "chipdeep-repo-recon": """---
name: chipdeep-repo-recon
description: 快速定位 chip-deep 的模块、测试、数据边界与改动影响面，输出可执行的重构范围。
---

# chip-deep 仓库侦察

## 何时使用

接到新任务、需要估算影响面、或判断改动是否越界时先使用本技能。只读，不修改代码。

## 输入

- `README.md` 顶部冻结声明
- `AGENTS.md`
- 任务 `spec.md` / `acceptance.md`
- 相关源码与测试

## 步骤

1. 读 `README.md:1-40`，确认任务不违反冻结约束。
2. 用 `rg`/`Get-ChildItem` 找出目标符号的定义、调用方、测试与文档。
3. 画出最小影响图：入口 → 核心函数 → 存储/配置 → 测试。
4. 标出三类风险：数据写入、信号规则、部署/凭证。
5. 给出建议改动文件清单（不超过 3 个模块）与明确非目标。
6. 把结论写到任务目录的 `recon.md`，包含文件路径与行号。

## 输出

`recon.md`：背景、影响面、风险、建议范围、需要澄清的问题。

## 禁止

- 不读 `data/` 中的业务数据，不打印 `.env` 或 token。
- 不提出新增因子、修改 `base_stars()` 或历史结论。
- 不把“重构”扩大成全仓整理。
""",
    "chipdeep-guardrails": """---
name: chipdeep-guardrails
description: chip-deep 的冻结约束、数据安全与不可触碰边界；任何实现或评审前先过一遍。
---

# chip-deep 硬约束

## 何时使用

实现、评审、验证前都要加载。发现冲突时停止并升级，不要自行放宽。

## 绝对禁止

- 新增因子/字段，或修改 `base_stars()`、星级规则、历史结论。
- 修改 `data/`、提交 `*.db`、`.env`、token、生产部署脚本。
- 用删除断言、关闭 lint、扩大 skip 的方式让门禁变绿。
- 自动合并 PR、自动发布、自动改生产数据。
- 在代码里硬编码真实密钥或 Matrix/GitHub 凭证。

## 必须遵守

- 只改任务列出的文件；新增文件必须在 `plan.md` 说明理由。
- 行为变更必须有测试；纯重构必须证明输出不变。
- 新增异常处理必须显式、可观测；禁止新增 `except Exception: pass`。
- 所有路径经 `chipdeep/paths.py`；不在核心路径使用相对路径。
- 只通过 `db_writer` 写 predictions；不绕过 schema。
- 提交只进 `ai/**` 分支；人类保留 G6 合并与 G7 发布。

## 快速检查

```powershell
python -m ruff check . --no-cache
python tests/test_guards.py
python tests/test_data_safety.py
git diff --name-only main..HEAD
```

## 输出

在 `review.md` / `test-report.md` 中逐条写明“通过 / 违反 / 不适用”，并附证据。
""",
    "chipdeep-test-map": """---
name: chipdeep-test-map
description: 把 chip-deep 的改动映射到正确的测试命令、skip 理由和验收证据。
---

# 测试地图与验收命令

## 何时使用

开发自测、独立验证、CI 失败定位时使用。

## 8 个测试文件

| 文件 | 覆盖 |
|:--|:--|
| `tests/test_guards.py` | 语义守卫、静默异常、路径权威 |
| `tests/test_data_safety.py` | 数据安全、schema、写入列 |
| `tests/test_static.py` | 静态编译、常量、模块边界 |
| `tests/test_star_rules.py` | `base_stars()` 规则 |
| `tests/test_contract.py` | 返回值契约、字段完整性 |
| `tests/test_golden.py` | 黄金基线逐字段 |
| `tests/test_struct_direction.py` | 结构方向映射 + 源码漂移守卫 |
| `tests/test_intraday_static.py` | intraday 惰性 provider + 融合标签 |

## 命令

```powershell
python -m ruff check . --no-cache
python tests/test_guards.py
python tests/test_data_safety.py
python tests/test_static.py
python tests/test_star_rules.py
python tests/test_contract.py
python tests/test_golden.py
python tests/test_struct_direction.py
python tests/test_intraday_static.py
```

## skip 规则

- `test_contract` / `test_golden` 缺 DB 或 `TUSHARE_TOKEN` 时 skip 合法。
- 新增测试不得依赖网络；缺依赖时只允许 `ModuleNotFoundError` 且仅放过 `numpy/tushare/pandas`。
- CI 必须至少执行无依赖的静态/纯函数断言；0 tests 仍绿视为失败。

## 输出

`test-report.md`：命令、退出码、通过/失败/跳过数、关键输出、结论。
""",
    "chipdeep-python-refactor": """---
name: chipdeep-python-refactor
description: 在 chip-deep 中做小步、可回滚、行为可证明的 Python 重构。
---

# Python 安全重构

## 何时使用

修复未定义名、拆纯函数、消除死代码、调整导入或补测试时使用。

## 步骤

1. 先写失败测试或复现命令；确认问题真实存在。
2. 只改一个关注点；保持 diff 小于 3 个模块 / 400 行。
3. 优先抽纯函数；把 I/O、provider、时间、随机性留在边界。
4. 行为变化必须在 `spec.md` 写明，并加对应测试。
5. 跑 `ruff` + 受影响测试 + 8 文件全量。
6. 在 `progress/YYYY-MM-DD.md` 记录命令与结果。

## 模式

- 未定义名：先查历史/调用方，再补映射或删除死代码；不要用 `# noqa` 掩盖。
- 导入错误：改为惰性 provider，不在模块顶层构造客户端。
- 宽 `except`：收窄异常类型；无法收窄时至少记录日志并加注释。
- 死代码：确认无调用方、无导出、无测试后删除。

## 禁止

- 不为了让测试通过而改断言。
- 不混入格式化、重命名、无关清理。
- 不改 `base_stars()` 或数据 schema。
""",
    "chipdeep-independent-verification": """---
name: chipdeep-independent-verification
description: 按 acceptance.md 独立复跑 chip-deep 的验收命令，输出可审计的 test-report。
---

# 独立验证

## 何时使用

开发提交 `submitted` 后、合并前使用。只读，不修代码。

## 步骤

1. 读 `spec.md` 与 `acceptance.md`，逐条抄命令，不参考开发的自测结论。
2. 确认分支/提交：`git log --oneline main..HEAD`、`git diff --name-only main..HEAD`。
3. 执行全部 AC；记录命令、退出码、关键输出、PASS/FAIL/SKIP。
4. 对每个 skip 判断理由是否成立；不成立记 FAIL。
5. 检查范围：是否碰 `data/`、`.env`、`*.db`、`base_stars()`、CD。
6. 写 `test-report.md`；有 FAIL 时退回开发，不直接修。

## 判定

- 只有全部 AC PASS（合法 skip 除外）才可 `verified`。
- 0 tests 的绿色步骤视为 FAIL。
- 未实际触发的 CI 不能写成“已通过”，只能写“本地等价命令通过”。

## 输出

`test-report.md`，附最终 HEAD、环境、命令、结果、遗留风险。
""",
    "chipdeep-pr-review": """---
name: chipdeep-pr-review
description: 对 chip-deep 的 AI 分支做只读代码评审，输出 APPROVE 或 REQUEST_CHANGES。
---

# PR 评审

## 何时使用

`verified` 后、人类合并前使用。只读，不改代码。

## 清单

1. 是否违反 README 冻结声明 / `AGENTS.md` 硬约束？
2. 是否碰 `data/`、密钥、生产部署、`base_stars()`、信号结论？
3. 是否有未定义名、裸 `except`、静默失败、路径漂移？
4. 行为变化是否在 spec 中承认并有测试？
5. 测试是否覆盖失败路径？skip 是否合理？CI 是否真实执行？
6. diff 是否超出范围？回滚是否清晰？
7. 提交信息、任务证据、最终 HEAD 是否一致？

## 结论格式

- `APPROVE`：无阻断项；可附非阻断建议。
- `REQUEST_CHANGES`：逐条列 B1/B2…，每条给文件:行、证据、修复要求。

## 禁止

- 不因风格偏好阻断。
- 不替开发修代码。
- 不批准自动合并/自动发布。
""",
}


def main() -> None:
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True)
    for name, content in SKILLS.items():
        src_dir = SRC / name
        src_dir.mkdir(parents=True, exist_ok=True)
        (src_dir / "SKILL.md").write_text(content, encoding="utf-8")
        zip_path = DIST / f"{name}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(src_dir / "SKILL.md", f"{name}/SKILL.md")
        print(f"{zip_path.name}: {zip_path.stat().st_size} bytes")


if __name__ == "__main__":
    main()

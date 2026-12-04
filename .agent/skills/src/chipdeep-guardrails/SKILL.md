---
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

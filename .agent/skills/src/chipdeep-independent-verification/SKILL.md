---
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

---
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

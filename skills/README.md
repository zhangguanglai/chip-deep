# Skills 版本管理说明

本目录为 chip-deep 技能的**权威版本源**（git 管理），Reasonix 运行目录为**运行副本**。

## 文件映射

| 仓库权威源 | Reasonix 运行副本 |
|:--|:--|
| `skills/chip-daily-SKILL.md` | `AppData/Roaming/reasonix/global-workspace/.reasonix/skills/chip-daily/SKILL.md` |
| `skills/chip-deep-SKILL.md` | `~/.reasonix/skills/chip-deep/SKILL.md` (用户级) + workspace 同步 |

## 同步流程

```bash
# 更新 SKILL 后，同步到运行副本:
cp skills/chip-daily-SKILL.md "$APPDATA/reasonix/global-workspace/.reasonix/skills/chip-daily/SKILL.md"
cp skills/chip-deep-SKILL.md "$HOME/.reasonix/skills/chip-deep/SKILL.md"
cp skills/chip-deep-SKILL.md "$APPDATA/reasonix/global-workspace/.reasonix/skills/chip-deep/SKILL.md"
```

## 原则

1. **仓库是唯一真相源** — 所有编辑在 `skills/` 下进行，commit 后同步
2. **每次代码/策略变更**必须同步更新 SKILL 并提交
3. **版本与代码对齐** — SKILL 头部版本号 (v2.8) 与核心代码保持一致

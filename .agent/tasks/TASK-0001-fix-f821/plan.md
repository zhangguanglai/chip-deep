# TASK-0001 实施计划

## 根因

| 问题 | 根因 | 为什么 CI 没发现 |
|:--|:--|:--|
| `core.py` F821 | `get_struct_direction` 是历史导出函数，映射从未定义，且无人调用 | `F821` 被 `pyproject.toml` 主动排除 |
| `intraday.py` F821 | `_cg` 是已删除的评分函数残留，`_g/_gn` 也未使用 | 同上；且测试不导入 intraday |
| `intraday.py` ImportError | v2.0 移除 core 模块级 `pro`，intraday 未同步 | `test_static` 的可导入列表不含 intraday |

## 步骤

1. **建立基线**：在 `main` 上确认 6 个测试文件现状；记录 `ruff F821` 的 2 处报错。
2. **修 core**：
   - 在 `_as_native()` 前新增 `STRUCT_DIRECTION`，覆盖 8 类结构；
   - `get_struct_direction` 改为查表；保留 `stars<=3` 时 up→none 的语义。
3. **修 intraday**：
   - 顶层改为 `from chipdeep.storage.provider import get_provider`；
   - 在 `analyze_intraday()` 内 `pro = get_provider()`；
   - 删除 `_g, _gn = _cg(...)` 死代码；
   - 把后续 `fused_signal` 判定抽成纯函数，规则不变；修复后该标签首次真正写入。
4. **加门禁**：
   - `pyproject.toml` select 增加 `"F821"`；
   - CI lint 注释更新，`ruff check . --no-cache`；
   - CI tests 增加两个新测试步骤。
5. **加测试**：
   - `test_struct_direction.py`：8 类映射 + 降级/保持/未知 + 2 项 AST 源码守卫；
   - `test_intraday_static.py`：AST 禁止 `pro` 导入、`_cg`、顶层 provider + 5 项融合标签纯函数。
6. **补文档/小队资产**：AGENTS.md、docs/agent-squad、Issue/PR 模板、任务目录。
7. **验证**：ruff + 8 个测试 + import + YAML 解析；独立 verifier 复跑；reviewer 评审。
8. **提交**：本地分支提交，不 push、不合并；等待人类 G6。

## 测试策略

- 纯函数测试：不依赖 DB/token，CI 必跑；
- AST 静态测试：不执行 intraday，避免网络/Tushare 依赖；
- 全量回归：基线 75 项、最终 93 项；确认没有影响既有测试；
- 黄金基线：无数据/token 时 skip，由人类在完整环境补跑。

## 回滚

- 单提交回滚：`git revert <sha>`；
- 若只需临时恢复 CI：把 `pyproject.toml` 的 `"F821"` 移除并回退 CI 注释；
- 不涉及数据迁移，无 DB 回滚。

## 时间盒

- 代码修复：0.5 天
- 测试/文档：0.5 天
- 独立验证/评审：0.5 天
- 超出 2 天未闭环 → 升级人类重新定范围。

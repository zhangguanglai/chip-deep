# TASK-0001 验收标准

> 每条 AC 必须有命令与证据；无命令的验收视为未验收。
> 环境：仓库根 `D:\MyWorkspace\chip-deep`，分支 `ai/task-0001-fix-f821`，Python 3.12。

## AC-1 F821 清零

```bash
python -m ruff check . --select F821 --no-cache
```

预期：`All checks passed!`，退出码 0。

## AC-2 全量 lint 通过

```bash
python -m ruff check . --no-cache
```

预期：退出码 0；`pyproject.toml` 的 `select` 包含 `"F821"`。

## AC-3 结构方向映射

```bash
python tests/test_struct_direction.py -v
```

预期：`Ran 9 tests ... OK`；覆盖 8 类 struct、未知值、弱信号（<=3★）降级、强信号保持、down 不降级；另含 2 项无依赖的 AST 源码守卫。

## AC-4 盘中模块静态契约

```bash
python tests/test_intraday_static.py -v
```

预期：`Ran 9 tests ... OK`；4 项 AST 契约（禁止从 core 导入 `pro`、禁止引用 `_cg`、要求导入 `get_provider`、禁止顶层构造 provider）+ 5 项 `fused_signal` 纯函数规则。

## AC-5 盘中模块可导入

```bash
python -c "import chipdeep.apps.intraday; print('OK')"
```

预期：输出 `OK`，退出码 0。

## AC-6 回归测试全绿

```bash
python tests/test_guards.py -v
python tests/test_data_safety.py -v
python tests/test_static.py -v
python tests/test_star_rules.py -v
python tests/test_contract.py -v
python tests/test_golden.py -v
python tests/test_struct_direction.py -v
python tests/test_intraday_static.py -v
```

预期：93 项全 OK；其中 guards 21 / data_safety 13 / static 13 / star_rules 20 /
struct_direction 9 / intraday_static 9 全过；contract 6 项（2 skip）、golden 2 项（2 skip）
——skip 理由为无 DB/token，属预期。

## AC-7 范围与冻结约束

```bash
git diff --name-only main..HEAD
git diff main..HEAD -- chipdeep/engine/core.py chipdeep/apps/intraday.py chipdeep/primitives/intraday_signal.py
```

预期：

- 不出现 `data/`、`.env`、`*.db`；
- 不出现 `base_stars` 规则改动；
- `core.py` 只新增 `STRUCT_DIRECTION` + 修复 `get_struct_direction`；
- `intraday.py` 只改 provider 获取、删除 `_cg` 死代码并调用纯函数；
- 新增 `chipdeep/primitives/intraday_signal.py`，规则与原内联代码一致。

## AC-8 文档与小队资产

```bash
python -c "import yaml; docs=list(yaml.safe_load_all(open('docs/agent-squad/agentteams-dsh-chipdeep.yaml', encoding='utf-8'))); print(len(docs))"
```

预期：7 个文档；5 Worker + 1 Team + 1 Human；Team 5 成员且恰好 1 个 `team_leader`。

## 证据归档

- `test-report.md`：AC-1..AC-8 的命令、退出码、关键输出、结论；
- `review.md`：独立评审结论；
- `result.md`：变更摘要、提交、剩余风险、下一步。

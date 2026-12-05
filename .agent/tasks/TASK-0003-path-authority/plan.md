# TASK-0003 实施计划（G2）

## 变更目标

只补路径 API 与回归守卫，不改业务行为：

1. `chipdeep/paths.py`：新增 `TECH_DB = pool_db('tech')`、`MEDICAL_DB = pool_db('medical')`；
   `RAW_DB` / `DATA_DIR` / `CONFIG_TOML` / `pool_db()` 语义不变。
2. `tests/test_path_authority.py`（新增）：锁定路径常量与 4 个兼容入口的跨 cwd `--help`。
3. `docs/agent-squad/backlog.md`：只更新 TASK-0003 的状态与证据路径。
4. `.agent/tasks/TASK-0003-path-authority/`：本任务证据（`plan` / `progress` / `test-report` / `result`）。

## 影响面

| 文件 | 类型 | 说明 |
|:--|:--|:--|
| `chipdeep/paths.py` | 改 | 纯新增两个模块级常量，无既有调用方被迫改写 |
| `tests/test_path_authority.py` | 新增 | 见下"新增文件理由" |
| `docs/agent-squad/backlog.md` | 改 | 仅 TASK-0003 段落 |

不改 `chipdeep/storage/db.py`、`chipdeep/config/*`、`base_stars()`、`data/`、部署文件。

### 新增文件理由

`tests/test_path_authority.py` 是 spec 目标 2 明确要求的回归守卫：既有
`tests/test_guards.py` 只做 AST 静态检查（禁止 `__file__`），无法证明"入口在任意 cwd
可启动"和"路径常量落在 `DATA_DIR`"。新文件提供**动态**证据，不新增第三方依赖。

## 设计要点

- 常量写在 `pool_db()` 定义之后，直接复用同一函数，避免第二次拼接字符串产生漂移。
- 测试自举 `sys.path`（与既有 `tests/test_guards.py` 相同），支持
  `python tests/test_path_authority.py -v` 直接运行，不依赖 PYTHONPATH 或 pytest。
- 入口检查用 `subprocess` + `sys.executable`，每个入口在**仓库根**与
  **临时 cwd**（`PYTHONPATH=仓库根`）各跑一次 `--help`。
- 无第三方依赖的 CI 环境：只对 `requirements.txt` 中的第三方包缺失
  （`numpy`/`toml`/`tushare` 等）显式 `skipTest` 并写明原因；项目内部模块缺失或其它
  异常仍判失败，不允许 skip 掩盖真实回归。

## 测试策略

1. 先复现基线：`python run_daily.py --help` 在无依赖环境返回 1（缺 `numpy`），见
   `test-report.md`；证明入口确实尚未被动态守卫覆盖。
2. 用隔离 venv（`numpy` + `toml`）复跑 4 个入口，两条 cwd 均返回 0。
3. `tests/test_path_authority.py -v` 全绿；无依赖环境仅入口子用例显式 skip。
4. 回归门禁：`ruff check . --no-cache`、`test_guards.py`、`test_static.py`、9 个测试文件。
5. 特别守住 `tests/test_guards.py`：不删除/弱化其断言，`MAX_ANNOTATED_SILENT` 保持 9。

## 回滚

单个 `git revert <commit>` 即可；两个新常量无历史调用方，`paths.py` 的删除不会
改变既有代码路径。证据文件随提交一起回滚。

## 提交计划

- 实现提交：`chipdeep/paths.py` + `tests/test_path_authority.py`。
- 证据提交：backlog 状态 + `.agent/tasks/TASK-0003-path-authority/` 证据。
- 不 push、不合并、不打 tag。

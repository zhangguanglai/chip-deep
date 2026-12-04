# TASK-0003 路径权威与兼容入口收敛

## 背景

v3.0.0 已把路径推导收口到 `chipdeep/paths.py`，但 `paths.py` 只暴露 `RAW_DB` 与 `pool_db()`，没有
`TECH_DB` / `MEDICAL_DB` 常量；兼容入口（`run_daily.py` 等）仍各自用 `__file__` 推导仓库根，缺少
跨 cwd 的回归测试。本任务补齐路径 API 和回归守卫，不改变业务行为。

## 目标

1. 在 `chipdeep/paths.py` 增加：
   - `TECH_DB = pool_db('tech')`
   - `MEDICAL_DB = pool_db('medical')`
   保持 `RAW_DB`、`DATA_DIR`、`CONFIG_TOML`、`pool_db()` 现有语义不变。
2. 新增 `tests/test_path_authority.py`，至少覆盖：
   - `paths.ROOT` 是仓库根（存在 `pyproject.toml` 与 `README.md`）；
   - `RAW_DB`、`TECH_DB`、`MEDICAL_DB` 都在 `DATA_DIR` 下且文件名正确；
   - `pool_db('tech') == TECH_DB`、`pool_db('medical') == MEDICAL_DB`；
   - 从仓库根与一个临时 cwd（设置 `PYTHONPATH`）分别执行
     `python run_daily.py --help`、`python backtest_guard.py --help`、
     `python capacity_check.py --help`、`python verify_data_quality.py --help`，
     返回码 0 且 stderr 不含 `Traceback`。
3. 更新 `docs/agent-squad/backlog.md` 的 TASK-0003 状态与证据路径（只改状态/证据，不改其他任务）。
4. 写任务证据：`.agent/tasks/TASK-0003-path-authority/{spec,acceptance,plan,test-report,result}.md`。

## 非目标

- 不移动 `data/` 实际文件，不改部署目录、Dockerfile、CI 部署流程。
- 不改 `base_stars()`、信号结论、数据库 schema。
- 不重构根目录兼容入口的实现方式（它们已是薄 wrapper）。
- 不新增第三方依赖。

## 约束

- 只允许修改：`chipdeep/paths.py`、`tests/test_path_authority.py`、
  `docs/agent-squad/backlog.md`、`.agent/tasks/TASK-0003-path-authority/`。
- 不修改 `chipdeep/storage/db.py` 等其他模块；它们已经走 `paths`。
- 不 push、不合并、不发布；只提交到 `ai/task-0003-path-authority` 分支。
- 不得删除/弱化 `tests/test_guards.py` 的既有断言。

## 交付

- 分支 `ai/task-0003-path-authority` 上的一个实现提交（可含一个证据提交）。
- 任务目录中的 `test-report.md` 必须包含命令、返回码、关键输出。

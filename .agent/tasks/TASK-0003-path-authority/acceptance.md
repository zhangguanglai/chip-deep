# TASK-0003 验收标准

- [ ] AC-1 `chipdeep/paths.py` 新增 `TECH_DB`、`MEDICAL_DB`，值为 `pool_db('tech')`、`pool_db('medical')`。
- [ ] AC-2 `tests/test_path_authority.py` 存在，至少 6 个测试方法，覆盖路径常量、`pool_db` 等价、4 个入口 × 2 个 cwd 的 `--help`。
- [ ] AC-3 `python tests/test_path_authority.py -v` 全绿；无数据/无 token 时不 skip 路径断言（入口 `--help` 允许因缺 tushare 跳过并明确说明）。
- [ ] AC-4 `python tests/test_guards.py -v` 仍全绿，`MAX_ANNOTATED_SILENT` 未上调。
- [ ] AC-5 `python tests/test_static.py -v` 全绿。
- [ ] AC-6 `python -m ruff check . --no-cache` 0 error。
- [ ] AC-7 `git diff --stat a802844..HEAD` 仅包含允许文件；无 `data/`、`.env`、`*.db`、`chipdeep/engine/`、`chipdeep/primitives/` 改动。
- [ ] AC-8 从仓库根执行 `python run_daily.py --help`、`python backtest_guard.py --help`、`python capacity_check.py --help`、`python verify_data_quality.py --help` 均返回 0。
- [ ] AC-9 任务目录含 `test-report.md`、`result.md`；`result.md` 写明 commit hash、测试命令、diff 摘要。

## 验证命令

```bash
python tests/test_path_authority.py -v
python tests/test_guards.py -v
python tests/test_static.py -v
python -m ruff check . --no-cache
git diff --stat a802844..HEAD
```

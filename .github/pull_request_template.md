## 任务

- Task ID：`TASK-____`
- 任务目录：`.agent/tasks/TASK-____/`
- 关联 Issue：#

## 变更

<!-- 一句话说明改了什么；列出关键文件 -->

## 验收证据

<!-- 逐条对应 acceptance.md；贴命令 + 关键输出，不要只写“已测试” -->

```text
$ python tests/test_struct_direction.py -v
Ran 7 tests ... OK
```

## 风险与回滚

- 风险：
- 回滚：revert 本 PR / 恢复上一镜像 tag

## 门禁

- [ ] 未修改 `data/`、`.env`、`*.db`
- [ ] 未修改 `base_stars()` 或历史结论
- [ ] `ruff check .` 通过（含 F821）
- [ ] 8 个测试文件通过（或按预期 skip）
- [ ] 新增/修改行为有测试
- [ ] 由人类合并；Agent 不 auto-merge

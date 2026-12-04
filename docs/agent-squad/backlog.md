# chip-deep Agent 小队任务池

> 原则：一任务一 PR；每任务 ≤3 个模块、≤400 行 diff；验收必须可执行。
> 状态：`todo` / `in_progress` / `submitted` / `verified` / `done` / `blocked`。

## TASK-0001 修复 F821 与盘中模块未定义名

- **状态**：verified（本地提交 `54d1813`，待人类 G6 合并）
- **范围**：
  - `chipdeep/apps/intraday.py`：`core.pro` → `get_provider()`；删除 `_cg` 死代码。
  - `chipdeep/engine/core.py`：补 `STRUCT_DIRECTION`，修复 `get_struct_direction()`。
  - `pyproject.toml` / `.github/workflows/ci.yml`：F821 纳入门禁。
  - 新增 `tests/test_struct_direction.py`、`tests/test_intraday_static.py`。
- **非目标**：不改 `base_stars()`、不改信号结论、不碰数据。
- **验收**：
  - `python -m ruff check . --select F821 --no-cache` → 0 error
  - `python tests/test_struct_direction.py -v` → 9 passed
  - `python tests/test_intraday_static.py -v` → 9 passed
  - `python -c "import chipdeep.apps.intraday"` → OK
  - 8 个测试文件全绿
- **证据**：`.agent/tasks/TASK-0001-fix-f821/`

## TASK-0002 清理静默异常与吞错

- **状态**：todo
- **范围**：`except Exception: pass` / `except Exception:  # noqa: BLE001` 逐处审计；
  能记录日志的改为 `log.warning`，能收窄的收窄，必须保留的补注释与测试。
- **非目标**：不改变失败时的业务降级行为（如新浪行情回退）。
- **验收**：
  - `python tests/test_guards.py -v` 通过，且 `MAX_ANNOTATED_SILENT` 不上调；
  - 每处保留的静默异常有“为什么安全”的注释；
  - 新增 1 个失败路径测试（可用 monkeypatch，不依赖网络）。

## TASK-0003 路径权威与兼容入口收敛

- **状态**：submitted（本地提交 `4b6fbc5`，待人类 G6 合并）
- **范围**：检查 `chipdeep/paths.py` 之外是否仍有 `os.path.dirname(__file__)` / 相对 `data/`；
  统一 `RAW_DB` / `TECH_DB` / `MEDICAL_DB`；兼容入口只做薄 wrapper。
- **非目标**：不移动 `data/` 实际文件；不改部署目录。
- **验收**：
  - `python tests/test_guards.py -v` 路径规则通过；
  - `rg "dirname\\(__file__\\)|data/" chipdeep` 无新增违规；
  - 从仓库根与临时 cwd（`PYTHONPATH=仓库根`）跑 4 个兼容入口 `--help` 均返回 0。
- **证据**：`.agent/tasks/TASK-0003-path-authority/`（`test-report.md` 含命令、返回码、关键输出）

## TASK-0004 数据质量门禁接入 CI（无数据 skip）

- **状态**：todo
- **范围**：把 `verify_data_quality.py` 的只读检查拆出可离线运行的部分；
  CI 无 DB 时明确 skip，有 DB 时失败即红；不写入数据。
- **非目标**：不修复数据、不重建标签、不下载行情。
- **验收**：
  - 新增测试在无 `data/*.db` 时 skip，有 fixture DB 时通过；
  - CI 增加该测试步骤；
  - 失败输出包含表名/列名/期望值。

## TASK-0005 部署脚本幂等与回滚演练

- **状态**：todo
- **范围**：`scripts/deploy.sh`、`scripts/vm_bootstrap.sh`、`docker-compose.yml`；
  检查重复执行、失败回滚、健康检查超时、环境变量来源。
- **非目标**：不实际部署生产；不改 systemd 单元语义。
- **验收**：
  - 在临时容器/VM 连续执行两次部署脚本均成功；
  - 人为让健康检查失败，确认回滚到上一镜像；
  - Runbook 增加“回滚演练”记录模板。

## TASK-0006 文档一致性与交接包

- **状态**：todo
- **范围**：README 测试数/目录树、`architecture.md` 过期标记、`docs/devops/` 命令、
  Agent 小队入口链接。
- **非目标**：不改历史分析结论。
- **验收**：
  - README 中测试数量与实际一致；
  - `architecture.md` 顶部明确“历史文档，以代码为准”；
  - 所有文档内命令可复制执行（无失效路径）。

## 任务拆分规则

- 超过 3 个模块 / 400 行 diff / 需要改数据或信号规则 → 必须拆任务或升级人类。
- 任务依赖用 `depends_on` 写在 `spec.md`；Leader 只派发依赖已满足的节点。
- 同一文件被两个任务同时修改时，串行执行，不并行。
- 任何“顺手重构”都必须回到 G1 重新定义验收，不允许夹带。

## 建议排期

| 周 | 任务 | 目标 |
|:--|:--|:--|
| W1 | TASK-0001 + 平台冒烟 | 单闭环跑通 |
| W2 | TASK-0002 + TASK-0006 | 可观测性与文档 |
| W3 | TASK-0003 | 路径/部署一致性 |
| W4 | TASK-0004 | 数据门禁 |
| W5 | TASK-0005 | 发布安全 |

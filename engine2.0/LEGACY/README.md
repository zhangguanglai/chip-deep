# LEGACY — 历史脚本归档

本目录保存**已退役的一次性脚本**，仅作历史追溯，**不应直接运行**。

## 为什么不直接删除

它们记录了系统演进过程中的问题与修法（数据补丁、池重建、字段回填等），对复盘有价值。
如需运行，请注意：脚本内的路径假设（如 `data/flywheel.db`）已随架构演进失效。

## 归档清单

### 一次性数据修复
| 文件 | 用途 |
|:--|:--|
| `fix_gen_batch.py` / `fix_get_bt.py` | 批量报告 & 回测读取修复 |
| `fix_p1_density.py` / `fix_p3_turnover.py` | 信号密度 / 换手率字段修复 |
| `fix_report.py` / `fix_verify.py` | 报告与校验修复 |
| `fill_gaps.py` / `fill_d1_5d_complete.py` | 历史缺口填充（早期） |
| `patch_data.py` | 数据打补丁（早期） |
| `emergency_rebuild.py` | 应急重建 |
| `backfill_d1_5d.py` | D1_5d 字段回填 |
| `rebuild_med_traj.py` | 医疗池轨迹重建 |

### 医疗池早期建设
| 文件 | 用途 |
|:--|:--|
| `rebuild_medical.py` / `rebuild_med_full.py` | 医疗池整体重建 |
| `batch_fill_medical.py` / `_fill_one_medical.py` | 医疗池批量/单只填充 |
| `download_med_chips.py` | 医疗池筹码下载（已被统一缓存层取代） |

### 更早期入口
| 文件 | 用途 |
|:--|:--|
| `run_flywheel_daily.py` / `run_medical.py` | v2.5 之前的每日入口（现统一为 `run_daily.py`） |

> 当前的回填工具请使用 `../backfill_tech_gaps.py`（已支持 52 列 schema）。

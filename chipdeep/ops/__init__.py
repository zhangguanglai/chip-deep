"""chipdeep.ops —— 运维工具包（健康检查 / 告警 / 备份）。

设计原则：
  * 仅依赖标准库（sqlite3 / urllib / hmac / shutil / tomllib），不依赖 pandas/tushare，
    以便在最小环境（CI / 新容器）下也能运行；
  * 所有 DB 路径从 chipdeep.paths 取（唯一路径权威），不自行推导；
  * 不修改业务数据，全部只读（backup 除外，且仅写入 backups/ 目录）。
"""

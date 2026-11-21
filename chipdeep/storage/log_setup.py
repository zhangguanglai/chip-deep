"""统一日志 —— v2.9 引入

目的
----
1. **解决 Windows 下的编码陷阱**：本项目多次踩到 print 中文导致的
   `UnicodeEncodeError` 与 `I/O operation on closed file`；
2. **让「用户输出」与「诊断信息」分工**：
     - 面向用户的结果摘要 -> 继续用 `print`（保持简洁、可被脚本解析）
     - 进度 / 警告 / 错误    -> 用 `logger`（带级别，可关闭、可落盘）

用法
----
    from chipdeep.storage.log_setup import get_logger
    log = get_logger(__name__)
    log.info("..."); log.warning("..."); log.error("...")

环境变量
--------
    CHIPDEEP_LOG_LEVEL = DEBUG | INFO | WARNING | ERROR | CRITICAL   (默认 INFO)
    CHIPDEEP_LOG_FILE  = 可选；设置后额外写入该文件（UTF-8）

说明
----
与 `config.toml` 的 `[logging]` 章节**无关**（该章节当前不被代码读取，见 config.toml 头部说明）。
"""
import logging
import os
import sys

_FORMAT = "%(asctime)s %(levelname)-7s %(name)s | %(message)s"
_DATE = "%H:%M:%S"
_ROOT_NAME = "chipdeep"

_configured = False

def ensure_stdout_utf8():
    """Windows 控制台默认 GBK；中文日志会抛 UnicodeEncodeError。

    这是**唯一**的 stdout 编码修复方式。禁止再用
    `sys.stdout = io.TextIOWrapper(sys.stdout.buffer, ...)`（见 P0-4：
    第二次包装会在前一个 wrapper 被 GC 时抛 "I/O operation on closed file"）。
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:          # noqa: BLE001 - 某些环境（如重定向）不支持 reconfigure
            pass


# 私有别名（向后兼容旧引用）
_ensure_stdout_utf8 = ensure_stdout_utf8

def setup(level=None, logfile=None):
    """幂等地初始化 chipdeep 根 logger（可重复调用）。"""
    global _configured
    root = logging.getLogger(_ROOT_NAME)
    if _configured:
        return root

    _ensure_stdout_utf8()

    lvl_name = (level or os.environ.get("CHIPDEEP_LOG_LEVEL") or "INFO").upper()
    root.setLevel(getattr(logging, lvl_name, logging.INFO))
    fmt = logging.Formatter(_FORMAT, _DATE)

    sh = logging.StreamHandler(sys.stderr)
    sh.setFormatter(fmt)
    root.addHandler(sh)

    path = logfile or os.environ.get("CHIPDEEP_LOG_FILE")
    if path:
        fh = logging.FileHandler(path, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)

    root.propagate = False
    _configured = True
    return root

def get_logger(name=_ROOT_NAME):
    """取一个挂在本项目根 logger 下的子 logger。"""
    root = setup()
    if name in (_ROOT_NAME, "__main__", ""):
        return root
    return root.getChild(name.split(".")[-1])

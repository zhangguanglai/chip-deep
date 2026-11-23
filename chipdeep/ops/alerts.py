"""飞书机器人告警 —— 仅标准库（urllib / hmac / hashlib / base64）。

环境变量：
  FEISHU_WEBHOOK  飞书自定义机器人 webhook URL（必填，否则不发送）
  FEISHU_SECRET   机器人签名密钥（开启签名校验时填；可空）

设计：任何情况下不抛异常——告警失败不应中断主流程（扫描/部署）。
未配置 webhook 时打印提示并返回 False。

用法::

    from chipdeep.ops import alerts
    alerts.send_scan_result("all", "20261121", written=156, errors=2, skipped=30)
    alerts.send_alert("磁盘告警", "warn", "数据盘 92%")
    alerts.send_deploy("ok", "3.0.0", "commit abc123")

    python -m chipdeep.ops.alerts --test        # 连通性测试
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.request

_TIMEOUT = 10


def _webhook() -> str:
    return os.environ.get("FEISHU_WEBHOOK", "").strip()


def _secret() -> str:
    return os.environ.get("FEISHU_SECRET", "").strip()


def _sign() -> dict:
    """开启签名校验时返回 {timestamp, sign}；未配置 secret 返回 {}。"""
    sec = _secret()
    if not sec:
        return {}
    ts = str(int(time.time()))
    string_to_sign = "%s\n%s" % (ts, sec)
    hmac_code = hmac.new(string_to_sign.encode("utf-8"), digestmod=hashlib.sha256).digest()
    sign = base64.b64encode(hmac_code).decode("utf-8")
    return {"timestamp": ts, "sign": sign}


def _post(payload: dict) -> tuple[bool, str]:
    url = _webhook()
    if not url:
        return False, "FEISHU_WEBHOOK 未配置，跳过告警"
    try:
        body = json.dumps(dict(payload), ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                data = json.loads(raw)
                # 飞书返回 {"code":0,"msg":"success"} 或 {"StatusCode":0,...}
                ok = data.get("code", -1) == 0 or data.get("StatusCode", -1) == 0
                return ok, raw[:200]
            except ValueError:
                return resp.status == 200, raw[:200]
    except urllib.error.HTTPError as e:
        return False, "HTTP %s: %s" % (e.code, e.read()[:120].decode("utf-8", "replace"))
    except Exception as e:  # noqa: BLE001
        return False, "发送失败: %s" % e


def _text_payload(text: str) -> dict:
    p = {"msg_type": "text", "content": {"text": text}}
    p.update(_sign())
    return p


def send_text(text: str) -> bool:
    ok, _ = _post(_text_payload(text))
    return ok


def send_alert(title: str, level: str = "info", text: str = "") -> bool:
    """level: info | warn | critical"""
    icon = {"info": "ℹ️", "warn": "⚠️", "critical": "🚨"}.get(level, "•")
    body = "%s【%s】%s\n%s" % (icon, level.upper(), title, text) if text else "%s【%s】%s" % (icon, level.upper(), title)
    return send_text(body)


def send_scan_result(pool: str, date: str, written: int, errors: int,
                     skipped: int = 0, extra: str = "") -> bool:
    icon = "✅" if errors == 0 and written > 0 else "⚠️"
    lines = [
        "%s chip-deep 扫描完成" % icon,
        "池: %s  日期: %s" % (pool, date),
        "写入信号: %d  0★跳过: %d  失败: %d" % (written, skipped, errors),
    ]
    if extra:
        lines.append(extra)
    if errors:
        lines.append("⚠️ 有 %d 只标的分析失败，请查日志" % errors)
    return send_text("\n".join(lines))


def _deploy_text(status: str, version: str = "", detail: str = "") -> str:
    icon = "✅" if status == "ok" else "🚨"
    lines = ["%s chip-deep 部署%s" % (icon, "成功" if status == "ok" else "失败")]
    if version:
        lines.append("版本: %s" % version)
    if detail:
        lines.append(detail)
    return "\n".join(lines)


def send_deploy(status: str, version: str = "", detail: str = "") -> bool:
    ok, _ = _post(_text_payload(_deploy_text(status, version, detail)))
    return ok


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="飞书告警工具")
    ap.add_argument("--test", action="store_true", help="发送一条测试消息验证连通性")
    ap.add_argument("--text", default=None, help="发送指定文本")
    ap.add_argument("--deploy", choices=["ok", "fail"], default=None,
                    help="发送部署结果通知（ok/fail）")
    ap.add_argument("--version", default="", help="版本号或提交 SHA")
    ap.add_argument("--detail", default="", help="附加详情（支持多行）")
    args = ap.parse_args(argv)
    if args.test:
        ok, msg = _post(_text_payload("chip-deep 告警通道测试 ✅ 如果你看到这条消息，说明飞书 webhook 配置成功。"))
        print("连通性: %s — %s" % ("成功" if ok else "失败", msg))
        return 0 if ok else 1
    if args.text is not None:
        ok = send_text(args.text)
        return 0 if ok else 1
    if args.deploy:
        ok, msg = _post(_text_payload(_deploy_text(
            "ok" if args.deploy == "ok" else "fail", args.version, args.detail)))
        print("deploy notify: %s — %s" % ("成功" if ok else "失败", msg))
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())

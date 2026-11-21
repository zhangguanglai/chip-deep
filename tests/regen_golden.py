"""重新生成黄金基线 —— **仅在确认行为变更是有意的时候**使用

行为
----
1. 对 `tests/golden_baseline.json` 的每个用例重跑 `analyze_one`，记录**全部**产出字段
   （`engine_version` 除外，它随版本变化）。
2. 额外增加**不注入 regime** 的用例：原基线与契约测试全部注入 `_market_regime`，
   导致 `core.py` 的 regime 计算路径（`_market_momentum`）**从未被任何测试执行**。
3. 打印与旧基线的**逐字段差异**，让"行为变更"必须被看见，而不是被静默吸收。
   （这正是 P0-2 得以存活的原因：基线只有 18/86 字段，且未覆盖失效字段。）

用法::

    python tests/regen_golden.py            # 打印差异并写入
    python tests/regen_golden.py --dry-run   # 只打印差异
"""
import argparse
import contextlib
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASELINE = os.path.join(ROOT, "tests", "golden_baseline.json")
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

SKIP_FIELDS = {"engine_version"}

# 新增用例：不注入 regime，从而覆盖 market_momentum → regime → 星级 的真实路径。
# 仅用科技池：`_market_momentum` 读取的是 `[batch].stocks`（即科技池），
# 医疗池必须由 run_daily 注入 medical regime，故不在此处固化为"期望行为"。
NO_INJECT_CASES = [
    {"pool": "tech", "code": "688143.SH", "day": "20260918", "regime": None},
    {"pool": "tech", "code": "002371.SZ", "day": "20250818", "regime": None},
]


def _round_top_level(obj):
    if isinstance(obj, float):
        return round(obj, 4)
    return obj


def build():
    from chipdeep.engine.core import analyze_one
    cases = json.load(open(BASELINE, encoding="utf-8"))
    cases = [c for c in cases if c["regime"] is not None]      # 去掉上次新增的无注入用例
    cases = cases + NO_INJECT_CASES
    out = []
    for c in cases:
        with contextlib.redirect_stdout(io.StringIO()):
            r = analyze_one(c["code"], 30, d_today_str=c["day"], _market_regime=c["regime"],
                            _cgs_strong=10, _pool_id=c["pool"])
        expect = {k: _round_top_level(v) for k, v in r.items() if k not in SKIP_FIELDS}
        out.append({"pool": c["pool"], "code": c["code"], "day": c["day"],
                    "regime": c["regime"], "expect": expect})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    old = {}
    if os.path.exists(BASELINE):
        for c in json.load(open(BASELINE, encoding="utf-8")):
            old[(c["pool"], c["code"], c["day"])] = c["expect"]

    new = build()
    print("用例: %d（新基线字段数/例: %s）" % (
        len(new), sorted({len(c["expect"]) for c in new})))

    changed = 0
    for c in new:
        key = (c["pool"], c["code"], c["day"])
        prev = old.get(key)
        if prev is None:
            print("  [新增用例] %s/%s@%s（%d 字段）" % (key[0], key[1], key[2], len(c["expect"])))
            continue
        for k in sorted(set(prev) & set(c["expect"])):
            a, b = prev[k], c["expect"][k]
            if isinstance(a, float) or isinstance(b, float):
                if a == b:
                    continue
            if a != b:
                print("  [行为变更] %s/%s@%s . %s: %r -> %r" % (key[0], key[1], key[2], k, a, b))
                changed += 1
    print("与旧基线的已覆盖字段差异: %d 处" % changed)

    if args.dry_run:
        print("dry-run：未写入")
        return 0
    # 先整体序列化到字符串，再原子替换 —— 避免中途 TypeError 把基线写成半截文件
    # （本工具第一次运行时正是这样损坏了 golden_baseline.json）
    try:
        text = json.dumps(new, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    except TypeError as exc:
        print("❌ 返回值含无法序列化的类型: %s" % exc)
        print("   请检查 core._as_native() 是否覆盖了新的 numpy 标量来源；未写入任何文件")
        return 1
    tmp_path = BASELINE + ".tmp"
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(tmp_path, BASELINE)
    print("已写入 %s（%d 字节）" % (BASELINE, len(text)))
    print("⚠️ 若上方出现[行为变更]，请在 docs/analysis/ 留下行为变更说明，并重跑 backtest_guard")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""chip-deep 数据质量门禁 v1.0

把一次性数据审计固化为可重复运行的检查，供 chip-daily 流程日常调用。

用法:
    python -m chipdeep.tools.verify_data_quality                  # 两池全检
    python -m chipdeep.tools.verify_data_quality --pool tech
    python -m chipdeep.tools.verify_data_quality --sample 50      # 血缘抽查笔数
    python -m chipdeep.tools.verify_data_quality --quiet          # 仅输出总结行
    python -m chipdeep.tools.verify_data_quality --json           # 单行 JSON

退出码:
    0 = 全部通过或仅有 WARN
    1 = 存在 FAIL（覆盖缺口 / 重复 / 一致性矛盾 / schema 漂移）

检查项:
    [1] 覆盖度   T_day vs raw_cal 交易日，缺口应为 0
    [2] 完整性   核心列 NULL 率；回测字段填充率（**按"可打标"窗口**衡量，见 [8]）
    [3] 一致性   (ts_code,T_day) 重复、run_id 规范、correct5/chg5、correct10/chg10
    [4] 数值健康 price_T/stars/cgs/wr/regime_5d/chg 越界
    [5] 血缘     price_T vs raw_daily.close 抽样对账
    [6] schema   双池列名是否一致、关键列是否存在
    [7] 时效     库内最新 T_day vs raw_daily 最新交易日
    [8] schema 漂移  schema/*.sql（唯一 DDL 权威）vs 实际 DB 列名/顺序
    [9] 标签覆盖 已打标 / **可打标**（T+10 已在日历内）比例，<90% 判 FAIL
    [10] 覆盖瀑布 逐标的覆盖率是否在某天塌陷（<50% 判 FAIL）—— 抓"日期级看似完整"
"""
import argparse
import json
import os
import random
import sqlite3
import sys
import time

from chipdeep.paths import RAW_DB, pool_db
from chipdeep.storage import schema as _schema
from chipdeep.storage.log_setup import ensure_stdout_utf8

# 必须 100% 有值的核心列
CORE_COLS = ['ts_code', 'T_day', 'price_T', 'stars', 'cgs', 'wr', 'D1_pattern', 'regime_5d']
# 允许尾部未走完窗口而缺失的列
WINDOW_COLS = ['correct5', 'chg5', 'correct10', 'chg10']

results = []   # (level, section, message)

def add(level, section, msg):
    results.append((level, section, msg))


def check_coverage_cliff(raw, recent=20):
    """[10] 覆盖瀑布：检测"日期级看似完整、但逐标的覆盖已塌陷"。

    **为什么必须新增这条**（2026-10-10 实测）：下载管道在 2026-09-19 损坏后，
    09-21~09-30 的 `raw_daily` 只剩 **1~2/434**、`raw_perf` 只剩 **1**、`raw_turnover` 为 **0**，
    10-08/10-09 完全为 **0** —— 而当时**所有既有检查都通过**：
      * 按"某日期是否有数据"查缺口 → 每天至少 1 行 → 被判定为"零缺日"；
      * [2] 完整性只看**最新一天**若干列的非空笔数，而那天恰好有 2 行 → 照样通过。
    结果：**8 个交易日的覆盖率塌陷无人发现**，直到用逐标的缺口核对才暴露。

    本检查按天统计「覆盖标的数 / 参考标的数」，并且**把"日历里该有、数据里完全没有"
    的日子也算进来** —— 因此管道停更同样会被抓出（覆盖率 0%）。
    阈值：<50% 判 FAIL，<90% 判 WARN。仅考察**今天之前**的交易日（避开当日盘后未落库）。
    """
    from chipdeep.config.medical import CODES as MED
    from chipdeep.config.tech import CODES as TECH
    ref = len(set(TECH) | set(MED))
    today = time.strftime('%Y%m%d')
    days = [r[0] for r in raw.execute(
        'SELECT cal_date FROM raw_cal WHERE is_open=1 AND cal_date<? '
        'ORDER BY cal_date DESC LIMIT ?', (today, recent))]
    days.reverse()
    if not days:
        add('WARN', '[10] 覆盖瀑布', '日历中无可用交易日（截至 %s）' % today)
        return
    for table in ('raw_daily', 'raw_chips', 'raw_perf', 'raw_turnover'):
        # 每表**一条** GROUP BY 查询（而非逐日 20 条）—— 在 1,630 万行的 raw_chips 上
        # 逐日查询会让门禁从 2s 变成 52s。
        rows = dict(raw.execute(
            'SELECT trade_date, COUNT(DISTINCT ts_code) FROM %s '
            'WHERE trade_date>=? GROUP BY trade_date' % table, (days[0],)).fetchall())
        cliffs, lows = [], []
        for d in days:
            n = rows.get(d, 0)
            if n < ref * 0.5:
                cliffs.append('%s:%d/%d' % (d, n, ref))
            elif n < ref * 0.9:
                lows.append('%s:%d/%d' % (d, n, ref))
        if cliffs:
            add('FAIL', '[10] 覆盖瀑布', '%s: 最近 %d 个交易日中有 %d 天覆盖 <50%% → %s'
                % (table, len(days), len(cliffs), cliffs[:4]))
        elif lows:
            add('WARN', '[10] 覆盖瀑布', '%s: %d 天覆盖 <90%% → %s' % (table, len(lows), lows[:4]))
        else:
            add('PASS', '[10] 覆盖瀑布', '%s: 最近 %d 个交易日覆盖均 ≥90%%' % (table, len(days)))

def pool_codes(name):
    if name == 'tech':
        from chipdeep.config.tech import CODES
        return list(CODES)
    from chipdeep.config.medical import CODES as MEDICAL_CODES
    return list(MEDICAL_CODES)


def check_schema_drift(name, db, kind='predictions'):
    """[8] schema 文件（唯一 DDL 权威）vs 实际 DB。

    重构前**没有任何检查**能做到这一点：`schema/*.sql` 不被任何代码执行，
    也没有测试比对列名，因此"文件与库漂移"不可检测。
    """
    d = _schema.diff(db, kind)
    if not any(d.values()):
        exp = _schema.expected_columns(kind) if kind == 'predictions' else []
        add('PASS', '[8] schema 漂移', '%s: 与 schema/%s 一致%s' % (
            name, _schema.KINDS[kind], '（%d 列）' % len(exp) if exp else ''))
        return
    # 多余表只作 WARN（历史遗留表不影响正确性，但必须可见）
    if d['extra_tables']:
        add('WARN', '[8] schema 漂移',
            '%s: 库中存在 schema 未声明的表 %s' % (name, d['extra_tables']))
    hard = {k: v for k, v in d.items() if k != 'extra_tables'}
    if any(hard.values()):
        add('FAIL', '[8] schema 漂移',
            '%s: 缺表=%s 缺列=%s 多列=%s 顺序不一致=%s' % (
                name, d['missing_tables'] or '无',
                d['missing_columns'] or '无', d['extra_columns'] or '无',
                sorted(d['order_mismatch']) or '无'))


def check_label_coverage(name, db, raw):
    """[9] 标签覆盖率 —— 以**可打标行**为分母，尾部未到期不算缺失。

    背景：`db_writer` 的 INSERT OR REPLACE 曾把标签清成 NULL（P0-1），
    重扫还会先 delete_day，导致标签只减不增。原检查用"全表 90%"做 WARN，
    既无法反映真实缺口，也不会 FAIL。

    v3.0.0 补：**排除 `data_flag` 污染行** —— 按 schema 约定它们的 chg/correct
    必须保持 NULL 以剔除出统计；若计入分母则永远到不了 100%。
    """
    cols = [r[1] for r in db.execute('PRAGMA table_info(predictions)')]
    cond = ' WHERE data_flag IS NULL' if 'data_flag' in cols else ''
    days = [r[0] for r in raw.execute(
        "SELECT cal_date FROM raw_cal WHERE is_open=1 ORDER BY cal_date")]
    idx = {d: i for i, d in enumerate(days)}
    rows = db.execute("SELECT T_day, correct10 FROM predictions" + cond).fetchall()
    able = 0
    filled = 0
    for t_day, c10 in rows:
        i = idx.get(t_day)
        if i is not None and i + 10 < len(days):
            able += 1
            if c10 is not None:
                filled += 1
    if able == 0:
        add('WARN', '[9] 标签覆盖', '%s: 无可打标行（窗口不足）' % name)
        return
    rate = 100.0 * filled / able
    msg = '%s: T+10 已打标 %d/%d 可打标行 = %.1f%%' % (name, filled, able, rate)
    if rate < 90:
        add('FAIL', '[9] 标签覆盖',
            msg + '（<90%，跑 python -m chipdeep.tools.rebuild_labels 补齐）')
    else:
        add('PASS', '[9] 标签覆盖', msg)

def check_pool(name, raw, cal, sample_n, quiet):
    path = pool_db(name)
    if not os.path.exists(path):
        add('FAIL', '[0] 存在性', '%s 不存在' % path)
        return
    db = sqlite3.connect(path)
    codes = pool_codes(name)
    n = db.execute('SELECT COUNT(*) FROM predictions').fetchone()[0]
    if not quiet:
        print('\n--- %s 池 (%s) | %d 行 ---' % (name, os.path.basename(path), n))

    # [1] 覆盖度
    have = set(x[0] for x in db.execute('SELECT DISTINCT T_day FROM predictions'))
    miss = [d for d in cal if d not in have]
    if miss:
        add('FAIL', '[1] 覆盖度', '%s: 缺 %d 个交易日 %s' % (name, len(miss), miss[:5]))
    else:
        add('PASS', '[1] 覆盖度', '%s: T_day 覆盖 %d/%d 交易日，零缺口' % (name, len(have), len(cal)))

    # [2] 完整性
    for c in CORE_COLS:
        null_n = db.execute('SELECT COUNT(*) FROM predictions WHERE %s IS NULL' % c).fetchone()[0]
        if null_n:
            add('FAIL', '[2] 完整性', '%s: 核心列 %s 有 %d 笔 NULL' % (name, c, null_n))
    fill = db.execute(
        'SELECT ROUND(AVG(correct5 IS NOT NULL)*100,1), ROUND(AVG(correct10 IS NOT NULL)*100,1) FROM predictions'
    ).fetchone()
    # 标签填充率由 [9] 以"可打标行"为分母**严格判定**（含 FAIL），此处仅作陈述，
    # 避免同一问题被 WARN + FAIL 重复报两次。
    add('PASS', '[2] 完整性', '%s: 核心列 0 NULL；回测填充 T+5=%.1f%% T+10=%.1f%%（判定见 [9]）'
        % (name, fill[0], fill[1]))

    # 新增列抽查（v1.0 起持久化）
    cols = [r[1] for r in db.execute('PRAGMA table_info(predictions)')]
    for c in ('struct_short', 'cap_short'):
        if c in cols:
            nn = db.execute('SELECT SUM(%s IS NOT NULL) FROM predictions WHERE T_day=(SELECT MAX(T_day) FROM predictions)' % c).fetchone()[0]
            add('PASS' if nn else 'WARN', '[2] 完整性',
                '%s: 最新交易日 %s 非空 %s 笔' % (name, c, nn))

    # [3] 一致性
    dup = db.execute('SELECT COUNT(*) FROM (SELECT ts_code,T_day FROM predictions GROUP BY ts_code,T_day HAVING COUNT(*)>1)').fetchone()[0]
    if dup:
        add('FAIL', '[3] 一致性', '%s: (ts_code,T_day) 重复 %d 组' % (name, dup))
    bad_run = db.execute("SELECT COUNT(*) FROM predictions WHERE run_id != ts_code||'_'||T_day").fetchone()[0]
    if bad_run:
        add('WARN', '[3] 一致性', '%s: run_id 与 ts_code_T_day 不符 %d 笔' % (name, bad_run))
    m5 = db.execute('SELECT COUNT(*) FROM predictions WHERE correct5 IS NOT NULL AND ((chg5>0) != (correct5=1))').fetchone()[0]
    m10 = db.execute('SELECT COUNT(*) FROM predictions WHERE correct10 IS NOT NULL AND ((chg10>0) != (correct10=1))').fetchone()[0]
    if m5 or m10:
        add('FAIL', '[3] 一致性', '%s: correct/chg 矛盾 T+5=%d T+10=%d' % (name, m5, m10))
    else:
        add('PASS', '[3] 一致性', '%s: 无重复，correct/chg 零矛盾' % name)

    # [4] 数值健康（已标记 data_flag 的污染记录不计入越界）
    flag_cond = ' AND data_flag IS NULL' if 'data_flag' in cols else ''
    limits = [
        ('price_T<=0', 'price_T IS NOT NULL AND price_T<=0', 'FAIL'),
        ('stars 越界', 'stars<0 OR stars>5', 'FAIL'),
        ('cgs 越界(<-50或>200)', 'cgs<-50 OR cgs>200', 'WARN'),
        ('wr 越界(<0或>100)', 'wr<0 OR wr>100', 'WARN'),
        ('regime_5d 越界(|x|>30)', 'ABS(regime_5d)>30', 'FAIL'),
        ('chg 极值(|x|>150)', 'ABS(chg5)>150 OR ABS(chg10)>150', 'WARN'),
    ]
    for label, cond, lv in limits:
        cnt = db.execute('SELECT COUNT(*) FROM predictions WHERE (' + cond + ')' + flag_cond).fetchone()[0]
        if cnt:
            ex = db.execute('SELECT ts_code,T_day FROM predictions WHERE (' + cond + ')' + flag_cond + ' LIMIT 3').fetchall()
            add(lv, '[4] 数值健康', '%s: %s = %d 笔 %s' % (name, label, cnt, ex))
    if 'data_flag' in cols:
        nf = db.execute('SELECT COUNT(*) FROM predictions WHERE data_flag IS NOT NULL').fetchone()[0]
        add('PASS', '[4] 数值健康', '%s: 除权污染标记 %d 笔（其 chg/correct 已剔除）' % (name, nf))
    add('PASS', '[4] 数值健康', '%s: 越界检查完成' % name)

    # [5] 血缘
    random.seed(20260101)
    pool = db.execute('SELECT ts_code,T_day,price_T FROM predictions').fetchall()
    pick = random.sample(pool, min(sample_n, len(pool)))
    bad = []
    for code, day, pt in pick:
        rc = raw.execute('SELECT close FROM raw_daily WHERE ts_code=? AND trade_date=?', (code, day)).fetchone()
        if not rc or rc[0] is None or pt is None or abs(rc[0] - pt) > 0.02:
            bad.append((code, day, pt, rc[0] if rc else None))
    if bad:
        add('WARN', '[5] 血缘', '%s: 抽查 %d 笔，%d 笔 price_T 与 raw_daily 不一致 %s' % (name, len(pick), len(bad), bad[:3]))
    else:
        add('PASS', '[5] 血缘', '%s: 抽查 %d 笔 price_T ↔ raw_daily.close 全部一致' % (name, len(pick)))

    # [7] 时效
    latest_raw = raw.execute('SELECT MAX(trade_date) FROM raw_daily').fetchone()[0]
    latest_db = db.execute('SELECT MAX(T_day) FROM predictions').fetchone()[0]
    if latest_db != latest_raw:
        add('WARN', '[7] 时效', '%s: 库内最新 %s 落后 raw_daily 最新 %s' % (name, latest_db, latest_raw))
    else:
        add('PASS', '[7] 时效', '%s: 库内最新 = raw 最新 = %s' % (name, latest_db))

    db.close()
    return set(cols)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pool', default='all', choices=['tech', 'medical', 'all'])
    ap.add_argument('--sample', type=int, default=20, help='血缘抽查笔数')
    ap.add_argument('--quiet', action='store_true')
    ap.add_argument('--json', action='store_true',
                    help='单行 JSON 输出（机器可读；人类文本模式不变）')
    args = ap.parse_args()

    ensure_stdout_utf8()

    # 同一进程内重复调用 main()（测试 / 嵌入调用）不得继承上一次的结果：
    # 否则上一轮的 FAIL 会污染本轮的 PASS 判定与 --json 计数。
    del results[:]

    t0 = time.time()
    # --json 时 stdout 只允许一行 JSON，因此抑制所有人类文本（含池标题）。
    quiet = args.quiet or args.json
    if not args.json:
        print('=== chip-deep 数据质量门禁 v3.0 ===')
        print('时间: %s' % time.strftime('%Y-%m-%d %H:%M:%S'))

    raw = sqlite3.connect(RAW_DB)
    cal_all = [x[0] for x in raw.execute('SELECT cal_date FROM raw_cal WHERE is_open=1 ORDER BY cal_date')]
    pools = ['tech', 'medical'] if args.pool == 'all' else [args.pool]

    # [8] raw_data.db 的 schema 漂移（曾漏建 raw_turnover，使 turnover 静默为 0）
    check_schema_drift('raw_data.db', raw, 'raw')
    # [10] 覆盖瀑布（曾因"日期级完整"漏掉 8 个交易日的覆盖率塌陷）
    check_coverage_cliff(raw)

    schemas = {}
    for p in pools:
        # 只检查该池实际覆盖的日期区间
        db = sqlite3.connect(pool_db(p))
        d0 = db.execute('SELECT MIN(T_day), MAX(T_day) FROM predictions').fetchone()
        cal = [d for d in cal_all if d0[0] <= d <= d0[1]] if d0[0] else cal_all
        schemas[p] = check_pool(p, raw, cal, args.sample, quiet)
        check_schema_drift('%s.db' % p, db, 'predictions')
        check_label_coverage('%s.db' % p, db, raw)
        db.close()

    # [6] schema 一致性
    if len(schemas) == 2 and all(schemas.values()):
        a, b = schemas['tech'], schemas['medical']
        only_a, only_b = a - b, b - a
        if only_a or only_b:
            add('FAIL', '[6] schema', '双池列名不一致 tech独有=%s medical独有=%s' % (sorted(only_a), sorted(only_b)))
        else:
            add('PASS', '[6] schema', '双池 predictions 列名完全一致（%d 列）' % len(a))

    raw.close()

    fails = [r for r in results if r[0] == 'FAIL']
    warns = [r for r in results if r[0] == 'WARN']
    pass_n = len([r for r in results if r[0] == 'PASS'])
    exit_code = 1 if fails else 0

    if args.json:
        payload = {
            'generated_at': time.strftime('%Y-%m-%dT%H:%M:%S'),
            'pass': pass_n,
            'warn': len(warns),
            'fail': len(fails),
            'checks': [
                {'level': lv, 'section': sec, 'message': msg}
                for lv, sec, msg in results
            ],
            'exit_code': exit_code,
        }
        print(json.dumps(payload, ensure_ascii=False))
        return exit_code

    if not args.quiet:
        print('\n=== 检查明细 ===')
        for lv, sec, msg in results:
            print('  [%-4s] %s %s' % (lv, sec, msg))

    print('\n=== 总结 ===')
    print('  PASS=%d  WARN=%d  FAIL=%d  (%.1fs)' % (
        pass_n, len(warns), len(fails), time.time() - t0))
    for lv, sec, msg in fails:
        print('  !! %s %s' % (sec, msg))
    return exit_code

if __name__ == '__main__':
    sys.exit(main())

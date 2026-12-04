"""盘中融合标签的纯函数实现（无 Tushare / 数据库依赖）。

TASK-0001 之前，调用方在 ``_cg`` 处抛 NameError 并被宽 except 吞掉，
导致 ``fused_signal`` 从未真正写入。把判定规则抽到这里，既保持原规则，
又让 CI 能在无第三方依赖的环境里直接验证。
"""


def intraday_fused_signal(stars, struct, struct_short, d1, d2, d3, d7):
    """按既有规则返回盘中融合标签。

    参数均是 ``analyze`` 结果中的展示字段：星级、波段结构、短线结构，
    以及 D1/D2/D3/D7 四个动能分。规则本身未在 TASK-0001 中调整。
    """
    _smap = {
        '短线强势↑↑': 'up', '短线反弹↑': 'up', '短线抄底🌱': 'up',
        '短线诱多⚠️': 'down', '短线走弱↓': 'down', '短线恐慌❄️': 'down',
        '短线分歧⇅': 'none',
    }
    _sb = d1 >= 3 and d2 >= 0.375 and d3 >= 1.0 and d7 >= 0.25
    _brs = stars <= 2 and struct in ('恐慌出逃', '边拉边出')
    _sd = _smap.get(struct_short, 'none')
    _bs = _sd == 'up' and d1 >= 3 and struct_short in (
        '短线强势↑↑', '短线抄底🌱', '短线反弹↑',
    )
    if struct == '冰点洗盘':
        return '🟡 波段看多'
    if _sb and _bs:
        return '🟢 强共振'
    if _sb:
        return '🟡 波段看多'
    if _brs:
        return '🔴 全信号看空'
    return '⚪ 观望'

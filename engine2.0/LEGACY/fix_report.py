"""Fix report.py: swap T+5/T+10 order in backtest card"""
import sys
with open(sys.argv[1], 'r', encoding='utf-8') as f:
    lines = f.readlines()

# Header: line 242 (0-indexed 241)
lines[241] = lines[241].replace('T→T+5 / T→T+10', 'T→T+10 / T→T+5')

# Add kelly10 computation before kelly5
for i in range(244, 250):
    if 'kelly5 =' in lines[i]:
        lines.insert(i, '            kelly10 = round((b.get("acc10",b["acc"])/100 - (1-b.get("acc10",b["acc"])/100)/b.get("ratio10",b["ratio"]))*100, 1) if b.get("ratio10",b["ratio"],0) > 0 else 0\n')
        break

# Insert T+10 line before T+5 line 
for i in range(248, 254):
    if 'T+5: 胜率' in lines[i]:
        lines.insert(i, '            L.append("│ T+10: 胜率 " + str(b.get("acc10",b["acc"])) + "% | EV/笔 " + format(b.get("ev10",b["ev"]),"+.2f") + "% | 盈亏比 " + str(b.get("ratio10",b["ratio"])) + " | Kelly " + format(kelly10,"+.0f") + "%")\n')
        break

with open(sys.argv[1], 'w', encoding='utf-8') as f:
    f.writelines(lines)
print('report.py: T+10 line added before T+5')

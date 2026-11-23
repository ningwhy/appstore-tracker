#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回填结果验收：headline 句式分布 + 日间内容差异度量。

注意：全部使用 % 格式化，不用 f-string —— 服务器 Python 3.11 的 f-string
不允许表达式部分出现反斜杠，而这里不可避免地要嵌套引号。
"""
import json
import re
import glob
from collections import Counter


def text_of(h):
    t = re.sub(r"<script.*?</script>", " ", h, flags=re.S)
    t = re.sub(r"<style.*?</style>", " ", t, flags=re.S)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def kind(s):
    if "头部冲刺" in s:
        return "A1 直取前十"
    if "暴涨" in s:
        return "A2 大幅暴涨"
    if "今日上行" in s:
        return "A3 中幅上行"
    if "今天首次跨" in s:
        return "B 集体冒头"
    if "非游戏赛道" in s:
        return "C 赛道异动"
    if "游戏占了" in s:
        return "D 结构偏移"
    if "今日全量数据在榜" in s:
        return "E 兜底总量"
    return "? 未识别"


rows = []
texts = {}
for f in sorted(glob.glob("analysis_fragments_*.json")):
    d = f.split("analysis_fragments_")[1].replace(".json", "")
    j = json.load(open(f, encoding="utf-8"))
    for tab in ["free", "paid", "grossing"]:
        h = j.get(tab, "")
        m = re.search(r"📌.*?<p[^>]*>(.*?)</p>", h, re.S)
        hl = re.sub(r"<[^>]+>", "", m.group(1)).strip() if m else "(无)"
        rows.append((d, tab, hl, kind(hl)))
    texts[d] = text_of(j.get("free", ""))

dist = Counter(k for _, _, _, k in rows)
print("=== headline 句式分布（33 天 x 3 榜 = %d 条）===" % len(rows))
for k in sorted(dist):
    print("   %-14s %2d 条 (%.0f%%)" % (k, dist[k], dist[k] * 100.0 / len(rows)))

free_hl = [h for _, t, h, _ in rows if t == "free"]
uniq_all = len(set(h for _, _, h, _ in rows))
print()
print("99 条里唯一 headline: %d" % uniq_all)
print("free 单榜 33 天唯一: %d/%d" % (len(set(free_hl)), len(free_hl)))

print()
print("=== 逐日 headline（free 榜 = 网页默认页）===")
for d, t, h, k in rows:
    if t == "free":
        print("  %s [%s] %s" % (d, k, h))

ds = sorted(texts)
js = []
for i in range(1, len(ds)):
    a, b = set(texts[ds[i - 1]].split()), set(texts[ds[i]].split())
    if a and b:
        js.append(len(a & b) / float(len(a | b)))
print()
print("相邻日 free 正文 Jaccard：平均 %.3f  最低 %.3f  最高 %.3f  样本 %d 对"
      % (sum(js) / len(js), min(js), max(js), len(js)))

# 同一份文件内三个榜单是否互不相同（9-28）
j = json.load(open("analysis_fragments_2026-09-28.json", encoding="utf-8"))
print()
print("=== 9-28 三榜互异性 ===")
hs = {}
for tab in ["free", "paid", "grossing"]:
    h = j.get(tab, "")
    m = re.search(r"📌.*?<p[^>]*>(.*?)</p>", h, re.S)
    hs[tab] = re.sub(r"<[^>]+>", "", m.group(1)).strip() if m else "(无)"
    print("   %-9s %s" % (tab, hs[tab][:70]))
print("   三榜 headline 互不相同: %s" % (len(set(hs.values())) == 3))

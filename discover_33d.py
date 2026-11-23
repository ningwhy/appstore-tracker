#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""33 天回填数据的横向挖掘。

回答单日榜单看不到的问题：
  1) 哪些国家/榜单最容易挤进新面孔（流动性）
  2) 哪些 App 是真正的"跨市场同步起势"（而非单国噪音）
  3) 哪些 App 持续爬升（而非一日游）
  4) 哪些赛道在扩张 / 收缩
  5) 头部是否板结（进场难度）

全部使用 % 格式化 —— 服务器 Python 3.11 的 f-string 不允许表达式内出现反斜杠。
"""
import json
import os
import glob
import re
import datetime
from collections import defaultdict, Counter

DATA = "/www/wwwroot/opening/data"
NAME_RE = re.compile(
    r"^snapshot_(?P<cc>[a-z]{2})_(?P<type>[a-z]+)_(?P<date>\d{8})_(?P<time>\d{6})\.json$")

# 目录名展示用
SHOW = {
    "us": "美", "cn": "中", "jp": "日", "gb": "英", "de": "德", "kr": "韩",
    "fr": "法", "ca": "加", "au": "澳", "it": "意", "es": "西", "br": "巴西",
    "ru": "俄", "in": "印", "tr": "土", "mx": "墨", "id": "印尼",
}
CH = {"free": "免费", "paid": "付费", "grossing": "畅销"}

# ---------------- 1. 装载：每段每天取"当日最后一份" ----------------
per = defaultdict(lambda: defaultdict(list))
for p in sorted(glob.glob(os.path.join(DATA, "snapshot_*.json"))):
    m = NAME_RE.match(os.path.basename(p))
    if not m:
        continue
    per[(m.group("cc"), m.group("type"))][m.group("date")].append((m.group("time"), p))

daily = defaultdict(dict)          # 'YYYY-MM-DD' -> {(cc,type): {aid: (rank,name,cat,dev)}}
for key, bydate in per.items():
    for dt, lst in bydate.items():
        lst.sort()
        try:
            d = json.load(open(lst[-1][1], encoding="utf-8"))
        except Exception:
            continue
        iso = dt[:4] + "-" + dt[4:6] + "-" + dt[6:8]
        recs = {}
        for r in d.get("charts", []):
            aid = str(r.get("app_id") or "")
            if aid:
                recs[aid] = (r.get("rank") or 999, r.get("name") or "",
                             r.get("category") or "", r.get("developer") or "")
        daily[iso][key] = recs

dates = sorted(daily)
names = {}
cats = {}
for dt in dates:
    for recs in daily[dt].values():
        for aid, v in recs.items():
            names.setdefault(aid, v[1])
            cats.setdefault(aid, v[2])

# 采集稳定性（自证数据可信区间）
print("=" * 78)
print("〇、采集稳定性（决定哪段数据可用于趋势分析）")
print("=" * 78)
cnt = Counter()
for key, bydate in per.items():
    for dt in bydate:
        cnt[dt] += 1
print("  日期        段数   快照份数")
for dt in sorted(cnt):
    iso = dt[:4] + "-" + dt[4:6] + "-" + dt[6:8]
    nseg = len(daily[iso])
    print("  %s   %3d   %4d" % (iso, nseg, cnt[dt]))
STABLE = [d for d in dates if len(daily[d]) >= 40]
print("\n  段数 >= 40 的可用日期：%s -> %s（共 %d 天）" % (STABLE[0], STABLE[-1], len(STABLE)))

# ---------------- 2. 榜单流动性 ----------------
print()
print("=" * 78)
print("一、榜单流动性：哪些市场/榜单最容易挤进新面孔")
print("=" * 78)
liq = defaultdict(list)
for i in range(1, len(STABLE)):
    a, b = STABLE[i - 1], STABLE[i]
    for key, recs in daily[b].items():
        prev = daily[a].get(key)
        if not prev:
            continue
        liq[key].append((len(set(recs) - set(prev)), len(recs)))
rows = []
for key, v in liq.items():
    tot_new = sum(x for x, _ in v)
    tot_all = sum(y for _, y in v)
    if tot_all:
        rows.append((tot_new * 100.0 / tot_all, key, tot_new, tot_all, len(v)))
rows.sort(key=lambda r: -r[0])
print("  排名  榜单              平均每日新进率   33天累计新进/在榜")
for i, (r, key, tn, ta, nd) in enumerate(rows[:12], 1):
    print("  %2d    %-16s %8.1f%%        %6d / %6d"
          % (i, SHOW.get(key[0], key[0]) + key[1], r, tn, ta))
print("  ...")
for i, (r, key, tn, ta, nd) in enumerate(rows[-6:], len(rows) - 5):
    print("  %2d    %-16s %8.1f%%        %6d / %6d"
          % (i, SHOW.get(key[0], key[0]) + key[1], r, tn, ta))

# ---------------- 3. 跨市场同步起势 ----------------
print()
print("=" * 78)
print("二、跨市场同步起势：同一款 App 在 N 个市场短期内同时首次冒头")
print("=" * 78)
first_seen = defaultdict(dict)     # aid -> {cc: iso}
for dt in STABLE:
    for (cc, ty), recs in daily[dt].items():
        for aid in recs:
            fs = first_seen[aid]
            if cc not in fs:
                fs[cc] = dt
D0 = STABLE[0]
sync = []
for aid, fs in first_seen.items():
    if not fs:
        continue
    earliest = min(fs.values())
    if earliest <= D0:              # 数据起点那次不算"首次冒头"
        continue
    e = datetime.date.fromisoformat(earliest)
    limit = (e + datetime.timedelta(days=2)).isoformat()
    n_cc = len([cc for cc, d in fs.items() if d <= limit])
    if n_cc >= 3:
        sync.append((n_cc, earliest, aid))
sync.sort(key=lambda x: (-x[0], x[1]))
print("  国家数  首次出现     App")
for n_cc, d, aid in sync[:25]:
    ccs = sorted([cc for cc, dd in first_seen[aid].items()])
    print("   %2d    %s   %-34s [%s]"
          % (n_cc, d, names.get(aid, "?")[:34], ",".join(SHOW.get(c, c) for c in ccs[:6])))
print("  ...  合计 %d 款 App 符合「3 天内跨 >=3 市场首次冒头」" % len(sync))

# ---------------- 4. 持续爬升 ----------------
print()
print("=" * 78)
print("三、持续爬升：连续多天 rank 上行（区分真机会与一日游）")
print("=" * 78)
track = defaultdict(lambda: defaultdict(dict))   # aid -> key -> {iso: rank}
for dt in STABLE:
    for key, recs in daily[dt].items():
        for aid, v in recs.items():
            track[aid][key][dt] = v[0]
climbers = []
for aid, bykey in track.items():
    for key, ser in bykey.items():
        ds = sorted(ser)
        if len(ds) < 4:
            continue
        # 找最长的"单调不增（名次向上）"连续段
        best = 1
        cur = 1
        start = 0
        bi = 0
        for j in range(1, len(ds)):
            if ser[ds[j]] <= ser[ds[j - 1]]:
                cur += 1
                if cur > best:
                    best = cur
                    bi = j
            else:
                cur = 1
        if best >= 4:
            seg_ds = ds[bi - best + 1:bi + 1]
            gain = ser[seg_ds[0]] - ser[seg_ds[-1]]
            if gain >= 25:
                climbers.append((best, gain, aid, key, seg_ds[0], seg_ds[-1],
                                 ser[seg_ds[0]], ser[seg_ds[-1]]))
climbers.sort(key=lambda x: (-x[0], -x[1]))
print("  连涨天  净升位   App                                  榜单          区间")
for best, gain, aid, key, d0, d1, r0, r1 in climbers[:25]:
    print("   %2d天   +%3d   %-34s %-12s %s #%d -> #%d"
          % (best, gain, names.get(aid, "?")[:34], SHOW.get(key[0], key[0]) + key[1],
             d0[5:], r0, r1))
print("  ...  合计 %d 条「连涨 >=4 天且净升 >=25 位」记录，涉及 %d 款 App"
      % (len(climbers), len(set(c[2] for c in climbers))))

# ---------------- 5. 分类趋势 ----------------
print()
print("=" * 78)
print("四、赛道结构：前 14 天 vs 后 14 天（在榜 App 数，跨全部段去重）")
print("=" * 78)
half = len(STABLE) // 2
head = STABLE[:14]
tail = STABLE[-14:]


def cat_count(days):
    c = defaultdict(set)
    for dt in days:
        for recs in daily[dt].values():
            for aid in recs:
                c[cats.get(aid, "?")].add(aid)
    return {k: len(v) / float(len(days)) for k, v in c.items()}


h, t = cat_count(head), cat_count(tail)
delta = []
for c in set(h) | set(t):
    a, b = h.get(c, 0), t.get(c, 0)
    if max(a, b) >= 20:
        delta.append((b - a, a, b, c))
delta.sort()
print("  %-22s %8s %8s %8s" % ("分类", "前14天", "后14天", "变化"))
print("  --- 扩张最快 ---")
for d, a, b, c in delta[-8:][::-1]:
    print("  %-22s %8.1f %8.1f %+8.1f" % (c[:22], a, b, d))
print("  --- 收缩最快 ---")
for d, a, b, c in delta[:8]:
    print("  %-22s %8.1f %8.1f %+8.1f" % (c[:22], a, b, d))

# ---------------- 6. 头部板结度 ----------------
print()
print("=" * 78)
print("五、头部板结度：Top10 在 28 天里换过多少个不同 App（越少越难进）")
print("=" * 78)
t10 = {}
for key in list(daily[STABLE[-1]].keys()):
    s = set()
    for dt in STABLE:
        recs = daily[dt].get(key) or {}
        top = [aid for aid, v in recs.items() if v[0] <= 10]
        s |= set(top)
    if s:
        t10[key] = len(s)
rows = sorted(t10.items(), key=lambda kv: kv[1])
print("  换手最低（最板结）：")
for key, n in rows[:8]:
    print("    %-16s Top10 只出现过 %2d 款不同 App" % (SHOW.get(key[0], key[0]) + key[1], n))
print("  换手最高（最易进）：")
for key, n in rows[-8:]:
    print("    %-16s Top10 出现过 %2d 款不同 App" % (SHOW.get(key[0], key[0]) + key[1], n))

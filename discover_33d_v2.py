#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""33 天数据第二轮挖掘：把"跨市场起势"的信号落到可行动的产品画像上。

修正第一轮的两处缺陷：
  - 分类趋势原用「14 天并集 / 天数」，语义无意义 → 改为「每日去重 App 数的 14 天均值」
  - 国家缩写映射不全（eg/vn/th/cd/ph/pk/ng 未映射）

新增最有价值的一节：**新上架 + 已跨多市场** —— 产品刚被市场验证，是选品信号里最纯的一种。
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

CN = {"in": "印度", "cn": "中国", "us": "美国", "id": "印尼", "pk": "巴基斯坦",
      "ng": "尼日利亚", "br": "巴西", "ru": "俄罗斯", "mx": "墨西哥", "jp": "日本",
      "ph": "菲律宾", "eg": "埃及", "cd": "刚果金", "vn": "越南", "tr": "土耳其",
      "de": "德国", "th": "泰国"}
TYPE_CN = {"free": "免费榜", "paid": "付费榜", "grossing": "畅销榜"}

# ---------------- 装载 ----------------
per = defaultdict(lambda: defaultdict(list))
for p in sorted(glob.glob(os.path.join(DATA, "snapshot_*.json"))):
    m = NAME_RE.match(os.path.basename(p))
    if m:
        per[(m.group("cc"), m.group("type"))][m.group("date")].append((m.group("time"), p))

daily = defaultdict(dict)     # iso -> {(cc,type): {aid: (rank,name,cat,dev,rel)}}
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
                             r.get("category") or "", r.get("developer") or "",
                             (r.get("releaseDate") or "")[:10])
        daily[iso][key] = recs

dates = sorted(daily)
STABLE = [d for d in dates if len(daily[d]) >= 40]
D0 = STABLE[0]
LAST = STABLE[-1]

names, cats, devs, rels = {}, {}, {}, {}
for dt in STABLE:
    for recs in daily[dt].values():
        for aid, v in recs.items():
            names.setdefault(aid, v[1])
            cats.setdefault(aid, v[2])
            devs.setdefault(aid, v[3])
            if v[4]:
                rels.setdefault(aid, v[4])

print("=" * 78)
print("A、赛道结构（修正版）：每日去重 App 数的 14 天均值")
print("=" * 78)
head, tail = STABLE[:14], STABLE[-14:]


def cat_daily(days):
    acc = defaultdict(list)
    for dt in days:
        c = defaultdict(set)
        for recs in daily[dt].values():
            for aid in recs:
                c[cats.get(aid, "?")].add(aid)
        for k, v in c.items():
            acc[k].append(len(v))
    return {k: sum(v) / float(len(v)) for k, v in acc.items()}


h, t = cat_daily(head), cat_daily(tail)
delta = [(t.get(c, 0) - h.get(c, 0), h.get(c, 0), t.get(c, 0), c) for c in set(h) | set(t)]
delta.sort()
print("  %-24s %9s %9s %9s" % ("分类", "前14天", "后14天", "变化"))
print("  --- 扩张 ---")
for d, a, b, c in delta[-10:][::-1]:
    print("  %-24s %9.1f %9.1f %+9.1f" % (c[:24], a, b, d))
print("  --- 收缩 ---")
for d, a, b, c in delta[:10]:
    print("  %-24s %9.1f %9.1f %+9.1f" % (c[:24], a, b, d))

# ---------------- 跨市场同步起势 ----------------
first_seen = defaultdict(dict)
for dt in STABLE:
    for (cc, ty), recs in daily[dt].items():
        for aid in recs:
            fs = first_seen[aid]
            if cc not in fs:
                fs[cc] = dt

sync = []
for aid, fs in first_seen.items():
    if not fs:
        continue
    earliest = min(fs.values())
    if earliest <= D0:
        continue
    e = datetime.date.fromisoformat(earliest)
    limit = (e + datetime.timedelta(days=2)).isoformat()
    ccs = [cc for cc, d in fs.items() if d <= limit]
    if len(ccs) >= 3:
        sync.append((len(ccs), earliest, aid, sorted(ccs)))

print()
print("=" * 78)
print("B、跨市场同步起势（3 天内 >=3 市场首次冒头）：合计 %d 款" % len(sync))
print("=" * 78)
print("  分类分布：")
for c, n in Counter(cats.get(a, "?") for _, _, a, _ in sync).most_common(10):
    print("    %-24s %2d 款" % (c, n))
print()
print("  国家数 >= 6 的明细：")
print("  国家  首现        分类                 App / 开发者")
for n_cc, d, aid, ccs in sorted(sync, key=lambda x: (-x[0], x[1])):
    if n_cc < 6:
        continue
    print("  %3d   %s  %-18s %s / %s" % (n_cc, d, cats.get(aid, "?")[:18],
                                        names.get(aid, "?")[:30], devs.get(aid, "?")[:26]))

# ---------------- 新上架 + 已跨多市场（最纯的选品信号）----------------
print()
print("=" * 78)
print("C、★新上架 + 已跨多市场★：产品刚被市场验证（上架 <= 90 天且已进 >= 3 国）")
print("=" * 78)
rows = []
for n_cc, d, aid, ccs in sync:
    rel = rels.get(aid)
    if not rel:
        continue
    try:
        age = (datetime.date.fromisoformat(d) - datetime.date.fromisoformat(rel)).days
    except Exception:
        continue
    if 0 <= age <= 90:
        rows.append((age, n_cc, d, aid, ccs))
rows.sort(key=lambda x: (x[0], -x[1]))
print("  上架天数  国家数  首现        分类             App / 开发者")
for age, n_cc, d, aid, ccs in rows[:30]:
    print("   %4d 天   %2d    %s  %-14s %s / %s"
          % (age, n_cc, d, cats.get(aid, "?")[:14], names.get(aid, "?")[:28],
             devs.get(aid, "?")[:24]))
print("  ...  合计 %d 款" % len(rows))

# ---------------- 持续爬升按 App 聚合 ----------------
track = defaultdict(lambda: defaultdict(dict))
for dt in STABLE:
    for key, recs in daily[dt].items():
        for aid, v in recs.items():
            track[aid][key][dt] = v[0]

by_app = defaultdict(list)
for aid, bykey in track.items():
    for key, ser in bykey.items():
        ds = sorted(ser)
        if len(ds) < 5:
            continue
        best, cur, bi = 1, 1, 0
        for j in range(1, len(ds)):
            if ser[ds[j]] <= ser[ds[j - 1]]:
                cur += 1
                if cur > best:
                    best, bi = cur, j
            else:
                cur = 1
        if best >= 5:
            seg = ds[bi - best + 1:bi + 1]
            gain = ser[seg[0]] - ser[seg[-1]]
            if gain >= 20:
                by_app[aid].append((best, gain, key, seg[0], seg[-1]))

print()
print("=" * 78)
print("D、持续爬升按 App 聚合：同一款产品在几个市场同时被推上去（>=5 天连涨且净升 >=20）")
print("=" * 78)
ranked = sorted(by_app.items(), key=lambda kv: (-len(kv[1]), -max(g for _, g, _, _, _ in kv[1])))
print("  市场数  最长连涨  最大净升  分类             App / 开发者")
for aid, lst in ranked[:28]:
    mk = max(g for _, g, _, _, _ in lst)
    mb = max(b for b, _, _, _, _ in lst)
    print("   %2d 个   %2d 天    +%3d    %-14s %s / %s"
          % (len(lst), mb, mk, cats.get(aid, "?")[:14], names.get(aid, "?")[:28],
             devs.get(aid, "?")[:24]))
print("  ...  合计 %d 款 App 满足条件" % len(by_app))

# ---------------- 榜单流动性（修正国家名）----------------
print()
print("=" * 78)
print("E、榜单流动性 Top / Bottom（平均每日新进率）")
print("=" * 78)
liq = defaultdict(list)
for i in range(1, len(STABLE)):
    a, b = STABLE[i - 1], STABLE[i]
    for key, recs in daily[b].items():
        prev = daily[a].get(key)
        if prev:
            liq[key].append((len(set(recs) - set(prev)), len(recs)))
rows = []
for key, v in liq.items():
    tn, ta = sum(x for x, _ in v), sum(y for _, y in v)
    if ta:
        rows.append((tn * 100.0 / ta, key))
rows.sort(key=lambda r: -r[0])
print("  最易进（Top 10）：")
for r, key in rows[:10]:
    print("    %-14s %.1f%%" % (CN.get(key[0], key[0]) + TYPE_CN.get(key[1], key[1]), r))
print("  最难进（Bottom 10）：")
for r, key in rows[-10:]:
    print("    %-14s %.1f%%" % (CN.get(key[0], key[0]) + TYPE_CN.get(key[1], key[1]), r))

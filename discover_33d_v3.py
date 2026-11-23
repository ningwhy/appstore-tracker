#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""33 天数据第三轮：归一化分类 + 锁定"从榜尾起量"的跨市场机会。

两处关键修正：
  1) 分类用 category_id 归一（快照里的 category 是各店面本地化名：Jogos/Spiele/Игры/ゲーム
     其实全是 Games）。统一走 appstore_feed.CANON_GENRES。
  2) 持续爬升必须加「起点 rank >= 40」过滤 —— 否则 Roblox / Royal Match / Instagram /
     Spotify 这类大厂产品的常态高位波动会淹没真正从榜尾爬上来的新起量产品。
"""
import json
import os
import glob
import re
import datetime
import sys
from collections import defaultdict, Counter

sys.path.insert(0, "/www/wwwroot/opening")
import appstore_feed as feed

CID = getattr(feed, "CANON_GENRES", {})
DATA = "/www/wwwroot/opening/data"
NAME_RE = re.compile(
    r"^snapshot_(?P<cc>[a-z]{2})_(?P<type>[a-z]+)_(?P<date>\d{8})_(?P<time>\d{6})\.json$")
CN = {"in": "印度", "cn": "中国", "us": "美国", "id": "印尼", "pk": "巴基斯坦",
      "ng": "尼日利亚", "br": "巴西", "ru": "俄罗斯", "mx": "墨西哥", "jp": "日本",
      "ph": "菲律宾", "eg": "埃及", "cd": "刚果金", "vn": "越南", "tr": "土耳其",
      "de": "德国", "th": "泰国"}
TYPE_CN = {"free": "免费", "paid": "付费", "grossing": "畅销"}

COMPANY_KW = ("inc", "ltd", "llc", "pte", "gmbh", "corp", "limited", "studio", "games",
              "technolog", "interactive", "entertainment", "s.a.", "a.s.", "oy", "fz-llc",
              "co.", "group", "media", "net", "s.r.l", "sas", " bv", " ag", "hk ", "team",
              "digital", "software", "mobile", "publishing", "enterprises", "solution")


def is_company(dev):
    d = (dev or "").lower()
    return any(k in d for k in COMPANY_KW)


# ---------------- 装载 ----------------
per = defaultdict(lambda: defaultdict(list))
for p in sorted(glob.glob(os.path.join(DATA, "snapshot_*.json"))):
    m = NAME_RE.match(os.path.basename(p))
    if m:
        per[(m.group("cc"), m.group("type"))][m.group("date")].append((m.group("time"), p))

daily = defaultdict(dict)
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
            if not aid:
                continue
            cid = r.get("category_id")
            try:
                cid = int(cid) if cid else None
            except Exception:
                cid = None
            cat = CID.get(cid) or r.get("category") or "?"
            recs[aid] = (r.get("rank") or 999, r.get("name") or "", cat,
                         r.get("developer") or "", (r.get("releaseDate") or "")[:10])
        daily[iso][key] = recs

dates = sorted(daily)
STABLE = [d for d in dates if len(daily[d]) >= 40]
D0, LAST = STABLE[0], STABLE[-1]
names, cats, devs, rels = {}, {}, {}, {}
for dt in STABLE:
    for recs in daily[dt].values():
        for aid, v in recs.items():
            names.setdefault(aid, v[1])
            cats.setdefault(aid, v[2])
            devs.setdefault(aid, v[3])
            if v[4]:
                rels.setdefault(aid, v[4])

print("可用区间：%s -> %s（%d 天）" % (D0, LAST, len(STABLE)))

# ---------------- A. 归一化赛道结构 ----------------
print()
print("=" * 80)
print("A、赛道结构（category_id 归一后，每日去重 App 数均值）")
print("=" * 80)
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
print("  %-20s %10s %10s %10s" % ("分类", "前14天", "后14天", "变化"))
print("  --- 扩张 Top10 ---")
for d, a, b, c in delta[-10:][::-1]:
    print("  %-20s %10.1f %10.1f %+10.1f" % (c[:20], a, b, d))
print("  --- 收缩 Top10 ---")
for d, a, b, c in delta[:10]:
    print("  %-20s %10.1f %10.1f %+10.1f" % (c[:20], a, b, d))

# ---------------- B. 从榜尾起量的跨市场机会 ----------------
track = defaultdict(lambda: defaultdict(dict))
for dt in STABLE:
    for key, recs in daily[dt].items():
        for aid, v in recs.items():
            track[aid][key][dt] = v[0]

opps = {}
for aid, bykey in track.items():
    hits = []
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
        if best < 5:
            continue
        seg = ds[bi - best + 1:bi + 1]
        r0, r1 = ser[seg[0]], ser[seg[-1]]
        gain = r0 - r1
        # 关键过滤：必须「从榜尾起量」——起点 rank >= 40，排除大厂常态波动
        if gain >= 20 and r0 >= 40:
            hits.append((gain, best, key, r0, r1))
    if hits:
        opps[aid] = hits

print()
print("=" * 80)
print("B、★从榜尾起量的跨市场机会★（连涨>=5天 且 净升>=20位 且 起点 >=40 位）")
print("=" * 80)
ranked = sorted(opps.items(), key=lambda kv: (-len(kv[1]), -max(g for g, _, _, _, _ in kv[1])))
print("  市场数  最深区间             分类            App / 开发者")
for aid, hits in ranked[:40]:
    mg, mb, mk, mr0, mr1 = max(hits, key=lambda x: x[0])
    tag = "公司" if is_company(devs.get(aid, "")) else "个人"
    print("   %2d个   %s #%2d->#%2d(+%2d)  %-13s %s / %s [%s]"
          % (len(hits), mk, mr0, mr1, mg, cats.get(aid, "?")[:13],
             names.get(aid, "?")[:30], devs.get(aid, "?")[:24], tag))
print("  ...  合计 %d 款 App；其中开发者像个人的 %d 款"
      % (len(opps), sum(1 for a, _ in opps.items() if not is_company(devs.get(a, "")))))

print()
print("  分类分布：")
for c, n in Counter(cats.get(a, "?") for a in opps).most_common(12):
    print("    %-20s %2d 款" % (c, n))

print()
print("  市场参与度 Top（哪些国家最常成为起量跳板）：")
cc_cnt = Counter()
for aid, hits in opps.items():
    for _, _, key, _, _ in hits:
        cc_cnt[key[0]] += 1
for cc, n in cc_cnt.most_common(10):
    print("    %-10s %3d 次" % (CN.get(cc, cc), n))

# ---------------- C. 个人/小团队 + 慢热型 ----------------
print()
print("=" * 80)
print("C、慢热型（上架 >30 天才起量）且开发者非公司 —— 最像「可复制的小团队机会」")
print("=" * 80)
rows = []
for aid, hits in opps.items():
    dev = devs.get(aid, "")
    if is_company(dev):
        continue
    rel = rels.get(aid)
    first_days = [min(track[aid][key]) for _, _, key, _, _ in hits if track[aid].get(key)]
    fd = min(first_days) if first_days else None
    age = None
    if rel and fd:
        try:
            age = (datetime.date.fromisoformat(fd) - datetime.date.fromisoformat(rel)).days
        except Exception:
            age = None
    rows.append((age if age is not None else -1, len(hits), aid, fd))
rows.sort(key=lambda x: (-x[1], -(x[0] or 0)))
print("  上架天数  市场数  起量日      分类            App / 开发者")
for age, n, aid, fd in rows[:25]:
    agestr = "%4d 天" % age if age >= 0 else "  未知"
    tag = "公司" if is_company(devs.get(aid, "")) else "个人"
    print("  %s   %2d    %s  %-13s %s / %s"
          % (agestr, n, fd or "?", cats.get(aid, "?")[:13], names.get(aid, "?")[:30],
             devs.get(aid, "?")[:26]))
print("  ...  合计 %d 款（开发者不像公司的）" % len(rows))

# ---------------- D. AI / 工具类专项 ----------------
print()
print("=" * 80)
print("D、AI / 工具 / 生产力类：跨市场冒头明细（上架 90 天内）")
print("=" * 80)
TOOLCATS = {"Photo & Video", "Productivity", "Utilities", "Graphics & Design",
            "Business", "Music", "Education"}
first_seen = defaultdict(dict)
for dt in STABLE:
    for (cc, ty), recs in daily[dt].items():
        for aid in recs:
            if cc not in first_seen[aid]:
                first_seen[aid][cc] = dt
rows = []
for aid, fs in first_seen.items():
    earliest = min(fs.values())
    if earliest <= D0:
        continue
    e = datetime.date.fromisoformat(earliest)
    lim = (e + datetime.timedelta(days=2)).isoformat()
    ccs = [cc for cc, d in fs.items() if d <= lim]
    if len(ccs) < 3:
        continue
    if cats.get(aid) not in TOOLCATS:
        continue
    rel = rels.get(aid)
    age = None
    if rel:
        try:
            age = (datetime.date.fromisoformat(earliest) - datetime.date.fromisoformat(rel)).days
        except Exception:
            age = None
    rows.append((len(ccs), earliest, aid, age))
rows.sort(key=lambda x: (-x[0], x[1]))
print("  国家数  首现        上架天数  分类             App / 开发者")
for n, d, aid, age in rows:
    agestr = "%4d" % age if age is not None else "  ? "
    print("   %2d    %s   %s    %-14s %s / %s"
          % (n, d, agestr, cats.get(aid, "?")[:14], names.get(aid, "?")[:30],
             devs.get(aid, "?")[:26]))
print("  ...  合计 %d 款工具/生产力类 App 在 <=3 天内跨 >=3 市场冒头" % len(rows))

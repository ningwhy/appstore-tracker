#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""🔴 专题候选 · 两个问题的量化（第七轮裁定用）"""
import os
import sys
import json
import datetime
import collections

_HERE = os.path.dirname(os.path.abspath(__file__))
for _cand in (_HERE, os.path.dirname(_HERE)):
    if os.path.exists(os.path.join(_cand, "topic_signals.py")):
        BASE = _cand
        break
else:
    raise SystemExit("找不到 topic_signals.py")
sys.path.insert(0, BASE)

import topic_signals as TS              # noqa: E402

DATA = os.path.join(BASE, "data")


def dd(d):
    return datetime.date(int(d[:4]), int(d[4:6]), int(d[6:8]))


def rebase(evs, base_d):
    b = dd(base_d)
    out = []
    for e in evs:
        rd = e.get("rel_days")
        if isinstance(rd, int):
            e = dict(e)
            e["rel_days"] = rd + (b - dd(e["d"])).days
        out.append(e)
    return out


def sl(evs, base_d, w):
    if not w:
        return evs
    lo = (dd(base_d) - datetime.timedelta(days=w)).strftime("%Y%m%d")
    return [e for e in evs if lo <= e["d"] <= base_d]


def main():
    events = TS.load_events(DATA)
    dev_apps = TS.dev_app_counts(DATA, None)
    base = "20261123"
    days = sorted({e["d"] for e in events if e.get("sem") == "first_in_chart"})

    # ── 问题 1：frozen rel_days 的漂移影响 ──
    all_e = [e for e in events
             if e.get("sem") == "first_in_chart" and isinstance(e.get("rel_days"), int)]
    stale = [e for e in all_e
             if e["rel_days"] <= 365
             and (e["rel_days"] + (dd(base) - dd(e["d"])).days) > 365]
    print("【问题1】上架天数门槛漂移")
    print("  事件总数:", len(all_e))
    print("  frozen 口径算「新上架」但实际已超 365 天的条数:", len(stale),
          f"({100.0*len(stale)/max(1,len(all_e)):.1f}%)")
    for e in stale[:10]:
        act = e["rel_days"] + (dd(base) - dd(e["d"])).days
        print(f"    {e['d']} {e['cc']} {e['name'][:34]:<34} "
              f"frozen={e['rel_days']:<5} 实际={act}")

    # ── 问题 2：各窗口下的日均候选（生产默认阈值） ──
    print("\n【问题2】窗口长度 → 候选规模（生产默认 min_dev=3/purity=0.6/rel=365）")
    print("  window   日均候选   出现过的主题总数   最常见主题")
    for w in (0, 14, 21, 30, 45, 60):
        tot = 0
        universe = collections.Counter()
        for d in days:
            evs = rebase(sl(events, d, w), d)
            c = TS.build_candidates(evs, d, sem="first_in_chart", dev_apps=dev_apps)
            tot += len(c)
            for x in c:
                universe[x["theme"]] += 1
        top = universe.most_common(4)
        print(f"  {w:>5}   {tot/len(days):>7.2f}   {len(universe):>14}   "
              + ", ".join(f"{t}({n})" for t, n in top))

    # ── 问题 3：rel_max 730 是否引入老巨头 ──
    print("\n【问题3】rel_max=730 vs 365 的主题质量差（window=45）")
    for rm in (365, 730):
        TS.RELEASE_MAX_DAYS = rm
        evs = rebase(sl(events, base, 45), base)
        c = TS.build_candidates(evs, base, sem="first_in_chart", dev_apps=dev_apps)
        print(f"  rel_max={rm} -> {len(c)} 主题")
        for x in c:
            apps = [f"{a['name'][:26]}({a['cc']},rel{a['rel_days']})"
                    for a in x["apps"][:5]]
            print(f"     [{x['theme']}] dev={x['dev_count']} cc={x['n_countries']} "
                  f"pur={x['cat_purity']}")
            for a in apps:
                print(f"        - {a}")
    TS.RELEASE_MAX_DAYS = 365


if __name__ == "__main__":
    main()

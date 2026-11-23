#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
🔴 专题候选 · 持续性回测（与窗口无关的判据）
==========================================================================
🔴 为什么需要第二个脚本：
   第一个回测的 survive_7d / survive_14d 指标**与窗口长度强耦合**
   （window=14 → survive_14d=0.0；window=90 → 1.0）——
   这是「窗口越长主题活得越久」的平凡结论，**不能用来比阈值变体**。

   真正该问的是：**这个信号在触发之后，还在继续生长吗？**
   与窗口无关的判据 = 「主题在 D 日触发后，D+1 ~ D+14 期间
   该 token 是否还有**新增的合格事件**」：
     · 有新增 → 主题在生长 → 值得写一篇专题
     · 无新增 → 一次性噪声 → 不该占用一次专题配额

本脚本同时导出**每个变体触发了哪些具体主题**，供人工裁定
（放宽阈值引入的东西到底是真机会还是噪声）。

用法：
  python3 tools/backtest_topic_persist.py --data-dir <data> --out <json>
"""
import os
import sys
import json
import argparse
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


def _dd(d):
    return datetime.date(int(d[:4]), int(d[4:6]), int(d[6:8]))


def slice_window(events, data_date, window_days):
    if not window_days:
        return events
    lo = (_dd(data_date) - datetime.timedelta(days=window_days)).strftime("%Y%m%d")
    return [e for e in events if lo <= e["d"] <= data_date]


def rebase_rel_days(events, data_date):
    base = _dd(data_date)
    out = []
    for e in events:
        rd = e.get("rel_days")
        if isinstance(rd, int):
            e = dict(e)
            e["rel_days"] = rd + (base - _dd(e["d"])).days
        out.append(e)
    return out


def detect(events, data_date, window_days, sem, dev_apps,
           min_dev, purity, rel_max):
    saved = (TS.THEME_MIN_DEV, TS.THEME_MIN_CAT_PURITY, TS.RELEASE_MAX_DAYS)
    TS.THEME_MIN_DEV, TS.THEME_MIN_CAT_PURITY, TS.RELEASE_MAX_DAYS = \
        min_dev, purity, rel_max
    try:
        evs = rebase_rel_days(slice_window(events, data_date, window_days), data_date)
        cands = TS.build_candidates(evs, data_date, sem=sem, dev_apps=dev_apps)
        return {c["theme"]: c for c in cands}
    finally:
        TS.THEME_MIN_DEV, TS.THEME_MIN_CAT_PURITY, TS.RELEASE_MAX_DAYS = saved


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=os.path.join(BASE, "data"))
    ap.add_argument("--sem", default="first_in_chart")
    ap.add_argument("--out", default=os.path.join(BASE, "data", "_topic_persist.json"))
    args = ap.parse_args()

    events = TS.load_events(args.data_dir)
    dev_apps = TS.dev_app_counts(args.data_dir, None)
    days = sorted({e["d"] for e in events if e.get("sem") == args.sem})

    # 🔴 预先算好「每个 token 的事件时间线」，用于后续查「新增事件」
    tok_events = collections.defaultdict(list)
    for e in events:
        if e.get("sem") != args.sem:
            continue
        for t in set(TS._tokens(e.get("name") or "")):
            tok_events[t].append(e)

    print(json.dumps({"events": len(events), "tokens": len(tok_events),
                      "days": len(days)}, ensure_ascii=False), flush=True)

    WINDOWS = [14, 30, 45, 60]
    VARIANTS = [
        (2, 0.5, 365), (2, 0.5, 730), (2, 0.6, 365), (2, 0.6, 730),
        (3, 0.5, 730), (3, 0.6, 730),
    ]
    HORIZON = 14

    results = []
    for win in WINDOWS:
        for (md, pu, rm) in VARIANTS:
            # 逐日检测，记录「主题首次触发的日子」
            first_trigger = {}      # theme -> 首次触发日
            daily = {}
            for d in days:
                cands = detect(events, d, win, args.sem, dev_apps, md, pu, rm)
                daily[d] = sorted(cands.keys())
                for t in cands:
                    first_trigger.setdefault(t, d)

            # 持续性：触发后 HORIZON 天内该 token 是否还有新增事件
            persistent = 0
            total = 0
            detail = {}
            for t, d0 in first_trigger.items():
                hi = (_dd(d0) + datetime.timedelta(days=HORIZON)).strftime("%Y%m%d")
                nxt = [e for e in tok_events.get(t, [])
                       if d0 < e["d"] <= hi]
                total += 1
                if nxt:
                    persistent += 1
                detail[t] = {
                    "trigger_day": d0,
                    "later_events": len(nxt),
                    "later_days": sorted({e["d"] for e in nxt})[:6],
                    "later_apps": sorted({e["name"] for e in nxt})[:4],
                }

            # 新触发率：每天有多少主题「首次达成阈值」
            new_per_day = []
            prev = set()
            for d in days:
                cur = set(daily[d])
                new_per_day.append(len(cur - prev))
                prev = cur
            nz = [n for n in new_per_day if n > 0]

            rec = {
                "window": win, "min_dev": md, "purity": pu, "rel_max": rm,
                "theme_universe": total,
                "persistent": persistent,
                "persist_rate": round(persistent / max(1, total), 3),
                "new_trigger_days": len(nz),
                "new_per_day_avg": round(sum(new_per_day) / max(1, len(new_per_day)), 3),
                "new_trigger_max": max(new_per_day) if new_per_day else 0,
                "detail": detail,
            }
            results.append(rec)
            print(json.dumps({k: v for k, v in rec.items() if k != "detail"},
                             ensure_ascii=False), flush=True)

    out = {"meta": {"sem": args.sem, "horizon": HORIZON, "windows": WINDOWS,
                    "variants": VARIANTS, "events": len(events)},
           "results": results}
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps({"ok": True, "out": args.out}, ensure_ascii=False))


if __name__ == "__main__":
    main()

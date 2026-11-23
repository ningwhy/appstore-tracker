#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
🔴 专题候选触发机制 · 回测（前向验证）
==========================================================================
第七轮诊断出的核心问题：
  生产口径 build_candidates 只有上界（e.d <= data_date），**没有下界窗口**
  → meta.params 里写着 "window_days": 7，实际却是 88 天历史累积。
  → 后果：首批主题永久占位，后来者挤不进来；候选池只会单调增长。

本脚本用**前向验证**回答三件事（不靠拍脑袋调参）：

  Q1 窗口多长？   → 每个窗口下的日均候选数 + 新主题触发率
  Q2 阈值放不放？ → THEME_MIN_DEV 3→2 是否引入噪声
  Q3 候选持久吗？ → 检测日 D 的候选，在 D+7 / D+14 是否仍存活
                    （存活 = 该主题在后续窗口仍有新增事件；
                      消失 = 一次性噪声，不值得写一篇专题）

🔴 口径纪律：
  · 直接 import 生产模块 topic_signals，复用它的判定逻辑，
    只在外层加「时间切片」与「上架天数按基准日重算」。
  · 上架天数必须**按基准日重算**：
    事件里存的 rel_days 是「事件发生当天」冻结的值，
    不重算的话，同一条 88 天前的事件在今天看仍然是「上架 5 天」→ 假新鲜。
    精确公式：rel_days_asof = rel_days + (data_date - event_date).days
"""
import os
import sys
import json
import argparse
import datetime
import collections

# 🔴 BASE 必须按「能找到 topic_signals.py」推导（脚本可能放在项目根或 tools/）
_HERE = os.path.dirname(os.path.abspath(__file__))
for _cand in (_HERE, os.path.dirname(_HERE)):
    if os.path.exists(os.path.join(_cand, "topic_signals.py")):
        BASE = _cand
        break
else:
    raise SystemExit("找不到 topic_signals.py（BASE 推导失败）")
sys.path.insert(0, BASE)

import topic_signals as TS              # noqa: E402


def _dd(d):
    return datetime.date(int(d[:4]), int(d[4:6]), int(d[6:8]))


def slice_window(events, data_date, window_days):
    """滚动窗口切片：[data_date - window_days, data_date]。window_days=0 → 不设下界。"""
    if not window_days:
        return events
    lo = (_dd(data_date) - datetime.timedelta(days=window_days)).strftime("%Y%m%d")
    return [e for e in events if lo <= e["d"] <= data_date]


def rebase_rel_days(events, data_date):
    """🔴 把上架天数按基准日重算 —— 否则旧事件的「上架天数」是冻结值。"""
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
           min_dev=None, purity=None, rel_max=None, rebase=True):
    """跑一次候选检测，返回 {theme: cand}。参数为 None 时用生产默认。"""
    saved = (TS.THEME_MIN_DEV, TS.THEME_MIN_CAT_PURITY, TS.RELEASE_MAX_DAYS)
    if min_dev is not None:
        TS.THEME_MIN_DEV = min_dev
    if purity is not None:
        TS.THEME_MIN_CAT_PURITY = purity
    if rel_max is not None:
        TS.RELEASE_MAX_DAYS = rel_max
    try:
        evs = slice_window(events, data_date, window_days)
        if rebase:
            evs = rebase_rel_days(evs, data_date)
        cands = TS.build_candidates(evs, data_date, sem=sem, dev_apps=dev_apps)
        return {c["theme"]: c for c in cands}
    finally:
        TS.THEME_MIN_DEV, TS.THEME_MIN_CAT_PURITY, TS.RELEASE_MAX_DAYS = saved


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=os.path.join(BASE, "data"))
    ap.add_argument("--sem", default="first_in_chart")
    ap.add_argument("--out", default=os.path.join(BASE, "data", "_topic_backtest.json"))
    args = ap.parse_args()

    events = TS.load_events(args.data_dir)
    dev_apps = TS.dev_app_counts(args.data_dir, None)
    days = sorted({e["d"] for e in events if e.get("sem") == args.sem})
    print(json.dumps({"events": len(events), "devs": len(dev_apps),
                      "days": len(days), "first": days[0], "last": days[-1]},
                     ensure_ascii=False), flush=True)

    # ── 网格 ──
    # 窗口：0=累积(现状) / 14 / 30 / 45 / 60 / 90
    WINDOWS = [0, 14, 30, 45, 60, 90]
    # 阈值变体：(min_dev, purity, rel_max)
    VARIANTS = [
        (3, 0.6, 365),          # 生产默认
        (2, 0.6, 365),          # 放宽独立开发者数
        (2, 0.5, 365),          # 再放宽纯度
        (2, 0.6, 730),          # 放宽上架天数
        (2, 0.5, 730),          # 三个都放宽
        (3, 0.5, 730),
        (2, 0.4, 730),
    ]

    # 前向验证：只看 D+14 仍有数据的检测日
    horizon = 14
    eval_days = [d for d in days if _dd(d) + datetime.timedelta(days=horizon) <= _dd(days[-1])]
    print(json.dumps({"eval_days": len(eval_days),
                      "eval_range": [eval_days[0], eval_days[-1]] if eval_days else None},
                     ensure_ascii=False), flush=True)

    results = []
    for win in WINDOWS:
        for (md, pu, rm) in VARIANTS:
            per_day = []
            for d in eval_days:
                cands = detect(events, d, win, args.sem, dev_apps,
                               min_dev=md, purity=pu, rel_max=rm)
                per_day.append({"d": d, "themes": sorted(cands.keys())})

            # 触发率：相对前一日「新增出现的 theme」
            n_new = 0
            n_cand = 0
            prev = set()
            for r in per_day:
                cur = set(r["themes"])
                n_new += len(cur - prev)
                n_cand += len(cur)
                prev = cur

            # 持久性：D+14 时该 theme 是否还在候选池里
            by_day = {r["d"]: set(r["themes"]) for r in per_day}
            day_list = [r["d"] for r in per_day]
            alive14 = 0
            alive7 = 0
            total = 0
            for i, d in enumerate(day_list):
                if i + 14 >= len(day_list):
                    continue
                future = by_day[day_list[i + 14]]
                total += len(by_day[d])
                alive14 += len(by_day[d] & future)
                if i + 7 < len(day_list):
                    alive7 += len(by_day[d] & by_day[day_list[i + 7]])
            rec = {
                "window": win, "min_dev": md, "purity": pu, "rel_max": rm,
                "days": len(per_day),
                "avg_cands": round(n_cand / max(1, len(per_day)), 2),
                "new_per_day": round(n_new / max(1, len(per_day)), 2),
                "new_total": n_new,
                "survive_7d": round(alive7 / max(1, total), 3) if total else None,
                "survive_14d": round(alive14 / max(1, total), 3) if total else None,
                "theme_universe": len({t for r in per_day for t in r["themes"]}),
            }
            results.append(rec)
            print(json.dumps(rec, ensure_ascii=False), flush=True)

    out = {"meta": {"sem": args.sem, "horizon": horizon,
                    "eval_days": len(eval_days), "events": len(events),
                    "devs": len(dev_apps),
                    "windows": WINDOWS, "variants": VARIANTS},
           "results": results}
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps({"ok": True, "out": args.out}, ensure_ascii=False))


if __name__ == "__main__":
    main()

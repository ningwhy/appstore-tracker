#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
🔴 专题候选触发频率诊断（第七轮）
==========================================================================
回答两个问题：
  Q1 当前生产口径（无下界窗口）下，候选池随时间怎么变？
     → 是不是「首批主题永久占位、后来者挤不进」
  Q2 加上滚动窗口（下界 = data_date - WINDOW_DAYS）后，日均候选数是多少？

🔴 铁律：**回测口径必须与生产完全对齐**，否则结论不可迁移。
   本脚本直接 import 生产模块 topic_signals，复用它的
   build_candidates / dev_app_counts / index_snapshots，
   只在外层加「时间切片」——不改任何判定逻辑。

用法（在服务器上跑，data-dir 指向真实快照目录）：
  python3 tools/probe_topic_freq.py --data-dir /www/wwwroot/opening/data \
      --mode daily            # 日频时间序列（Q1+Q2）
  python3 tools/probe_topic_freq.py --data-dir ... --mode variants  # 阈值变体扫描
"""
import os
import sys
import json
import argparse
import datetime
import collections

# 🔴 本脚本可能被放在项目根目录（服务器上直接传过来跑），
#    也可能放在 tools/ 子目录 → BASE 必须按「能找到 topic_signals.py」推导，
#    不能写死 dirname(dirname(__file__))（那样在根目录跑会指向上一级）。
_HERE = os.path.dirname(os.path.abspath(__file__))
for _cand in (_HERE, os.path.dirname(_HERE)):
    if os.path.exists(os.path.join(_cand, "topic_signals.py")):
        BASE = _cand
        break
else:
    raise SystemExit("找不到 topic_signals.py（BASE 推导失败）")
sys.path.insert(0, BASE)

import topic_signals as TS              # noqa: E402


def slice_window(events, data_date, window_days):
    """模拟「滚动窗口」：只保留 [data_date - window_days, data_date] 内的事件。

    🔴 生产代码 build_candidates 只有上界（e.d <= data_date），没有下界。
       这个函数用于回答「如果加上界会怎样」，**不修改生产逻辑**。
    """
    if not window_days:
        return events
    d0 = TS._d_obj(data_date)
    lo = (d0 - datetime.timedelta(days=window_days)).strftime("%Y%m%d")
    return [e for e in events if lo <= e["d"] <= data_date]


def run_daily(data_dir, window_days_list, sem, out_path):
    """日频时间序列：对每个有事件的日期，算一次候选池。"""
    events = TS.load_events(data_dir)
    dev_apps = TS.dev_app_counts(data_dir, None)
    print(json.dumps({"events": len(events), "devs": len(dev_apps),
                      "sem": sem}, ensure_ascii=False), flush=True)

    # 有事件的日期序列
    days = sorted({e["d"] for e in events if e.get("sem") == sem})
    print(json.dumps({"days_with_events": len(days),
                      "first": days[0] if days else None,
                      "last": days[-1] if days else None},
                     ensure_ascii=False), flush=True)

    rows = []
    for d in days:
        rec = {"d": d}
        for wd in window_days_list:
            evs = slice_window(events, d, wd)
            cands = TS.build_candidates(evs, d, sem=sem, dev_apps=dev_apps)
            key = f"win{wd}"
            rec[key] = len(cands)
            rec[key + "_themes"] = [c["theme"] for c in cands]
        rows.append(rec)
        print(json.dumps(rec, ensure_ascii=False), flush=True)

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"meta": {"sem": sem, "window_days_list": window_days_list,
                            "events": len(events), "devs": len(dev_apps),
                            "days": len(days)},
                   "rows": rows}, f, ensure_ascii=False, indent=1)
    print(json.dumps({"ok": True, "out": out_path}, ensure_ascii=False))


def run_variants(data_dir, window_days, sem, out_path):
    """阈值变体扫描：THEME_MIN_DEV / THEME_MIN_CAT_PURITY / RELEASE_MAX_DAYS。"""
    events = TS.load_events(data_dir)
    dev_apps = TS.dev_app_counts(data_dir, None)
    days = sorted({e["d"] for e in events if e.get("sem") == sem})

    # 生产默认
    DEF = (TS.THEME_MIN_DEV, TS.THEME_MIN_CAT_PURITY, TS.RELEASE_MAX_DAYS)
    grid = []
    for mindev in (2, 3, 4):
        for purity in (0.5, 0.6, 0.7):
            for relmax in (365, 730, 10 ** 6):
                grid.append((mindev, purity, relmax))

    # 逐变体，逐日算候选（用最后一天 + 若干采样日）
    sample = days[-1:] + days[-5:-4] + days[-10:-9] + days[-20:-19] + days[-40:-39]
    sample = [d for d in sample if d]
    out = {"meta": {"sem": sem, "window_days": window_days,
                    "sample_days": sample, "default": DEF}, "variants": []}
    print(json.dumps({"sample_days": sample}, ensure_ascii=False), flush=True)

    for (mindev, purity, relmax) in grid:
        TS.THEME_MIN_DEV = mindev
        TS.THEME_MIN_CAT_PURITY = purity
        TS.RELEASE_MAX_DAYS = relmax
        per_day = []
        themes = set()
        for d in sample:
            evs = slice_window(events, d, window_days)
            cands = TS.build_candidates(evs, d, sem=sem, dev_apps=dev_apps)
            per_day.append({"d": d, "n": len(cands),
                            "themes": [c["theme"] for c in cands]})
            themes.update(c["theme"] for c in cands)
        rec = {"min_dev": mindev, "purity": purity, "rel_max": relmax,
               "per_day": per_day,
               "avg": round(sum(x["n"] for x in per_day) / max(1, len(per_day)), 2),
               "union_themes": sorted(themes)}
        out["variants"].append(rec)
        print(json.dumps(rec, ensure_ascii=False), flush=True)

    # 还原生产默认
    TS.THEME_MIN_DEV, TS.THEME_MIN_CAT_PURITY, TS.RELEASE_MAX_DAYS = DEF
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps({"ok": True, "out": out_path}, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=os.path.join(BASE, "data"))
    ap.add_argument("--mode", default="daily", choices=["daily", "variants"])
    ap.add_argument("--window-days", type=int, default=7)
    ap.add_argument("--sem", default="first_in_chart")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    out = args.out or os.path.join(BASE, "data", f"_topic_freq_{args.mode}.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if args.mode == "daily":
        run_daily(args.data_dir, [0, 3, 7, 14, 30], args.sem, out)
    else:
        run_variants(args.data_dir, args.window_days, args.sem, out)


if __name__ == "__main__":
    main()

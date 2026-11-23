#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""测 raw 路径各阶段的内存与耗时（第五次停摆 = raw 路径打挂）。

分阶段测量，定位到底是 build_history 还是 compute_similar(O(N²)) 吃内存。

用法：python3 tools/bench_raw_path.py 2026-08-31
"""
import json
import os
import resource
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATE = sys.argv[1] if len(sys.argv) > 1 else "2026-08-31"

CHILD = r'''
import json, os, resource, sys, time
sys.path.insert(0, "__BASE__")
DATE = __DATE__
def rss():
    v = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return v/(1024.0*1024.0) if sys.platform=="darwin" else v/1024.0
import generate_raw as rawmod

marks = []
def mark(name, t0):
    marks.append({"stage": name, "rss_mb": round(rss(), 1), "secs": round(time.time()-t0, 2)})

t0 = time.time()
apps, data_date, n_seg = rawmod.build_apps(DATE)
mark("build_apps", t0)

t0 = time.time()
hist_map, app_segs, market_first, seg_first = rawmod.build_history(with_segs=True, with_market=True)
mark("build_history", t0)

t0 = time.time()
cdays = rawmod.collect_calendar(rawmod.DATA)
mark("collect_calendar", t0)

t0 = time.time()
rawmod.compute_chart_stats(hist_map, apps, data_date, cdays, app_segs, market_first, seg_first)
mark("compute_chart_stats", t0)

t0 = time.time()
sim_map = rawmod.compute_similar(apps, limit=8)
mark("compute_similar(O(N^2))", t0)

t0 = time.time()
hist_out = {a["id"]: hist_map[a["id"]] for a in apps if a["id"] in hist_map}
payload = {"apps": apps, "hist": hist_out, "sim": sim_map,
           "countryMeta": [{"c": c[0]} for c in rawmod.feed.COUNTRIES],
           "nSeg": n_seg, "dataDate": data_date, "catZh": {}}
mark("build_payload", t0)

t0 = time.time()
js = json.dumps(payload, ensure_ascii=False)
mark("json.dumps", t0)

sys.stdout.write(json.dumps({
    "marks": marks,
    "n_apps": len(apps),
    "n_sim": len(sim_map),
    "payload_mb": round(len(js)/1024.0/1024.0, 2),
    "hist_entries": sum(len(v) for v in hist_map.values()),
}, ensure_ascii=False))
'''.replace("__BASE__", repr(BASE)).replace("__DATE__", repr(DATE))


def main():
    p = subprocess.run([sys.executable, "-c", CHILD], capture_output=True, text=True, cwd=BASE)
    if p.returncode != 0:
        print("failed:\n" + p.stderr[-3000:])
        return 1
    d = json.loads(p.stdout)
    print("=== raw 路径分阶段实测 (%s) ===" % DATE)
    print("  App 数 = %d | payload = %.1f MB | 轨迹条目 = %d"
          % (d["n_apps"], d["payload_mb"], d["hist_entries"]))
    print()
    prev = 0.0
    for m in d["marks"]:
        print("  %-26s RSS %7.1f MB (Δ %+7.1f)  %6.2fs"
              % (m["stage"], m["rss_mb"], m["rss_mb"] - prev, m["secs"]))
        prev = m["rss_mb"]
    print()
    peak = max(m["rss_mb"] for m in d["marks"])
    slowest = max(d["marks"], key=lambda m: m["secs"])
    print("  峰值 RSS = %.1f MB | 最慢阶段 = %s (%.2fs)"
          % (peak, slowest["stage"], slowest["secs"]))
    import glob
    n_local = len(glob.glob(os.path.join(BASE, "data", "snapshot_*.json")))
    print("  本地 %d 份 → 服务器 5441 份 (%.1f×)" % (n_local, 5441.0/n_local))
    print("  → 线性外推峰值 ≈ %.0f MB（若 O(N²) 部分不随快照数放大则更高）"
          % (peak * 5441.0/n_local))
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""测 build_history（第四次停摆真凶）的真实内存与耗时。

关键点：服务器上 _compute_rising_signals 调 load_data(today) 与 load_data(lookback)
是**两个不同的 CACHE key** → build_history 会被完整跑**两次**，且两次结果同时常驻。
本地 benchmark 若只调一次（命中缓存）会严重低估。

用法：python3 tools/bench_build_history.py
"""
import json
import os
import resource
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CHILD = r'''
import json, os, resource, sys, time
sys.path.insert(0, "__BASE__")
def rss():
    v = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return v/(1024.0*1024.0) if sys.platform=="darwin" else v/1024.0
import generate_raw as rawmod
r0 = rss()
t0 = time.time()
hist, segs, mfirst, sfirst = rawmod.build_history(with_segs=True, with_market=True)
t_hist = time.time() - t0
r1 = rss()
t0 = time.time()
cdays = rawmod.collect_calendar(rawmod.DATA)
t_cal = time.time() - t0
r2 = rss()
sys.stdout.write(json.dumps({
    "rss_start": round(r0, 1),
    "rss_after_hist": round(r1, 1),
    "rss_after_cal": round(r2, 1),
    "t_hist": round(t_hist, 2),
    "t_cal": round(t_cal, 2),
    "n_hist_apps": len(hist),
    "n_hist_entries": sum(len(v) for v in hist.values()),
    "n_app_segs": len(segs),
    "n_market_first": len(mfirst),
    "n_seg_first": len(sfirst),
    "n_calendar": len(cdays),
}))
'''.replace("__BASE__", repr(BASE))


def main():
    p = subprocess.run([sys.executable, "-c", CHILD], capture_output=True, text=True, cwd=BASE)
    if p.returncode != 0:
        print("failed:\n" + p.stderr[-3000:])
        return 1
    d = json.loads(p.stdout)
    print("=== build_history 实测（= 第四次整机停摆的真凶）===")
    print("  快照数（本地）        : %s" % d.get("n_hist_apps", "-"))
    print("  轨迹条目数            : %d" % d["n_hist_entries"])
    print("  App→段归属表          : %d 项" % d["n_app_segs"])
    print("  market_first          : %d 项" % d["n_market_first"])
    print("  seg_first             : %d 项" % d["n_seg_first"])
    print("  采集日历（天）        : %d" % d["n_calendar"])
    print()
    print("  RSS 起点              : %.1f MB" % d["rss_start"])
    print("  RSS after build_history: %.1f MB  (Δ +%.1f MB, 耗时 %.2fs)" % (
        d["rss_after_hist"], d["rss_after_hist"] - d["rss_start"], d["t_hist"]))
    print("  RSS after collect_cal : %.1f MB  (Δ +%.1f MB, 耗时 %.2fs)" % (
        d["rss_after_cal"], d["rss_after_cal"] - d["rss_after_hist"], d["t_cal"]))
    print()
    # 外推：服务器 5441 份 vs 本地
    import glob
    n_local = len(glob.glob(os.path.join(BASE, "data", "snapshot_*.json")))
    delta = d["rss_after_cal"] - d["rss_start"]
    print("  本地快照数            : %d" % n_local)
    print("  服务器快照数（已知）  : 5441  (%.1f×)" % (5441.0 / max(n_local, 1)))
    print("  → 线性外推 build_history 内存 ≈ %.0f MB" % (delta * 5441.0 / max(n_local, 1)))
    print("  → 服务器上 today+lookback 两次同时常驻 ≈ %.0f MB" % (
        delta * 5441.0 / max(n_local, 1) * 2))
    print("  → 物理内存 1963MB，余量 %d MB" % (1963 - delta * 5441.0 / max(n_local, 1) * 2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

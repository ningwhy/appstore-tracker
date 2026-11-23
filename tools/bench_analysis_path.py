#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对比 analysis 路径在「有/无 chart stats」下的耗时与内存。

这是第四次整机停摆的定量证据：
  analysis → _srv._build_rising_stars → _compute_rising_signals
          → load_data(today) + load_data(lookback)
          → 两次全量 build_history 扫描（服务器 5441 份快照）

用法：python3 tools/bench_analysis_path.py 2026-08-31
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
BASE = "__BASE__"
sys.path.insert(0, BASE)
DATE = __DATE__
USE_STATS = "__USE_STATS__" == "True"
def rss():
    v = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return v/(1024.0*1024.0) if sys.platform=="darwin" else v/1024.0
import api_server as srv
# 让 _compute_rising_signals 走指定分支
if not USE_STATS:
    orig = srv.load_data
    def patched(d=None, with_chart_stats=True, **kw):
        return orig(d, with_chart_stats=False, **kw)
    srv.load_data = patched
t0 = time.time()
apps, meta, _ = srv.load_data(DATE)
t_load = time.time() - t0
t0 = time.time()
cands = srv._build_rising_stars(apps, limit=15, today_date=DATE)
t_rs = time.time() - t0
sys.stdout.write(json.dumps({
    "rss_mb": round(rss(), 1),
    "t_load": round(t_load, 2),
    "t_rising": round(t_rs, 2),
    "n_apps": len(apps),
    "n_cands": len(cands),
    "cand_ids": [c.get("id") for c in cands],
    "cand_scores": [c.get("score") for c in cands],
}))
'''


def run(use_stats):
    src = (CHILD.replace("__BASE__", repr(BASE))
                 .replace("__DATE__", repr(DATE))
                 .replace("__USE_STATS__", repr("True" if use_stats else "False")))
    p = subprocess.run([sys.executable, "-c", src],
                       capture_output=True, text=True, cwd=BASE)
    if p.returncode != 0:
        print("child failed:\n" + p.stderr[-3000:])
        return None
    return json.loads(p.stdout)


def main():
    old = run(True)
    new = run(False)
    if not old or not new:
        return 1
    print("=== 第四次停摆根因的定量验证（analysis 上升信号路径）===")
    print()
    print("%-34s %10s %10s %10s %8s" % ("", "RSS(MB)", "load(s)", "rising(s)", "候选数"))
    print("%-34s %10.1f %10.2f %10.2f %8d" % (
        "旧(含全量 build_history)", old["rss_mb"], old["t_load"], old["t_rising"], old["n_cands"]))
    print("%-34s %10.1f %10.2f %10.2f %8d" % (
        "新(跳过全量扫描)", new["rss_mb"], new["t_load"], new["t_rising"], new["n_cands"]))
    print()
    print("RSS   : %.1f → %.1f MB (降幅 %.1f%%)" % (
        old["rss_mb"], new["rss_mb"],
        (old["rss_mb"] - new["rss_mb"]) / old["rss_mb"] * 100 if old["rss_mb"] else 0))
    print("耗时  : %.2fs → %.2fs (降幅 %.1f%%)" % (
        old["t_load"] + old["t_rising"], new["t_load"] + new["t_rising"],
        (old["t_load"] + old["t_rising"] - new["t_load"] - new["t_rising"])
        / (old["t_load"] + old["t_rising"]) * 100))
    print()
    same_ids = old["cand_ids"] == new["cand_ids"]
    same_sc = old["cand_scores"] == new["cand_scores"]
    print("候选名单一致 : %s" % ("✅ 完全一致" if same_ids else "❌ 有差异"))
    print("候选分数一致 : %s" % ("✅ 完全一致" if same_sc else "❌ 有差异"))
    if not same_ids:
        print("  旧:", old["cand_ids"])
        print("  新:", new["cand_ids"])
    if not same_sc:
        print("  旧:", old["cand_scores"])
        print("  新:", new["cand_scores"])
    return 0 if (same_ids and same_sc) else 1


if __name__ == "__main__":
    sys.exit(main())

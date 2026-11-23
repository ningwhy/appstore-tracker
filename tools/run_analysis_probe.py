#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地跑 analysis 单日路径，测 RSS（模拟 cron 每日 09:00 的那条路径）。

用法：python3 tools/run_analysis_probe.py 2026-08-31
"""
import os
import resource
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)


def rss():
    v = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return v / (1024.0 * 1024.0) if sys.platform == "darwin" else v / 1024.0


date = sys.argv[1] if len(sys.argv) > 1 else "2026-08-31"

import mem_guard
mem_guard.install(limit_mb=1200)

t0 = time.time()
import generate_analysis as ga
ga.main(date)
print("=== analysis 单日路径完成 (%s) ===" % date)
print("RSS %.1f MB | 耗时 %.1fs" % (rss(), time.time() - t0))

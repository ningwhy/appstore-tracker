#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""推算服务器上 analysis 路径的内存预算（修复前 vs 修复后）。

基于本地实测值做线性外推，验证修复是否足以在 1963MB 物理内存上站稳。

用法：python3 tools/calc_server_memory_budget.py
"""
import glob
import os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ---- 本地实测（tools/bench_build_history.py，592 份快照）----
LOCAL_SNAPS = 592
LOCAL_BUILD_HISTORY_DELTA_MB = 36.3   # build_history 单独造成的 RSS 增量
LOCAL_LOADDATA_STATS_MB = 77.4        # load_data(with_chart_stats=True) 单次 RSS
LOCAL_LOADDATA_NOSTATS_MB = 53.8      # load_data(with_chart_stats=False) 单次 RSS

# ---- 服务器实测 ----
SERVER_SNAPS = 5441
SERVER_PHYS_MB = 1963
SERVER_API_SERVER_MB = 538   # api_server 常驻进程 RSS（20:57 实测 %MEM 26.7）
SERVER_NGINX_SSHD_MB = 600   # 留给 nginx/sshd/cloudflared/YunJing 的余量

RATIO = SERVER_SNAPS / float(LOCAL_SNAPS)


def main():
    print("=== 服务器内存预算推算（analysis 单日路径）===")
    print()
    print("本地基准：%d 份快照 | 服务器：%d 份（放大 %.1f×）"
          % (LOCAL_SNAPS, SERVER_SNAPS, RATIO))
    print()

    # ---------- 修复前 ----------
    hist_server = LOCAL_BUILD_HISTORY_DELTA_MB * RATIO
    before = {
        "build_history 两次扫描常驻": hist_server * 2,
        "load_data 常驻数据(含 apps/meta/segments)": (LOCAL_LOADDATA_STATS_MB - 29.3) * RATIO,
        "api_server 常驻": SERVER_API_SERVER_MB,
        "其余(解释器+lookup缓存+三榜 groups)": 250,
    }
    before_total = sum(before.values())

    # ---------- 修复后 ----------
    after = {
        "build_history 扫描": 0,          # ← 被 with_chart_stats=False 完全跳过
        "load_data 常驻数据(轻量路径)": (LOCAL_LOADDATA_NOSTATS_MB - 29.3) * RATIO,
        "api_server 常驻": SERVER_API_SERVER_MB,
        "其余(解释器+lookup缓存+三榜 groups)": 250,
    }
    after_total = sum(after.values())

    print("── 修复前 ──")
    for k, v in before.items():
        print("  %-42s %8.0f MB" % (k, v))
    print("  %-42s %8.0f MB" % ("合计", before_total))
    over_before = before_total + SERVER_NGINX_SSHD_MB - SERVER_PHYS_MB
    print("  加上 nginx/sshd 余量 %dMB → %s"
          % (SERVER_NGINX_SSHD_MB,
             ("**超出物理内存 %.0f MB → 触发内核 OOM → 杀掉 sshd/nginx**" % over_before)
             if over_before > 0 else "仍在物理内存内"))
    print()

    print("── 修复后 ──")
    for k, v in after.items():
        print("  %-42s %8.0f MB" % (k, v))
    print("  %-42s %8.0f MB" % ("合计", after_total))
    over_after = after_total + SERVER_NGINX_SSHD_MB - SERVER_PHYS_MB
    print("  加上 nginx/sshd 余量 %dMB → %s"
          % (SERVER_NGINX_SSHD_MB,
             ("**仍超出 %.0f MB**" % over_after) if over_after > 0
             else "✅ 在物理内存内，余量 %.0f MB" % (-over_after)))
    print()
    print("对照 mem_guard 硬上限 1200MB / 软阈值 1020MB：")
    if after_total > 1020:
        print("  ⚠ 修复后预计 %.0fMB **超过软阈值 1020MB** → 护栏会自杀（进程退出而非压死机器）"
              % after_total)
        print("    → 这是**可接受的失败模式**（进程自己死，机器不死），但意味着仍需进一步压缩。")
    else:
        print("  ✅ 修复后预计 %.0fMB < 软阈值 1020MB → 护栏不会触发" % after_total)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

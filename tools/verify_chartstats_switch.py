#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""验证 load_data(with_chart_stats=False) 的内存收益与输出等价性。

背景（2026-11-22 第四次整机停摆）：
  generate_analysis 通过 _srv._build_rising_stars → _compute_rising_signals
  → load_data(today) + load_data(lookback) 触发**两次**全量 build_history
  扫描（服务器 5441 份快照），这是 analysis 打爆内存而 report（462MB）
  安然无恙的全部差异。

用法：
  python3 tools/verify_chartstats_switch.py measure   # 测内存（分进程）
  python3 tools/verify_chartstats_switch.py equiv    # 测输出等价
"""
import json
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

DATE = sys.argv[2] if len(sys.argv) > 2 else "2026-08-31"


def _rss_mb():
    import resource
    v = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return v / (1024.0 * 1024.0) if sys.platform == "darwin" else v / 1024.0


def _child(with_stats):
    """子进程：加载一天数据并打印 RSS + 关键字段摘要。"""
    import api_server as srv
    apps, meta, _ = srv.load_data(DATE, with_chart_stats=with_stats)
    out = {
        "n_apps": len(apps),
        "data_date": meta.get("data_date"),
        "total_apps": meta.get("total_apps"),
        "watch_total": meta.get("watch", {}).get("total"),
        # 上升信号算法真正读到的六个字段
        "signals": [
            [a.get("id"), a.get("bestRank"), a.get("releaseDays"),
             sorted(a.get("countries", [])), sorted(a.get("charts", [])),
             a.get("ratingCount"), a.get("isWatch")]
            for a in sorted(apps, key=lambda x: str(x.get("id")))
        ],
        # 上榜维度（只有 with_chart_stats=True 才有）
        "chart_stats_sample": [
            [a.get("id"), a.get("chartDays"), a.get("streakDays"),
             a.get("chartFirst"), a.get("chartFirstToday"),
             a.get("chartReentryToday"), a.get("marketFirstToday"),
             a.get("segFirstToday")]
            for a in sorted(apps, key=lambda x: str(x.get("id")))[:50]
        ],
        "rss_mb": round(_rss_mb(), 1),
    }
    sys.stdout.write(json.dumps(out, ensure_ascii=False))


def cmd_measure():
    res = {}
    for flag, label in ((True, "with_chart_stats=True (旧)"),
                         (False, "with_chart_stats=False (新)")):
        p = subprocess.run(
            [sys.executable, os.path.abspath(__file__), "child", DATE],
            env=dict(os.environ, PROBE_FLAG="1" if flag else "0"),
            capture_output=True, text=True)
        if p.returncode != 0:
            print("child(%s) failed:\n%s" % (label, p.stderr[-2000:]))
            return 1
        res[flag] = json.loads(p.stdout)
    old = res[True]
    new = res[False]
    print("=== 内存 ===")
    print("  with_chart_stats=True  (旧路径, 含全量 build_history): RSS %.1f MB" % old["rss_mb"])
    print("  with_chart_stats=False (新路径, 跳过全量扫描)      : RSS %.1f MB" % new["rss_mb"])
    if old["rss_mb"] > 0:
        print("  降幅: %.1f%%" % ((old["rss_mb"] - new["rss_mb"]) / old["rss_mb"] * 100))
    print()
    print("=== 输出等价性（上升信号算法真正读的字段）===")
    same = old["signals"] == new["signals"]
    print("  n_apps  旧=%d  新=%d  %s" % (old["n_apps"], new["n_apps"],
                                        "✅ 一致" if old["n_apps"] == new["n_apps"] else "❌ 不一致"))
    print("  signals 六字段全量逐条比对: %s" % ("✅ 完全一致" if same else "❌ 有差异"))
    if not same:
        for a, b in zip(old["signals"], new["signals"]):
            if a != b:
                print("    旧:", a)
                print("    新:", b)
                break
    print("  meta.watch.total  旧=%s 新=%s  %s" % (
        old["watch_total"], new["watch_total"],
        "✅" if old["watch_total"] == new["watch_total"] else "❌"))
    print()
    print("=== 上榜维度（新路径应为 None，属预期差异）===")
    s = new["chart_stats_sample"][0] if new["chart_stats_sample"] else []
    print("  新路径首条 chart stats:", s)
    print("  旧路径首条 chart stats:", old["chart_stats_sample"][0] if old["chart_stats_sample"] else [])
    return 0 if same else 1


def cmd_equiv():
    # 直接比较两个子进程的 JSON
    outs = {}
    for flag in (True, False):
        p = subprocess.run(
            [sys.executable, os.path.abspath(__file__), "child", DATE],
            env=dict(os.environ, PROBE_FLAG="1" if flag else "0"),
            capture_output=True, text=True)
        outs[flag] = json.loads(p.stdout)
    print(json.dumps({
        "signals_equal": outs[True]["signals"] == outs[False]["signals"],
        "rss_old": outs[True]["rss_mb"],
        "rss_new": outs[False]["rss_mb"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "measure"
    if mode == "child":
        _child(os.environ.get("PROBE_FLAG", "1") == "1")
    elif mode == "equiv":
        sys.exit(cmd_equiv())
    else:
        sys.exit(cmd_measure())

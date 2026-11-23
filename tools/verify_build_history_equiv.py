"""build_history 两趟流式改造的**等价性验证**（第五次整机停摆后新增）。

背景
----
`generate_raw.py:build_history` 旧实现自称「流式扫描」，但代码是：

    by_date[ts][key] = d        # ← 把整份快照 dict 存进 by_date

→ by_date 仍然**同时持有全部快照的完整内容**。服务器 5441 份 × 64.9KB
解析成 Python dict 后 ≈ 1.2GB，在 1963MB 物理内存里余量极薄 → 第五次停摆。

新实现改为真正两趟：
  第 1 趟只解析文件名，选出每个 (日期, 段) 的最新一份（零 json.load）
  第 2 趟逐份 json.load，提取后立刻 del 释放

本脚本把**旧实现逐字复制**为参考函数，与新实现逐项比对：
  1. hist       （App → [[日期, 名次], ...]）
  2. app_segs   （App → {(cc, type)}）
  3. market_first（(App, cc) → 首次日期）
  4. seg_first  （(App, cc, type) → 首次日期）

同时对比两者的峰值 RSS。

用法：python3 tools/verify_build_history_equiv.py [数据目录]
"""

import glob
import json
import os
import resource
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import generate_raw as gr

DATA = sys.argv[1] if len(sys.argv) > 1 else gr.DATA


def _rss_mb():
    """当前 RSS（MB）。macOS/BSD 用字节，Linux 用 KB。"""
    import platform
    v = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if platform.system() == "Darwin":
        return v / (1024.0 * 1024.0)
    return v / 1024.0


def old_build_history(with_segs=False, with_market=False):
    """旧实现逐字复制（作为参考基准）。"""
    by_date = defaultdict(dict)
    for f in sorted(glob.glob(os.path.join(DATA, "snapshot_*.json"))):
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        if "charts" not in d or not d.get("country") or not d.get("type"):
            continue
        ts = (d.get("ts") or "")[:10]
        if not ts:
            continue
        key = (d["country"], d["type"])
        cur = by_date[ts].get(key)
        if cur is None or (d.get("ts") or "") > (cur.get("ts") or ""):
            by_date[ts][key] = d
        del d
    if not by_date:
        return ({}, {}) if with_segs else {}
    hist = defaultdict(list)
    app_segs = defaultdict(set)
    market_first = {}
    seg_first = {}
    for d in sorted(by_date.keys()):
        for (cc, tt), snap in by_date[d].items():
            for r in snap.get("charts", []):
                aid = str(r.get("app_id"))
                if not aid:
                    continue
                rank = r.get("rank", 999)
                hist[aid].append([d.replace("-", ""), rank])
                app_segs[aid].add((cc, tt))
                mk = (aid, cc)
                if mk not in market_first:
                    market_first[mk] = d.replace("-", "")
                sg = (aid, cc, tt)
                if sg not in seg_first:
                    seg_first[sg] = d.replace("-", "")
    out = {}
    for aid, pairs in hist.items():
        best = {}
        for d, rk in pairs:
            if d not in best or rk < best[d]:
                best[d] = rk
        out[aid] = sorted([[d, v] for d, v in best.items()])
    if with_segs:
        if with_market:
            return out, {k: frozenset(v) for k, v in app_segs.items()}, market_first, seg_first
        return out, {k: frozenset(v) for k, v in app_segs.items()}
    return out


def main():
    n_snap = len(glob.glob(os.path.join(DATA, "snapshot_*.json")))
    print("=== build_history 等价性验证 ===")
    print("数据目录 : %s" % DATA)
    print("快照份数 : %d" % n_snap)
    if n_snap == 0:
        print("❌ 没有快照数据，无法验证")
        return 1

    # ---- 旧实现 ----
    rss_before = _rss_mb()
    old_hist, old_segs, old_mf, old_sf = old_build_history(True, True)
    rss_after = _rss_mb()
    old_peak = rss_after
    old_delta = rss_after - rss_before
    print("\n--- 旧实现（持有全部快照 dict）---")
    print("hist App 数      : %d" % len(old_hist))
    print("app_segs 项数    : %d" % len(old_segs))
    print("market_first 项数: %d" % len(old_mf))
    print("seg_first 项数   : %d" % len(old_sf))
    print("RSS 增量         : %.1f MB" % old_delta)
    old_hist_snapshot = {k: v for k, v in old_hist.items()}
    old_segs_snapshot = dict(old_segs)
    old_mf_snapshot = dict(old_mf)
    old_sf_snapshot = dict(old_sf)
    del old_hist, old_segs, old_mf, old_sf

    # ---- 新实现 ----
    rss_before2 = _rss_mb()
    new_hist, new_segs, new_mf, new_sf = gr.build_history(with_segs=True, with_market=True)
    rss_after2 = _rss_mb()
    new_delta = rss_after2 - rss_before2
    print("\n--- 新实现（真正两趟流式）---")
    print("hist App 数      : %d" % len(new_hist))
    print("app_segs 项数    : %d" % len(new_segs))
    print("market_first 项数: %d" % len(new_mf))
    print("seg_first 项数   : %d" % len(new_sf))
    print("RSS 增量         : %.1f MB" % new_delta)

    # ---- 逐项比对 ----
    ok = True
    print("\n--- 等价性比对 ---")

    old_hist = old_hist_snapshot
    old_segs = old_segs_snapshot
    old_mf = old_mf_snapshot
    old_sf = old_sf_snapshot

    if set(old_hist.keys()) != set(new_hist.keys()):
        only_old = set(old_hist.keys()) - set(new_hist.keys())
        only_new = set(new_hist.keys()) - set(old_hist.keys())
        print("❌ hist App 集合不一致：仅旧有 %d 个，仅新有 %d 个" % (len(only_old), len(only_new)))
        print("   样例 仅旧: %s" % list(only_old)[:5])
        print("   样例 仅新: %s" % list(only_new)[:5])
        ok = False
    else:
        diff = 0
        for aid in old_hist:
            if old_hist[aid] != new_hist[aid]:
                diff += 1
                if diff <= 3:
                    print("   ❌ hist[%s] 不一致" % aid)
                    print("      旧: %s" % old_hist[aid][:5])
                    print("      新: %s" % new_hist[aid][:5])
        if diff:
            print("❌ hist 有 %d 个 App 轨迹不一致" % diff)
            ok = False
        else:
            print("✅ hist 完全一致（%d 个 App，逐条比对）" % len(old_hist))

    for label, o, n in (("app_segs", old_segs, new_segs),
                        ("market_first", old_mf, new_mf),
                        ("seg_first", old_sf, new_sf)):
        if o == n:
            print("✅ %s 完全一致（%d 项）" % (label, len(o)))
        else:
            if isinstance(o, dict):
                ko, kn = set(o.keys()), set(n.keys())
                print("❌ %s 键集合不一致：仅旧 %d，仅新 %d" % (label, len(ko - kn), len(kn - ko)))
                bd = [k for k in (ko & kn) if o[k] != n[k]][:3]
                if bd:
                    print("   值不一致样例: %s" % bd)
            else:
                print("❌ %s 不一致" % label)
            ok = False

    print("\n--- 内存收益 ---")
    print("旧 RSS 增量 : %.1f MB" % old_delta)
    print("新 RSS 增量 : %.1f MB" % new_delta)
    if old_delta > 0:
        print("降幅        : %.1f%%" % ((old_delta - new_delta) / old_delta * 100))
        print("外推服务器（%d 份快照，%.1f×）：旧 ≈ %.0f MB，新 ≈ %.0f MB"
              % (n_snap, n_snap / 592.0 if n_snap >= 592 else 1.0,
                 old_delta * (n_snap / 592.0 if n_snap >= 592 else 1.0),
                 new_delta * (n_snap / 592.0 if n_snap >= 592 else 1.0)))

    print("\n=== 结果：%s ===" % ("✅ 完全等价" if ok else "❌ 存在差异"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""验证 compute_similar 优化前后输出完全等价（第五次停摆优化）。

旧实现：内层循环每次 `set(a.get("countries", []))` → O(N²) 次 set 构造
新实现：一次预计算 countries frozenset + category/watch/rank

验证方式：把旧实现作为参考函数跑一遍，与新实现逐 App、逐候选字段比对。

用法：python3 tools/verify_similar_equiv.py 2026-08-31
"""
import json
import os
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
DATE = sys.argv[1] if len(sys.argv) > 1 else "2026-08-31"


def old_compute_similar(apps, limit=8):
    """优化前的原实现（逐字复制自 git 历史版本，用作参考基线）。"""
    out = {}
    for t in apps:
        t_cat = t.get("category")
        t_watch = t.get("isWatch", False)
        t_countries = set(t.get("countries", []))
        t_rank = t.get("bestRank") or 999
        scored = []
        for a in apps:
            if a["id"] == t["id"]:
                continue
            score = 0.0
            if a.get("category") == t_cat:
                score += 5
            if t_watch and a.get("isWatch", False):
                score += 3
            overlap = t_countries & set(a.get("countries", []))
            if overlap:
                score += min(len(overlap), 5)
            r2 = a.get("bestRank") or 999
            prox = max(0.0, 5.0 - abs(t_rank - r2) / 20.0)
            if prox > 0:
                score += prox
            if score <= 0:
                continue
            scored.append({
                "id": a["id"], "name": a.get("name"), "cat": a.get("category"),
                "w": a.get("isWatch", False), "r": r2, "s": round(score, 2),
            })
        scored.sort(key=lambda x: -x["s"])
        out[t["id"]] = scored[:limit]
    return out


def main():
    import generate_raw as rawmod
    apps, data_date, n_seg = rawmod.build_apps(DATE)
    print("App 数 = %d | data_date = %s | 段数 = %d" % (len(apps), data_date, n_seg))
    print()

    t0 = time.time()
    old = old_compute_similar(apps, limit=8)
    t_old = time.time() - t0

    t0 = time.time()
    new = rawmod.compute_similar(apps, limit=8)
    t_new = time.time() - t0

    print("旧实现 %.2fs | 新实现 %.2fs | 提速 %.2f×" % (t_old, t_new, t_old / max(t_new, 1e-9)))
    print()

    # ---- 逐 App 逐字段比对 ----
    if set(old.keys()) != set(new.keys()):
        print("❌ App 集合不同：仅旧有 %d 个，仅新有 %d 个"
              % (len(set(old) - set(new)), len(set(new) - set(old))))
        return 1
    diff = 0
    for aid in old:
        o, n = old[aid], new[aid]
        if len(o) != len(n):
            print("❌ %s 候选数不同：旧 %d 新 %d" % (aid, len(o), len(n)))
            diff += 1
            if diff > 5:
                break
            continue
        for x, y in zip(o, n):
            if x != y:
                print("❌ %s 候选字段不同：\n   旧 %s\n   新 %s" % (aid, x, y))
                diff += 1
                break
        if diff > 5:
            break

    n_apps = len(old)
    n_cands = sum(len(v) for v in old.values())
    if diff == 0:
        print("✅ 输出完全等价：%d 个 App / %d 条候选逐字段比对，差异 0 处" % (n_apps, n_cands))
        return 0
    print("❌ 发现 %d 处差异" % diff)
    return 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""【门槛标定】在真实 63 国线上数据上，一次性算出所有门槛组合的候选规模

🔴 为什么必须在线上标定：
   回测窗口（09-24~11-07）是 17 国数据，线上是 63 国。
   「当日在榜国家数」在 63 国下量级完全不同（游戏实测 21~58 国），
   回测得到的绝对门槛数值无法直接迁移 → 只能在线上标定规模，
   再用回测验证「排序质量」（排序结论与量级无关，可迁移）。

用法：python3 probe_gate_63cc.py
"""
import os
import sys
import json
import collections

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import api_server as srv
import market_tiers
from true_opportunity import (compute_first_seen, classify_exclude, T0_CCS,
                              SUB_STABLE_CCS, WINDOW, MIN_RANK, MAX_AGE)

T1_FULL = set(market_tiers.TIERS[1]["ccs"].keys())
T2_FULL = set(market_tiers.TIERS[2]["ccs"].keys())


def main():
    apps, meta, _ = srv.load_data()
    cur = {str(a["id"]): a for a in apps}
    data_date = meta.get("data_date")
    today = __import__("datetime").date.fromisoformat(data_date)
    first = compute_first_seen()

    # ── 先跑一遍生产的前置过滤，拿到「过完基础门槛」的池子 ──
    pool = []
    for aid, live in cur.items():
        fs = first.get(aid)
        if not fs:
            continue
        fd = (today - __import__("datetime").date.fromisoformat(fs["first"])).days
        br = live.get("bestRank") or 999
        rd = live.get("releaseDays")
        if br > MIN_RANK or (rd is not None and rd > MAX_AGE):
            continue
        countries = set(live.get("countries") or [])
        ncc_mix = len(countries | fs["ccs"])
        if fs["days"] < 3 and ncc_mix < 2:
            continue
        if classify_exclude(live.get("name"), live.get("developer")):
            continue
        # 首现口径
        seg_first = fs.get("segFirst") or {}
        big_seg = fs.get("bigSegFirst") or {}
        is_global_new = (0 <= fd <= WINDOW)
        big_new = False
        for cc, ds8 in big_seg.items():
            try:
                age = (today - __import__("datetime").date.fromisoformat(ds8)).days
            except Exception:
                continue
            if 0 <= age <= WINDOW:
                big_new = True
                break
        if not (is_global_new or big_new):
            continue

        cc_rank = {}
        for ap in (live.get("appear") or []):
            cc, rk = ap.get("c"), ap.get("rank")
            if cc and rk and (cc not in cc_rank or rk < cc_rank[cc]):
                cc_rank[cc] = rk
        prof = market_tiers.market_profile(cc_rank)
        pool.append({
            "id": aid, "name": live.get("name") or "",
            "isGame": bool(live.get("isGame") or fs["game"]),
            "countries": sorted(countries), "live_ncc": len(countries),
            "t0": len(countries & T0_CCS),
            "t1": len(countries & T1_FULL),
            "t2": len(countries & T2_FULL),
            "sub": len(countries & SUB_STABLE_CCS),
            "ncc_mix": ncc_mix,
            "eff": prof["eff"], "seenDays": fs["days"], "fd": fd,
            "rd": rd, "srcType": "双命中" if (is_global_new and big_new)
            else ("全球首现" if is_global_new else "大市场突破"),
        })

    print("采集国家数（当日）= %d" % len({c for a in apps for c in (a.get("countries") or [])}))
    print("基础池（过完首现/榜位/年龄/孤岛/大厂过滤）= %d\n" % len(pool))

    # ── 各门槛组合的规模 ──
    gates = [
        ("无门槛", lambda r: True),
        ("T0>=1", lambda r: r["t0"] >= 1),
        ("T0>=1 且 live>=3", lambda r: r["t0"] >= 1 and r["live_ncc"] >= 3),
        ("T0>=1 且 live>=4", lambda r: r["t0"] >= 1 and r["live_ncc"] >= 4),
        ("T0>=1 且 live>=6", lambda r: r["t0"] >= 1 and r["live_ncc"] >= 6),
        ("T0>=1 且 live>=8", lambda r: r["t0"] >= 1 and r["live_ncc"] >= 8),
        ("T0>=1 且 live>=12", lambda r: r["t0"] >= 1 and r["live_ncc"] >= 12),
        ("T0>=1 且 T1>=1", lambda r: r["t0"] >= 1 and r["t1"] >= 1),
        ("T0>=1 且 T1>=2", lambda r: r["t0"] >= 1 and r["t1"] >= 2),
        ("T0>=1 且 T1>=3", lambda r: r["t0"] >= 1 and r["t1"] >= 3),
        ("T0>=1 且 T1>=4", lambda r: r["t0"] >= 1 and r["t1"] >= 4),
        ("T0>=1 且 T1>=5", lambda r: r["t0"] >= 1 and r["t1"] >= 5),
        ("T0>=2 且 T1>=2", lambda r: r["t0"] >= 2 and r["t1"] >= 2),
        ("T0>=1 且 T1>=2 且 live>=5", lambda r: r["t0"] >= 1 and r["t1"] >= 2 and r["live_ncc"] >= 5),
        ("T0>=1 且 T1>=2 且 live>=8", lambda r: r["t0"] >= 1 and r["t1"] >= 2 and r["live_ncc"] >= 8),
        ("T0>=1 且 T1>=3 且 live>=5", lambda r: r["t0"] >= 1 and r["t1"] >= 3 and r["live_ncc"] >= 5),
        ("T0>=1 且 T1>=3 且 live>=8", lambda r: r["t0"] >= 1 and r["t1"] >= 3 and r["live_ncc"] >= 8),
        ("T0>=1 且 T1>=4 且 live>=8", lambda r: r["t0"] >= 1 and r["t1"] >= 4 and r["live_ncc"] >= 8),
        ("T0>=1 且 SUB>=2", lambda r: r["t0"] >= 1 and r["sub"] >= 2),
        ("T0>=1 且 SUB>=3", lambda r: r["t0"] >= 1 and r["sub"] >= 3),
        ("T0>=1 且 SUB>=5", lambda r: r["t0"] >= 1 and r["sub"] >= 5),
        ("T0>=1 且 (T1>=2 或 SUB>=3)", lambda r: r["t0"] >= 1 and (r["t1"] >= 2 or r["sub"] >= 3)),
        ("T0>=1 且 (T1>=2 或 SUB>=4)", lambda r: r["t0"] >= 1 and (r["t1"] >= 2 or r["sub"] >= 4)),
        # ── 组合候选：噪声地板 + 大市场要求 ──
        ("live>=2", lambda r: r["live_ncc"] >= 2),
        ("live>=3", lambda r: r["live_ncc"] >= 3),
        ("live>=4", lambda r: r["live_ncc"] >= 4),
        ("live>=5", lambda r: r["live_ncc"] >= 5),
        ("live>=3 且 (T0或T1)", lambda r: r["live_ncc"] >= 3 and (r["t0"] >= 1 or r["t1"] >= 1)),
        ("live>=3 且 (T0或T1>=1)", lambda r: r["live_ncc"] >= 3 and (r["t0"] >= 1 or r["t1"] >= 1)),
        ("live>=4 且 (T0或T1)", lambda r: r["live_ncc"] >= 4 and (r["t0"] >= 1 or r["t1"] >= 1)),
        ("live>=5 且 (T0或T1)", lambda r: r["live_ncc"] >= 5 and (r["t0"] >= 1 or r["t1"] >= 1)),
        ("live>=3 且 T1>=1", lambda r: r["live_ncc"] >= 3 and r["t1"] >= 1),
        ("live>=3 且 T1>=2", lambda r: r["live_ncc"] >= 3 and r["t1"] >= 2),
        ("live>=3 且 T2>=2", lambda r: r["live_ncc"] >= 3 and r["t2"] >= 2),
        ("live>=3 且 (T0或T1或T2>=2)", lambda r: r["live_ncc"] >= 3 and (r["t0"] >= 1 or r["t1"] >= 1 or r["t2"] >= 2)),
        ("live>=2 且 (T0或T1)", lambda r: r["live_ncc"] >= 2 and (r["t0"] >= 1 or r["t1"] >= 1)),
    ]
    print("%-34s %7s %7s %7s %9s %9s" % (
        "门槛", "总", "游戏", "非游戏", "非游戏中位国数", "非游戏中位T1"))
    print("-" * 80)
    for lbl, fn in gates:
        sub = [r for r in pool if fn(r)]
        g = [r for r in sub if r["isGame"]]
        ng = [r for r in sub if not r["isGame"]]
        if ng:
            med_ncc = sorted(r["live_ncc"] for r in ng)[len(ng) // 2]
            med_t1 = sorted(r["t1"] for r in ng)[len(ng) // 2]
        else:
            med_ncc = med_t1 = 0
        print("%-34s %7d %7d %7d %9d %9d" % (lbl, len(sub), len(g), len(ng), med_ncc, med_t1))

    print()
    print("=== live_ncc 分布（基础池）===")
    c = collections.Counter(r["live_ncc"] for r in pool)
    for v in sorted(c):
        if c[v] >= 3:
            print("  live_ncc=%-3d %5d 个" % (v, c[v]))
    print()
    print("=== 非游戏基础池的 live_ncc 分布 ===")
    c2 = collections.Counter(r["live_ncc"] for r in pool if not r["isGame"])
    for v in sorted(c2):
        if c2[v] >= 2:
            print("  live_ncc=%-3d %5d 个" % (v, c2[v]))
    print()
    print("=== 非游戏基础池：T0/T1/SUB 命中数分布 ===")
    ng = [r for r in pool if not r["isGame"]]
    print("  T0 命中:", dict(collections.Counter(r["t0"] for r in ng)))
    print("  T1 命中:", dict(sorted(collections.Counter(r["t1"] for r in ng).items())))
    print("  SUB 命中:", dict(sorted(collections.Counter(r["sub"] for r in ng).items())))


if __name__ == "__main__":
    main()

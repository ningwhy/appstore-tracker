#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""backtest_paid_penalty 的方向自检（合成数据）。本地跑，不碰快照。

锁三件事：
  ① group_key 与 score_emergence.paid_penalty 的判定一致（同一输入同一分档）
  ② 合成「paid_grossing 明显差 / paid_only 最差 / free 最好」→ lift 排序必须
     free > paid_grossing > paid_only，建议档位落在 (-8, 0)
  ③ 合成「paid_grossing 与 free 一样好」→ 建议 0（不罚）
     合成「paid_grossing 与 paid_only 一样差」→ 建议 -8
  ④ 小样本组 → credible=False，不下结论
"""
import datetime
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import backtest_paid_penalty as P  # noqa: E402
import score_emergence as S  # noqa: E402

FAILED, PASSED = [], []


def check(name, cond, detail=""):
    (PASSED if cond else FAILED).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else " " + str(detail)))


# ── ① 分组键一致性 ──────────────────────────────────────────────────────
print("[1] group_key 与 paid_penalty 一致")
for charts, want_g, want_p in [(["free"], "free", 0), (["free", "paid"], "free", 0),
                               (["paid"], "paid_only", -8),
                               # 🔴 -4 档已被回测否决（见 score_emergence.paid_penalty 上方注释），
                               #    生产对 paid+grossing 返回 0。分组键仍是 paid_grossing（回测要能切出这一组）。
                               (["paid", "grossing"], "paid_grossing", 0),
                               (["grossing"], "other", 0)]:
    g = P.group_key(charts)
    p = S.paid_penalty(charts)
    check("  %-22s → %-14s penalty=%d" % (charts, g, p), g == want_g and p == want_p, (g, p))


# ── 合成数据：3 组各若干 App，真机会率可控 ───────────────────────────────
def build(rate_free, rate_pg, rate_po, n_per=20, days=6):
    """每个测试日：每组 n_per 个候选；按 rate 决定 D+H 是否扩散。
    闸门算术（window=2 → 窗口 = [t-1, t]，无扩容日 → 基线 = 窗口首日 t-1）：
      当日 4 国（≥ MIN_LIVE_NCC=3）；基线日 1 国 → 净新增 3 ≥ MIN_SPREAD=3 ✓
      稳定窗口 2 天都在榜 ✓；名次 20→15 变好，不触发 rank_collapse ✓
    D+H：扩散组 → 6 国 + 名次更好（真机会）；非扩散组 → 覆盖不变（不是真机会）。"""
    by_day = {}
    H = 14
    for di in range(days):
        t = (datetime.date(2026, 10, 1) + datetime.timedelta(days=di * 20)).isoformat()
        t1 = (datetime.date.fromisoformat(t) - datetime.timedelta(days=1)).isoformat()
        hd = (datetime.date.fromisoformat(t) + datetime.timedelta(days=H)).isoformat()
        by_day.setdefault(t1, {}); by_day.setdefault(t, {}); by_day.setdefault(hd, {})
        for g, typ, rate in (("free", ["free"], rate_free), ("pg", ["paid", "grossing"], rate_pg), ("po", ["paid"], rate_po)):
            for k in range(n_per):
                aid = "%s_%d" % (g, k)
                cc = ["us", "de", "jp", "fr"]
                by_day[t1][aid] = {"ccs": {"us"}, "bestRank": 20, "name": aid, "types": set(typ)}
                by_day[t][aid] = {"ccs": set(cc), "bestRank": 15, "name": aid, "types": set(typ)}
                if k < n_per * rate:
                    by_day[hd][aid] = {"ccs": set(cc + ["gb", "ca"]), "bestRank": 10, "name": aid, "types": set(typ)}
                else:
                    by_day[hd][aid] = {"ccs": set(cc), "bestRank": 15, "name": aid, "types": set(typ)}
    # 测试日 = 每个周期的 t（day 1/21/41…）
    test_dates = sorted(d for d in by_day if datetime.date.fromisoformat(d).day in (1, 21))
    params = {"horizon": H, "window": 2, "warmup": 1, "minSpread": 3, "minLiveNcc": 3}
    return by_day, test_dates, params


import backtest_emergence_recall as R  # noqa: E402

print("\n[2] 合成：free 0.6 / paid_grossing 0.3 / paid_only 0.1")
by_day, td, params = build(0.6, 0.3, 0.1)
res = P.evaluate_groups(by_day, td, params)
G = res["groups"]
print("   ", {g: (v["n"], v["hitRate"], v["lift"]) for g, v in G.items()})
check("  候选池非空（闸门能过）", res["overall"]["n"] > 0, res["overall"])
check("  lift 排序 free > paid_grossing > paid_only",
      G["free"]["lift"] > G["paid_grossing"]["lift"] > G["paid_only"]["lift"], {g: v["lift"] for g, v in G.items()})
rc = P.recommend(G)
check("  建议档位落在 (-8, 0) 且 credible", rc["credible"] and -8 < rc["suggested"] < 0, rc)
check("  方向一致性：paid_grossing 逐日低于 free 占多数", res["signConsistency"]["pg_below_free"] > res["signConsistency"]["pg_above_free"], res["signConsistency"])

print("\n[3a] 合成：paid_grossing 与 free 一样好")
by_day, td, params = build(0.5, 0.5, 0.1)
G = P.evaluate_groups(by_day, td, params)["groups"]
rc = P.recommend(G)
check("  建议 0（不罚）", rc["suggested"] == 0, rc)

print("[3b] 合成：paid_grossing 与 paid_only 一样差")
by_day, td, params = build(0.6, 0.1, 0.1)
G = P.evaluate_groups(by_day, td, params)["groups"]
rc = P.recommend(G)
check("  建议 -8（重罚）", rc["suggested"] == -8, rc)

print("\n[4] 小样本 → 不下结论")
by_day, td, params = build(0.6, 0.3, 0.1, n_per=2)
G = P.evaluate_groups(by_day, td, params)["groups"]
rc = P.recommend(G)
check("  paid_grossing n<30 → credible=False, suggested=None", (not rc["credible"]) and rc["suggested"] is None, rc)

print("\n通过 %d / 失败 %d" % (len(PASSED), len(FAILED)))
if FAILED:
    for f in FAILED:
        print("  -", f)
    sys.exit(1)
print("✅ backtest_paid_penalty 方向自检通过")

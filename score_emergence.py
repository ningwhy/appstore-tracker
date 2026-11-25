#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第三阶段：给「真扩散」候选算新涌现机会分并排序输出。

🔴🔴 与真机会页机会分是两套东西，不要混用
─────────────────────────────────────────────────────────────
真机会页（true_opportunity.py）的机会分衡量「已有稳定位置的产品值不值得跟」；
这里的「新涌现机会分」衡量「刚冒头的东西有多值得立刻看」——
差别在**时间维度**：越新、扩散越快、名次越好 → 分越高。

🔴 四个维度（满分 100）与判据
─────────────────────────────────────────────────────────────
1. 扩散速度 speed（0-30）
   = 采集面稳定后（11-21 之后）累计新增国家数。
   理由：真扩散 = 「这几天真的在更多国家冒头」，不是补采。
   换算：postAdded ≥ 20 → 30 分；≥10 → 24；≥5 → 18；≥3 → 12；>0 → 6

2. 当日覆盖 reach（0-25）
   = 当日在榜国家数（生产口径 liveNcc，不是窗口累计）。
   理由：一个产品当天站在多少国家的榜上 = 已经验证的广度。
   换算：≥40 → 25；≥20 → 20；≥10 → 15；≥5 → 10；≥3 → 6

3. 名次质量 rank（0-25）
   = 当日等效名次 wLive（榜单权重折算后的最优名次）。
   理由：进榜没进头部不算机会；付费榜已折算 0.85 不顶格。
   换算：≤3 → 25；≤10 → 20；≤20 → 14；≤50 → 8；≤100 → 4

4. 大市场命中 big（0-20）
   = 命中 T0/T1 大市场 + 大市场等效名次 ≤ BIG_EFF_MAX(10)。
   理由：能进美国榜/日本榜说明产品力过了最严的一关。
   换算：命中大市场且 bigRank ≤ 3 → 20；≤10 → 14；仅命中大市场 → 7

🔴 加分项（最多 +10）：新品（releaseDays ≤ 30）→ +10
   理由：新品仍在爬升 = 窗口期还开着；老品已在成熟位 = 追不上了。

🔴 扣分项：
   付费榜独占（只在 paid 榜，没有 free/grossing）→ -8
   理由：买断制无留存飞轮（11-25 回测实证：付费榜覆盖国数在 D+14
   跌幅比免费榜多 1.5 国，p=0.0003）。

输出：/tmp/emergence_scored.json + 控制台表格
运行：python3 score_emergence.py --in /tmp/emergence_verified2.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import market_tiers  # noqa: E402
import true_opportunity as T  # noqa: E402


def speed_score(n: int) -> int:
    if n >= 20:
        return 30
    if n >= 10:
        return 24
    if n >= 5:
        return 18
    if n >= 3:
        return 12
    if n > 0:
        return 6
    return 0


def reach_score(n: int) -> int:
    if n >= 40:
        return 25
    if n >= 20:
        return 20
    if n >= 10:
        return 15
    if n >= 5:
        return 10
    if n >= 3:
        return 6
    return 0


def rank_score(w: float) -> int:
    if w <= 3:
        return 25
    if w <= 10:
        return 20
    if w <= 20:
        return 14
    if w <= 50:
        return 8
    if w <= 100:
        return 4
    return 0


def big_score(big_hits, big_rank) -> int:
    if not big_hits:
        return 0
    if big_rank is not None and big_rank <= 3:
        return 20
    if big_rank is not None and big_rank <= 10:
        return 14
    return 7


# 🔴🔴 规模筛（11-25 决策）——「不可复制」的量化判据
#   为什么不塞进 true_opportunity.EXACT_PUBLISHERS 名单？
#   名单是「按主体排除」，但同一主体在不同场景可能值得看；
#   而且名单永远补不全（每轮扫描都能再找出 10 家）。
#   → 规模是**连续量**，用阈值判断更稳，且能解释为什么被筛掉。
#
#   判据（两个都满足才算「已是大体量产品」）：
#     ① ratingCount ≥ SCALE_RATING（评论数 ≈ 历史累计用户规模）
#     ② 当日在榜国家数 ≥ SCALE_NCC（广度 = 买量与本地化能力）
#   实测依据：11-25 扫描中 Audible 559万评/23国、SHEIN 369万评/37国、
#   Zoom 323万评/41国、Coin Master 135万评/44国 全部落在这条线以下；
#   而独立开发者候选普遍在几千~几万评、3~15 国。
SCALE_RATING = 300_000     # 30 万评 ≈ 已有大体量用户基数
SCALE_NCC = 20              # 覆盖 20 国以上 = 有成熟本地化/买量体系


def scale_filter(r: dict, live_ncc: int):
    """返回 (是否规模主体, 说明)。True = 判为大体量/不可复制。"""
    rc = r.get("ratingCount") or 0
    if rc >= SCALE_RATING and live_ncc >= SCALE_NCC:
        return True, f"规模主体（评数 {int(rc):,}｜当日 {live_ncc} 国）"
    if rc >= SCALE_RATING * 3:
        return True, f"超大体量（评数 {int(rc):,}）"
    return False, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", default="/tmp/emergence_verified2.json")
    ap.add_argument("--out", default="/tmp/emergence_scored.json")
    args = ap.parse_args()

    src = json.load(open(args.inp, encoding="utf-8"))
    rows = []
    scaled = []
    for r in src["realDiffusion"]:
        why = T.classify_exclude(r["name"] or "", r["developer"] or "")
        if why:
            r["excludeReason"] = why
            continue
        v = r["verify"]
        live_ncc = v.get("liveNcc") or 0
        # 🔴 规模筛：评数量级 + 覆盖广度 → 已是大体量、不可复制
        is_scale, scale_why = scale_filter(r, live_ncc)
        if is_scale:
            r["scaleReason"] = scale_why
            scaled.append(r)
            continue
        sp = speed_score(v.get("postExpansionAddedCcs") or 0)
        rc = reach_score(v.get("liveNcc") or 0)
        rk = rank_score(r.get("wLive") or 999)
        bg = big_score(r.get("bigHits"), r.get("bigRank"))
        bonus = 10 if r.get("ageType", "").startswith("新品") else 0
        charts = set(r.get("charts") or [])
        # 🔴 付费榜独占扣分（回测实证：付费榜掉榜更快）
        penalty = -8 if charts == {"paid"} else 0
        total = max(0, sp + rc + rk + bg + bonus + penalty)
        r["score"] = {
            "total": total,
            "speed": sp, "reach": rc, "rank": rk, "big": bg,
            "bonus": bonus, "penalty": penalty,
        }
        rows.append(r)

    rows.sort(key=lambda x: (-x["score"]["total"], -x["verify"]["liveNcc"]))

    out = {
        "dataDate": src.get("dataDate"),
        "window": src.get("window"),
        "chartWeight": market_tiers.CHART_WEIGHT,
        "scaleFilter": {"SCALE_RATING": SCALE_RATING, "SCALE_NCC": SCALE_NCC},
        "total": len(rows),
        "scaledOut": [{"id": s["id"], "name": s["name"], "developer": s["developer"],
                        "reason": s.get("scaleReason")} for s in scaled],
        "rows": rows,
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)

    print(f"数据日 {src.get('dataDate')}｜窗口 {src.get('window')}｜"
          f"计分候选 {len(rows)}｜规模筛掉 {len(scaled)}\n")
    hdr = (f"{'分':>3s} {'类型':4s} {'App':36s} {'开发者':24s} {'当日国':>5s} "
           f"{'后扩+':>5s} {'等效名次':>7s} {'天':>3s} {'榜型':14s} {'大市场':10s} {'品类'}")
    print(hdr)
    print("─" * len(hdr))
    for r in rows[:60]:
        v = r["verify"]
        s = r["score"]
        print(f"{s['total']:3d} {'游' if r['isGame'] else '非游':4s} "
              f"{(r['name'] or '')[:34]:36s} {(r['developer'] or '')[:22]:24s} "
              f"{v['liveNcc']:5d} {v.get('postExpansionAddedCcs', 0):5d} "
              f"{r.get('wLive') or 0:7.1f} {r.get('chartDays') or 0:3d} "
              f"{','.join(r.get('charts') or [])[:12]:14s} "
              f"{','.join(r.get('bigHits') or [])[:8]:10s} {(r.get('category') or '')[:14]}")
    print(f"\n→ {args.out}")


if __name__ == "__main__":
    main()

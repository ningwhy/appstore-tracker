#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""【回测】榜单类型权重（11-25）—— 付费榜降权到底有没有提高排序质量

🔴 为什么要回测
──────────────
用户反馈：「你要调低付费榜的权重，主要提供参考。
因为付费榜的量远远小于免费榜和畅销榜的量。」

已实测的依据（线上 63 国 × 3 榜 = 6694 App，2026-11-25）：
  · 出现率  free 56.5% / paid 29.0% / grossing 21.9%
  · 付费榜中位榜龄 64 天 vs 免费榜 5 天（老品长尾）
  · bestRank 来源：free 52.9% / paid 29.0% / grossing 18.1%
  · 1940 个 App（29.0%）的 bestRank **完全**由付费榜贡献
  · 其中 278 个是「付费榜 ≤10 但其他榜 >10」→ 小池塘第一名

🔴 但「依据成立」≠「改动有效」。**排序质量必须实测**，
   否则就是拿一个听起来合理的数字去改生产公式。

本脚本回答：
  Q1 加权口径（wBest） vs 裸口径（rawBest）—— 谁的历史存活/扩散判别力更强？
  Q2 权重取值敏感吗？（0.60 / 0.72 / 0.85 三档对比）
  Q3 加权后排序 Top-N 里的「付费榜老品」占比下降了吗？（改动的直接目的）

🔴🔴 AUC 方向铁律（MEMORY 11-23 教训：自己算错过一次）
  AUC 的正负方向取决于「标签定义」。本脚本的标签是
  `survived`（H 天后仍在榜且 bestRank<100）= **越大越好**。
  因此 AUC 必须满足：**分数越高 → 存活率越高 → AUC > 0.5**。
  若算出 AUC < 0.5 但直觉上高分组存活更好 → 是 AUC 算反了，
  必须先修 AUC 函数再谈结论。`test_auc_direction()` 会硬校验这一点。

用法：
  python3 backtest_chart_weight.py                 # 全量
  python3 backtest_chart_weight.py --days 20
  python3 backtest_chart_weight.py --dump out.json
"""
import os
import sys
import json
import math
import argparse
import datetime
import collections

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import market_tiers
from backtest_true_opportunity import (
    load_all_series, compute_first_seen_upto, build_candidates,
    outcome_for, WINDOW, MIN_RANK, MAX_AGE, HORIZONS, FP_SLIDE,
)
from entry_age_distribution import COUNTRIES, TYPES

# ── 参数 ─────────────────────────────────────────────────────────────
TEST_DATES = None      # None = 全部；否则只跑最近 N 个
HORIZON = 14           # 主验证窗口
MIN_CC = 1             # 生产同款（单国单日孤岛才淘汰）

# 候选池门槛（与生产 true_opportunity 对齐）
MIN_LIVE_NCC = 3
MIN_SEEN_DAYS = 3
BIG_EFF_MAX = 10
BIG_SEEN_DAYS = 7

# 权重实验档位（付费榜权重）
PAID_WEIGHTS = [0.60, 0.72, 0.85, 1.00]
GROSSING_WEIGHT = 0.85


# ── AUC（方向硬校验）─────────────────────────────────────────────────
def auc(scores, labels):
    """Mann-Whitney U 形式的 AUC。

    🔴 标签语义：`labels[i] = 1` 表示「更理想」（本脚本 = 存活）。
       因此 AUC > 0.5 意味着「分数越高越理想」。
       内部对同分做 tie 修正（平均秩）。
    """
    pairs = sorted(zip(scores, labels))
    n = len(pairs)
    if n < 2:
        return None
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and pairs[j + 1][0] == pairs[i][0]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[k] = avg
        i = j + 1
    pos = neg = 0
    r_pos = 0.0
    for k, (_, lab) in enumerate(pairs):
        if lab == 1:
            pos += 1
            r_pos += ranks[k]
        else:
            neg += 1
    if pos == 0 or neg == 0:
        return None
    return (r_pos - pos * (pos + 1) / 2.0) / (pos * neg)


def test_auc_direction():
    """🔴 AUC 方向自检 —— 写任何排序质量结论之前必须过这一关。

    构造一个「分数越高越理想」的人工样本，AUC 必须 > 0.5；
    再把它反过来，AUC 必须 < 0.5。
    """
    s = [1, 2, 3, 4, 5]
    good = [0, 0, 1, 1, 1]
    bad = [1, 1, 0, 0, 0]
    a1 = auc(s, good)
    a2 = auc(s, bad)
    assert a1 is not None and a1 > 0.5, "AUC 方向算反了：高分标签=1 时 AUC 应 > 0.5，实得 %r" % a1
    assert a2 is not None and a2 < 0.5, "AUC 方向算反了：高分标签=0 时 AUC 应 < 0.5，实得 %r" % a2
    # 同分 tie 修正检查
    a3 = auc([1, 1, 1], [1, 0, 1])
    assert a3 is not None and abs(a3 - 0.5) < 1e-9, "全同分时 AUC 应为 0.5，实得 %r" % a3
    print("  [OK] AUC 方向自检通过（高分→理想 = AUC>0.5）")


def log_rank_score(rank, full=15.0, cap=100.0):
    """与生产 true_opportunity.log_rank_score 完全一致。"""
    try:
        r = float(rank)
    except (TypeError, ValueError):
        return 0.0
    if r <= 0:
        return 0.0
    if r <= 3:
        return full
    v = math.log(cap / r) / math.log(cap)
    return max(0.0, min(1.0, v)) * (full * 0.85)


def weighted_rank(by_chart, pw, gw):
    """给定付费榜/畅销榜权重，算加权名次。"""
    w = {"free": 1.0, "paid": pw, "grossing": gw}
    best = 999.0
    for typ, ccr in (by_chart or {}).items():
        ww = w.get(typ, 1.0)
        for cc, rk in (ccr or {}).items():
            if not isinstance(rk, int) or rk <= 0:
                continue
            e = rk / ww
            if e < best:
                best = e
    return best if best < 999 else 999


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=0)
    ap.add_argument("--dump", default="")
    args = ap.parse_args()

    print("=" * 74)
    print("榜单类型权重回测 —— 付费榜降权是否真的提高排序质量")
    print("=" * 74)
    test_auc_direction()
    print()

    by_day, _ = load_all_series()
    dates = sorted(by_day.keys())
    if not dates:
        print("!! 没有快照数据")
        return
    if args.days:
        dates = dates[-args.days:]
    print("测试日期 %d 个（%s ~ %s）" % (len(dates), dates[0], dates[-1]))

    # 逐日构造候选 → 对每个权重档位算分数 → 对比 AUC / 排序构成
    per_weight = {pw: [] for pw in PAID_WEIGHTS}
    day_rows = []
    for d in dates:
        info = compute_first_seen_upto(by_day, d)
        if not info:
            continue
        cands = build_candidates(by_day, d, info, {"min_cc": MIN_CC})
        if not cands:
            continue
        rows = []
        for c in cands:
            o = outcome_for(c, by_day, d, HORIZON)
            if o is None:
                continue
            ccr = c.get("cc_rank_by_chart")
            if ccr is None:
                # build_candidates 未透传 → 从 cc_rank 无法还原榜型，跳过
                continue
            r = {
                "id": c["id"], "name": c.get("name"),
                "survived": 1 if o.get("survived") else 0,
                "spread": 1 if o.get("spread") else 0,
                "ncc": c.get("ncc"),
                "isGame": c.get("isGame"),
                "weights": {},
                "main_chart": None,
            }
            # 该 App 名次主要来自哪个榜型（原始口径）
            raw_best = min((rk for cc in ccr.values() for rk in cc.values() if rk), default=999)
            src = None
            for typ, ccr2 in ccr.items():
                for cc, rk in ccr2.items():
                    if rk == raw_best:
                        src = typ
                        break
                if src:
                    break
            r["main_chart"] = src
            for pw in PAID_WEIGHTS:
                wr = weighted_rank(ccr, pw, GROSSING_WEIGHT)
                r["weights"][pw] = log_rank_score(wr)
            rows.append(r)
        if not rows:
            continue
        day_rows.append({"date": d, "n": len(rows)})
        for pw in PAID_WEIGHTS:
            per_weight[pw].extend(rows)
        print("  %s  候选 %4d" % (d, len(rows)))

    print()
    print("=" * 74)
    print("Q1/Q2 · 各付费榜权重档位的排序质量")
    print("=" * 74)
    print("%-8s %8s %10s %10s %10s" % ("paid权重", "n", "AUC存活", "AUC扩散", "Top50付费榜占比"))
    results = {}
    for pw in PAID_WEIGHTS:
        rows = per_weight[pw]
        if not rows:
            continue
        sc = [r["weights"][pw] for r in rows]
        a_surv = auc(sc, [r["survived"] for r in rows])
        a_spread = auc(sc, [r["spread"] for r in rows])
        top = sorted(rows, key=lambda r: -r["weights"][pw])[:50]
        paid_ratio = sum(1 for r in top if r["main_chart"] == "paid") / len(top) if top else 0
        results[pw] = {"auc_survived": a_surv, "auc_spread": a_spread,
                       "top50_paid_ratio": paid_ratio, "n": len(rows)}
        print("%-8.2f %8d %10s %10s %9.1f%%" % (
            pw, len(rows),
            "%.4f" % a_surv if a_surv is not None else "—",
            "%.4f" % a_spread if a_spread is not None else "—",
            100 * paid_ratio))

    print()
    print("=" * 74)
    print("Q3 · 改动是否达成直接目的：排序头部的老品占比")
    print("=" * 74)
    for pw in PAID_WEIGHTS:
        rows = per_weight[pw]
        if not rows:
            continue
        top = sorted(rows, key=lambda r: -r["weights"][pw])[:50]
        c = collections.Counter(r["main_chart"] for r in top)
        print("  paid权重 %.2f → Top50 榜型构成: %s" % (pw, dict(c)))

    if args.dump:
        with open(args.dump, "w", encoding="utf-8") as f:
            json.dump({"results": {str(k): v for k, v in results.items()},
                       "day_rows": day_rows}, f, ensure_ascii=False, indent=1)
        print("\n已导出 %s" % args.dump)

    print()
    print("=" * 74)
    print("裁定")
    print("=" * 74)
    base = results.get(1.00)
    if base and base["auc_survived"] is not None:
        print("基准（付费榜权重=1.00，即不降权）AUC存活 = %.4f" % base["auc_survived"])
        best = max((k for k in results if results[k]["auc_survived"] is not None),
                   key=lambda k: results[k]["auc_survived"])
        print("AUC最优档位 = paid权重 %.2f（AUC存活 %.4f）" % (best, results[best]["auc_survived"]))
        if best != 1.00:
            print("→ 降权提高了排序质量，建议采用 %.2f" % best)
        else:
            print("→ 🔴 未发现降权能提高 AUC —— 需重新审视权重取值或改用其他降权方式")
    else:
        print("样本不足，无法给出裁定")


if __name__ == "__main__":
    # 🔴 #87：权重网格回测会多轮加载历史快照，生产机强制装进程内护栏。
    import mem_guard
    mem_guard.maybe_install()
    main()

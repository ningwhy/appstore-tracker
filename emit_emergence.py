#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第四阶段：输出最终「新涌现机会」报告（游戏 + 非游戏分线）。

🔴 三类信号必须分开呈现，混在一起会误判
─────────────────────────────────────────────────────────────
A. 新品首发（New Release）
   上架 ≤30 天 + 窗口内开始上榜 + 扩散快
   → 窗口期还开着，现在进场是「早期跟随」

B. 老品出海（Old → New Market）
   上架 >30 天，但在窗口内**新增多个国家**上榜
   → 不是新品红利，是「本地化/买量到位」的二次爆发
   → 这类的价值在**它验证了一个原本没被验证的市场**

C. 成熟产品上位（Mature）
   上架很久 + 已是大体量（评数量级大 + 覆盖广）
   → 只作参考，不是单人/小团队的机会
   → 已在 score_emergence 的规模筛里被剔出主表

🔴 付费榜独占单列
   回测实证（11-25，服务器 90 天 h14 窗口，46 测试日 / 25782 候选）：
   付费榜来源候选在 D+14 的覆盖国数跌幅比免费榜多 1.5 国（p=0.0003），
   且名次带 1-10 全部显著 → 付费榜 = 一次性成交，无留存飞轮。
   → 付费榜独占的候选要单独看，不与免费榜同权。

运行：python3 emit_emergence.py --in /tmp/emergence_final.json --out /tmp/emergence_report.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import market_tiers  # noqa: E402

NEW_RELEASE_DAYS = 30


def classify_signal(r: dict) -> str:
    rd = r.get("releaseDays")
    if isinstance(rd, int) and 0 <= rd <= NEW_RELEASE_DAYS:
        return "A_新品首发"
    if isinstance(rd, int) and rd < 0:
        return "A_新品首发"
    return "B_老品出海"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", default="/tmp/emergence_final.json")
    ap.add_argument("--out", default="/tmp/emergence_report.json")
    ap.add_argument("--top", type=int, default=25)
    args = ap.parse_args()

    src = json.load(open(args.inp, encoding="utf-8"))
    rows = src["rows"]

    # 分组：游戏/非游戏 × 新品/老品
    groups = {}
    for r in rows:
        sig = classify_signal(r)
        r["signalType"] = sig
        for line in ("game" if r["isGame"] else "nongame", "all"):
            groups.setdefault(f"{line}|{sig}", []).append(r)
    for k in groups:
        groups[k].sort(key=lambda x: -x["score"]["total"])

    paid_only = [r for r in rows if set(r.get("charts") or []) == {"paid"}]
    paid_only.sort(key=lambda x: -x["score"]["total"])

    # 品类分布
    cats = Counter(r.get("category") or "—" for r in rows)
    game_cats = Counter(r.get("category") or "—" for r in rows if r["isGame"])
    nongame_cats = Counter(r.get("category") or "—" for r in rows if not r["isGame"])

    out = {
        "dataDate": src.get("dataDate"),
        "window": src.get("window"),
        "chartWeight": market_tiers.CHART_WEIGHT,
        "scaleFilter": src.get("scaleFilter"),
        "total": len(rows),
        "scaledOut": src.get("scaledOut"),
        "signalTypes": {
            "A_新品首发": [r for r in rows if r["signalType"] == "A_新品首发"],
            "B_老品出海": [r for r in rows if r["signalType"] == "B_老品出海"],
        },
        "byLine": {
            "game": [r for r in rows if r["isGame"]],
            "nongame": [r for r in rows if not r["isGame"]],
        },
        "paidOnly": paid_only,
        "categories": dict(cats.most_common()),
        "gameCategories": dict(game_cats.most_common()),
        "nongameCategories": dict(nongame_cats.most_common()),
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)

    print(f"数据日 {src.get('dataDate')}｜窗口 {src.get('window')}")
    print(f"计分候选 {len(rows)}（游戏 {len(out['byLine']['game'])}｜非游戏 {len(out['byLine']['nongame'])}）")
    print(f"信号分型：A_新品首发 {len(out['signalTypes']['A_新品首发'])}｜"
          f"B_老品出海 {len(out['signalTypes']['B_老品出海'])}")
    print(f"付费榜独占 {len(paid_only)}｜规模筛掉 {len(src.get('scaledOut') or [])}\n")

    def show(title, arr, n=20):
        print(f"══ {title}（{len(arr)}）")
        hdr = f"{'分':>3s} {'App':34s} {'开发者':22s} {'当日国':>5s} {'后扩+':>5s} {'等效名次':>7s} {'榜型':14s} {'大市场':10s}"
        print(hdr)
        print("─" * len(hdr))
        for r in arr[:n]:
            v = r["verify"]
            print(f"{r['score']['total']:3d} {(r['name'] or '')[:32]:34s} "
                  f"{(r['developer'] or '')[:20]:22s} {v['liveNcc']:5d} "
                  f"{v.get('postExpansionAddedCcs', 0):5d} {r.get('wLive') or 0:7.1f} "
                  f"{','.join(r.get('charts') or [])[:12]:14s} "
                  f"{','.join(r.get('bigHits') or [])[:8]:10s}")
        print()

    show("【游戏线】A_新品首发", groups.get("game|A_新品首发", []))
    show("【游戏线】B_老品出海", groups.get("game|B_老品出海", []))
    show("【非游戏线】A_新品首发", groups.get("nongame|A_新品首发", []))
    show("【非游戏线】B_老品出海", groups.get("nongame|B_老品出海", []))
    show("【付费榜独占】单独看（无留存飞轮）", paid_only, 15)

    print("══ 品类分布（游戏）")
    for k, v in list(out["gameCategories"].items())[:8]:
        print(f"   {k:22s} {v}")
    print("══ 品类分布（非游戏）")
    for k, v in list(out["nongameCategories"].items())[:10]:
        print(f"   {k:22s} {v}")
    print(f"\n→ {args.out}")


if __name__ == "__main__":
    main()
